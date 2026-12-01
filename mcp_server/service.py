"""ProcurementService: the internal interface between MCP tools and the backend.

Each method opens its own database session, calls the SAME orchestrator / agents /
repository the HTTP API uses, stores results, and returns a compact ToolResult.
Anticipated problems raise ServiceError(code, message); the server turns them into
MCP tool errors (is_error=True).
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date

from pydantic import ValidationError
from sqlalchemy.orm import Session

from agents.orchestrator.orchestrator import ProcurementOrchestrator
from agents.product_discovery.request_parser import parse_request
from agents.shared.llm import LLMClient
from agents.shared.schemas import (
    AgentExecutionResult,
    BidComparisonInput,
    ComplianceInput,
    DeliveryInput,
    DiscoveryInput,
    ProcurementRequest,
    VendorInput,
    VerificationInput,
)
from backend.app.models import ProcurementRequestRow
from backend.app.services.catalog_repository import (
    add_candidates,
    latest_compliance_verdicts,
    load_analysis_input,
    load_product,
    load_quotations,
    load_suppliers,
    save_analysis,
    save_comparison,
    save_compliance,
    save_delivery_report,
    save_discovery,
    save_request,
    save_vendor_report,
    save_verifications,
)
from backend.app.services.run_logger import make_run_logger
from data_sources.registry import SourceRegistry

from .schemas.outputs import (
    CompareData,
    ComplianceData,
    ComplianceItem,
    ConflictView,
    DeliveryData,
    DeliveryItem,
    EvidenceView,
    FindingView,
    ProductSummary,
    QuoteComparison,
    RecommendData,
    SearchData,
    SourcedQuote,
    SourcedSpec,
    SourcesData,
    ToolResult,
    ValueView,
    VendorCheckView,
    VendorData,
    VendorItem,
    VerificationItem,
    VerifyData,
)


class ServiceError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _require(run: AgentExecutionResult, what: str):
    if run.output is None:
        codes = ", ".join(f"{e.code}: {e.message}" for e in run.errors) or "unknown error"
        raise ServiceError("AGENT_FAILED", f"{what} failed ({codes})")
    return run.output


def _reasons(*runs: AgentExecutionResult) -> list[str]:
    return sorted({h.reason.value for r in runs for h in r.human_reviews})


class ProcurementService:
    def __init__(self, session_factory: Callable[[], Session], registry: SourceRegistry,
                 llm: LLMClient | None = None, today: Callable[[], date] = date.today):
        self.session_factory = session_factory
        self.registry = registry
        self.llm = llm
        self.today = today

    def _orchestrator(self) -> ProcurementOrchestrator:
        return ProcurementOrchestrator(self.registry, run_logger=make_run_logger(self.session_factory))

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _request_row(db: Session, request_id: str) -> ProcurementRequestRow:
        row = db.get(ProcurementRequestRow, request_id)
        if row is None:
            raise ServiceError("NOT_FOUND", f"procurement request {request_id!r} not found; call search_products first")
        return row

    @staticmethod
    def _products(db: Session, ids: list[str]):
        products = [load_product(db, pid) for pid in ids]
        missing = [pid for pid, p in zip(ids, products) if p is None]
        if missing:
            raise ServiceError("NOT_FOUND", f"unknown product id(s): {missing}")
        return products

    def _candidate_ids(self, db: Session, row: ProcurementRequestRow, product_ids: list[str] | None) -> list[str]:
        ids = list(row.candidate_product_ids or [])
        if product_ids:
            unknown = [p for p in product_ids if p not in ids]
            if unknown:
                raise ServiceError("NOT_FOUND", f"product(s) {unknown} are not candidates of request {row.id}")
            ids = [p for p in ids if p in product_ids]
        if not ids:
            raise ServiceError("NO_CANDIDATES", "no candidate products for this request yet; call search_products")
        return ids

    @staticmethod
    def _supplier_names(db: Session, ids: set[str]) -> dict[str, str]:
        return {s.id: s.name for s in load_suppliers(db, ids)}

    # ------------------------------------------------------------------ build a request

    def build_request(self, request_text: str | None, fields: dict) -> tuple[ProcurementRequest, list[str]]:
        given = {k: v for k, v in fields.items() if v not in (None, [], "")}
        if request_text:
            parsed = parse_request(request_text, llm=self.llm, today=self.today())
            notes = parsed.notes + ([f"LLM filled: {parsed.llm_fields}"] if parsed.llm_fields else [])
            if parsed.request is None and not {"product_name", "quantity"} <= given.keys():
                raise ServiceError("INCOMPLETE_REQUEST",
                                   f"could not read {parsed.missing_fields} from the text; pass them explicitly. Notes: {notes}")
            base = parsed.request.model_dump() if parsed.request else {"raw_text": request_text}
            base.update(given)  # explicit arguments win over parsed text
            if "requirements" in given and parsed.request:
                base["requirements"] = parsed.request.model_dump()["requirements"] + given["requirements"]
            try:
                return ProcurementRequest.model_validate(base), notes
            except ValidationError as exc:
                raise ServiceError("INVALID_INPUT", str(exc.errors()[0]["msg"])) from exc
        if not {"product_name", "quantity"} <= given.keys():
            raise ServiceError("INVALID_INPUT", "give either request_text, or product_name and quantity")
        try:
            return ProcurementRequest.model_validate(given), []
        except ValidationError as exc:
            raise ServiceError("INVALID_INPUT", str(exc.errors()[0]["msg"])) from exc

    # ------------------------------------------------------------------ tools

    def search_products(self, request: ProcurementRequest, parse_notes: list[str], manufacturer_urls: list[str],
                        supplier_urls: list[str], max_results: int) -> ToolResult[SearchData]:
        orchestrator = self._orchestrator()
        with self.session_factory() as db:
            row = save_request(db, request)
            db.commit()
            run = orchestrator.discover(DiscoveryInput(request=request, manufacturer_urls=manufacturer_urls,
                                                       supplier_urls=supplier_urls, max_results=max_results))
            out = _require(run, "product discovery")
            saved = save_discovery(db, out)
            stored_ids = [saved.product_ids[d.product.id] for d in out.products]
            add_candidates(db, row, stored_ids)
            row.status = "discovered"
            db.commit()
        quotes_by_product: dict[str, int] = {}
        for q in out.quotations:
            quotes_by_product[q.product_id] = quotes_by_product.get(q.product_id, 0) + 1
        products = [ProductSummary(
            product_id=saved.product_ids[d.product.id], manufacturer=d.product.manufacturer_name,
            model_number=d.product.model_number, product_name=d.product.product_name, category=d.product.category,
            identity_confidence=d.identity_confidence, has_official_source=d.has_official_source,
            source_types=[t.value for t in d.source_types],
            spec_attributes=sorted({s.name for s in d.product.specifications}),
            quotation_count=quotes_by_product.get(d.product.id, 0), lowest_unit_price=d.lowest_unit_price,
            is_synthetic=d.product.is_synthetic) for d in out.products]
        return ToolResult[SearchData](
            tool="search_products", confidence=run.confidence, needs_human_review=bool(run.human_reviews),
            review_reasons=_reasons(run), warnings=run.warnings[:20], contains_synthetic_data=out.contains_synthetic_data,
            run_ids=[run.run_id],
            data=SearchData(request_id=request.id, request=request.model_dump(mode="json"), parse_notes=parse_notes,
                            products=products, supplier_count=len(out.suppliers), quotation_count=len(out.quotations),
                            sources=[s.model_dump(mode="json") for s in out.sources]))

    def verify_product(self, request_id: str | None, product_ids: list[str] | None) -> ToolResult[VerifyData]:
        if not request_id and not product_ids:
            raise ServiceError("INVALID_INPUT", "give a request_id, product_ids, or both")
        orchestrator = self._orchestrator()
        with self.session_factory() as db:
            request = None
            if request_id:
                row = self._request_row(db, request_id)
                request = ProcurementRequest.model_validate(row.payload)
                ids = self._candidate_ids(db, row, product_ids)
            else:
                ids = product_ids
            products = self._products(db, ids)
            run = orchestrator.verification.run(VerificationInput(
                products=products, quotations=load_quotations(db, ids), request=request), request_id=request_id)
            report = _require(run, "verification")
            save_verifications(db, report)
        labels = {p.id: f"{p.manufacturer_name} {p.model_number}" for p in products}
        items = [VerificationItem(
            product_id=r.product_id, label=labels[r.product_id], identity_verified=r.identity_verified,
            model_match=r.model_match, manufacturer_verified=r.manufacturer_verified,
            conflicts=[ConflictView(attribute=c.attribute, severity=c.severity.value, note=c.note,
                                    values=[ValueView(value=s.value_raw, source=EvidenceView.of(s.evidence)) for s in c.values])
                       for c in r.conflicts],
            missing_fields=r.missing_fields, stale_quotation_ids=r.stale_quotation_ids, notes=r.notes,
            confidence=r.confidence, review_reasons=[x.value for x in r.review_reasons]) for r in report.results]
        return ToolResult[VerifyData](
            tool="verify_product", confidence=run.confidence, needs_human_review=report.needs_review_count > 0,
            review_reasons=_reasons(run), warnings=run.warnings, run_ids=[run.run_id],
            contains_synthetic_data=any(p.is_synthetic for p in products),
            data=VerifyData(request_id=request_id, results=items, verified_count=report.verified_count,
                            needs_review_count=report.needs_review_count))

    def check_compliance(self, request_id: str, product_ids: list[str] | None) -> ToolResult[ComplianceData]:
        orchestrator = self._orchestrator()
        with self.session_factory() as db:
            row = self._request_row(db, request_id)
            ids = self._candidate_ids(db, row, product_ids)
            products = self._products(db, ids)
            run = orchestrator.compliance.run(ComplianceInput(
                request=ProcurementRequest.model_validate(row.payload), products=products,
                quotations=load_quotations(db, ids)), request_id=request_id)
            report = _require(run, "compliance check")
            save_compliance(db, report)
        labels = {p.id: f"{p.manufacturer_name} {p.model_number}" for p in products}
        verdict = {True: "eligible", None: "needs_review", False: "rejected"}
        items = [ComplianceItem(
            product_id=r.product_id, label=labels[r.product_id], verdict=verdict[r.mandatory_passed], confidence=r.confidence,
            findings=[FindingView(requirement=f.requirement, mandatory=f.mandatory, status=f.status.value,
                                  actual_value=f.actual_value, note=f.note,
                                  sources=[EvidenceView.of(e) for e in f.evidence]) for f in r.findings])
            for r in report.results]
        return ToolResult[ComplianceData](
            tool="check_compliance", confidence=run.confidence, needs_human_review=bool(report.needs_review_product_ids),
            review_reasons=_reasons(run), warnings=run.warnings, run_ids=[run.run_id],
            contains_synthetic_data=any(p.is_synthetic for p in products),
            data=ComplianceData(request_id=request_id, results=items, eligible_product_ids=report.eligible_product_ids,
                                needs_review_product_ids=report.needs_review_product_ids,
                                rejected_product_ids=report.rejected_product_ids))

    def compare_products(self, request_id: str, product_ids: list[str] | None,
                         exclude_rejected: bool) -> ToolResult[CompareData]:
        orchestrator = self._orchestrator()
        with self.session_factory() as db:
            row = self._request_row(db, request_id)
            ids = self._candidate_ids(db, row, product_ids)
            excluded: list[str] = []
            if exclude_rejected:
                verdicts = latest_compliance_verdicts(db, request_id)
                excluded = [p for p in ids if verdicts.get(p) is False]
                ids = [p for p in ids if p not in excluded]
            quotes = load_quotations(db, ids)
            if not quotes:
                raise ServiceError("NO_QUOTATIONS", "no price observations for the selected products")
            products = {p.id: p for p in self._products(db, ids)}
            names = self._supplier_names(db, {q.supplier_id for q in quotes})
            run = orchestrator.comparison.run(BidComparisonInput(
                request=ProcurementRequest.model_validate(row.payload), quotations=quotes), request_id=request_id)
            result = _require(run, "price comparison")
            save_comparison(db, result)
        rows = sorted(result.rows, key=lambda r: r.rank or 10**6)
        out = [QuoteComparison(
            rank=r.rank, quotation_id=r.quotation_id, product_id=r.product_id,
            label=f"{products[r.product_id].manufacturer_name} {products[r.product_id].model_number}",
            supplier=names.get(r.supplier_id, r.supplier_id), currency=r.breakdown.currency if r.breakdown else "?",
            quoted_unit_price=r.unit_price, unit_cost=r.breakdown.unit_cost if r.breakdown else None,
            total_cost=r.breakdown.total_known_cost if r.breakdown else None,
            cost_complete=bool(r.breakdown and r.breakdown.is_complete),
            missing_charges=r.breakdown.missing_components if r.breakdown else [],
            assumptions=r.breakdown.assumptions if r.breakdown else [], within_budget=r.within_budget,
            price_is_stale=r.price_is_stale, delivery_days=r.delivery_days, warranty_months=r.warranty_months,
            notes=r.notes, evidence=[EvidenceView.of(e) for e in r.evidence]) for r in rows]
        return ToolResult[CompareData](
            tool="compare_products", confidence=result.confidence, needs_human_review=result.needs_human_review,
            review_reasons=[x.value for x in result.review_reasons], warnings=run.warnings, run_ids=[run.run_id],
            contains_synthetic_data=any(p.is_synthetic for p in products.values()),
            data=CompareData(request_id=request_id, quantity=result.quantity, quotes=out,
                             best_quote_per_product=result.best_quote_per_product, excluded_product_ids=excluded,
                             notes=result.notes))

    def recommend_product(self, request_id: str, budget_is_hard_limit: bool) -> ToolResult[RecommendData]:
        orchestrator = self._orchestrator()
        with self.session_factory() as db:
            row = self._request_row(db, request_id)
            request = ProcurementRequest.model_validate(row.payload)
            if not row.candidate_product_ids:
                run = orchestrator.discover(DiscoveryInput(request=request))
                out = _require(run, "product discovery")
                saved = save_discovery(db, out)
                add_candidates(db, row, [saved.product_ids[d.product.id] for d in out.products])
                db.commit()
            data = load_analysis_input(db, request, list(row.candidate_product_ids or []), budget_is_hard_limit)
            if data is None:
                raise ServiceError("NO_CANDIDATES", "no products found for this request")
            analysis = orchestrator.analyse(data)
            save_analysis(db, analysis)
            if analysis.recommendation:
                row.status = analysis.recommendation.status
                db.commit()
        rec = analysis.recommendation
        if rec is None:
            failed = [f"{s.agent}: {s.error_codes}" for s in analysis.steps if s.status == "failed"]
            raise ServiceError("AGENT_FAILED", f"analysis failed at {failed}")
        return ToolResult[RecommendData](
            tool="recommend_product", confidence=rec.confidence,
            needs_human_review=rec.needs_human_review or bool(analysis.human_reviews),
            review_reasons=sorted({h.reason.value for h in analysis.human_reviews}),
            warnings=rec.notes, contains_synthetic_data=rec.contains_synthetic_data,
            run_ids=list(analysis.run_ids.values()),
            data=RecommendData(
                request_id=request_id, status=rec.status,
                recommended=rec.recommended.model_dump(mode="json") if rec.recommended else None,
                alternatives=[a.model_dump(mode="json") for a in rec.alternatives],
                rejected=[r.model_dump(mode="json") for r in rec.rejected], explanation=rec.explanation,
                weights=rec.weights, evidence=[EvidenceView.of(e) for e in rec.evidence],
                pipeline=[s.model_dump(mode="json") for s in analysis.steps]))

    def get_product_sources(self, product_id: str) -> ToolResult[SourcesData]:
        with self.session_factory() as db:
            p = load_product(db, product_id, apply_reviews=False)  # show every stored value, settled or not
            if p is None:
                raise ServiceError("NOT_FOUND", f"unknown product id(s): ['{product_id}']")
            quotes = load_quotations(db, [product_id])
            names = self._supplier_names(db, {q.supplier_id for q in quotes})
        data = SourcesData(
            product_id=p.id, manufacturer=p.manufacturer_name, model_number=p.model_number, product_name=p.product_name,
            datasheet_url=p.datasheet_url, is_synthetic=p.is_synthetic,
            specifications=[SourcedSpec(attribute=s.name, value=s.value_raw, numeric_value=s.value_numeric, unit=s.unit,
                                        source=EvidenceView.of(s.evidence)) for s in p.specifications],
            product_sources=[EvidenceView.of(e) for e in p.sources],
            quotations=[SourcedQuote(
                quotation_id=q.id, supplier=names.get(q.supplier_id, q.supplier_id), unit_price=q.unit_price,
                currency=q.currency, price_includes_tax=q.price_includes_tax, tax_rate_percent=q.tax_rate_percent,
                delivery_charge=q.delivery_charge, delivery_days=q.delivery_days, warranty_months=q.warranty_months,
                observed_at=q.observed_at, valid_until=q.valid_until.isoformat() if q.valid_until else None,
                source=EvidenceView.of(q.evidence)) for q in quotes])
        return ToolResult[SourcesData](tool="get_product_sources", confidence=1.0, needs_human_review=False,
                                       contains_synthetic_data=p.is_synthetic, data=data)

    def assess_vendor(self, request_id: str | None, supplier_ids: list[str] | None) -> ToolResult[VendorData]:
        if not request_id and not supplier_ids:
            raise ServiceError("INVALID_INPUT", "give a request_id (checks every supplier that quoted) and/or supplier_ids")
        orchestrator = self._orchestrator()
        with self.session_factory() as db:
            quotes = []
            ids: set[str] = set(supplier_ids or [])
            if request_id:
                row = self._request_row(db, request_id)
                quotes = load_quotations(db, self._candidate_ids(db, row, None))
                if not supplier_ids:
                    ids = {q.supplier_id for q in quotes}
            suppliers = load_suppliers(db, ids)
            missing = ids - {s.id for s in suppliers}
            if missing:
                raise ServiceError("NOT_FOUND", f"unknown supplier id(s): {sorted(missing)}")
            if not suppliers:
                raise ServiceError("NO_QUOTATIONS", "no suppliers have quoted for this request yet")
            if not quotes:
                from sqlalchemy import select

                from backend.app.models import SupplierQuotationRow
                pids = set(db.scalars(select(SupplierQuotationRow.product_id).where(SupplierQuotationRow.supplier_id.in_(ids))))
                quotes = load_quotations(db, list(pids))
            run = orchestrator.vendor.run(VendorInput(suppliers=suppliers, quotations=quotes), request_id=request_id)
            report = _require(run, "vendor verification")
            save_vendor_report(db, report)
        items = [VendorItem(
            supplier_id=a.supplier_id, supplier_name=a.supplier_name, summary=a.summary, reliability_score=a.reliability_score,
            needs_human_review=a.needs_human_review, confidence=a.confidence,
            checks=[VendorCheckView(check=c.check, status=c.status, note=c.note,
                                    sources=[EvidenceView.of(e) for e in c.evidence[:3]]) for c in a.checks])
            for a in report.results]
        return ToolResult[VendorData](
            tool="assess_vendor", confidence=run.confidence, needs_human_review=bool(report.unverified_supplier_ids),
            review_reasons=_reasons(run), warnings=run.warnings, run_ids=[run.run_id],
            data=VendorData(suppliers=items, unverified_supplier_ids=report.unverified_supplier_ids))

    def assess_delivery_risk(self, request_id: str, order_date: date | None,
                             product_ids: list[str] | None) -> ToolResult[DeliveryData]:
        orchestrator = self._orchestrator()
        with self.session_factory() as db:
            row = self._request_row(db, request_id)
            ids = self._candidate_ids(db, row, product_ids)
            quotes = load_quotations(db, ids)
            if not quotes:
                raise ServiceError("NO_QUOTATIONS", "no quotations (and so no lead times) for these products")
            products = {p.id: p for p in self._products(db, ids)}
            names = self._supplier_names(db, {q.supplier_id for q in quotes})
            run = orchestrator.delivery.run(DeliveryInput(
                request=ProcurementRequest.model_validate(row.payload), quotations=quotes, order_date=order_date),
                request_id=request_id)
            report = _require(run, "delivery risk assessment")
            save_delivery_report(db, report)
        order = {"high": 0, "unknown": 1, "medium": 2, "low": 3}
        items = [DeliveryItem(
            quotation_id=d.quotation_id, product_id=d.product_id,
            label=f"{products[d.product_id].manufacturer_name} {products[d.product_id].model_number}",
            supplier=names.get(d.supplier_id, d.supplier_id), risk_level=d.risk_level,
            promised_delivery_days=d.promised_delivery_days,
            expected_delivery_date=d.expected_delivery_date.isoformat() if d.expected_delivery_date else None,
            slack_days=d.slack_days, reasons=d.reasons, sources=[EvidenceView.of(e) for e in d.evidence],
            confidence=d.confidence) for d in sorted(report.results, key=lambda d: order[d.risk_level])]
        return ToolResult[DeliveryData](
            tool="assess_delivery_risk", confidence=run.confidence,
            needs_human_review=any(i.risk_level in ("high", "unknown") for i in items) and report.required_by is not None,
            review_reasons=_reasons(run), warnings=run.warnings, run_ids=[run.run_id],
            contains_synthetic_data=any(p.is_synthetic for p in products.values()),
            data=DeliveryData(request_id=request_id, order_date=report.order_date.isoformat(),
                              required_by=report.required_by.isoformat() if report.required_by else None, quotes=items))
