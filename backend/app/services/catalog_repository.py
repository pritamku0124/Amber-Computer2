"""Save shared-schema objects into the database (and map in-memory ids to stored ids).

* Manufacturers/suppliers/products are UPSERTED by identity, so the same product
  found in two runs is stored once.
* Spec values and evidence are added only if not already stored.
* Price observations are APPENDED (history is never edited). An identical
  observation (same product, supplier, price and timestamp) is not stored twice.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from agents.shared.schemas import (
    AnalysisInput,
    DeliveryReport,
    VendorReport,
    AnalysisResult,
    ComparisonResult,
    ComplianceReport,
    DiscoveryResult,
    ProcurementRequest,
    ProductRecord,
    ProductSpecification,
    RecommendationResult,
    SourceEvidence,
    SupplierQuotation,
    SupplierRecord,
    VerificationReport,
)
from backend.app.models import (
    ComparisonRow,
    HumanReview,
    DeliveryRiskAssessmentRow,
    VendorAssessmentRow,
    ComplianceResultRow,
    Manufacturer,
    ProcurementRequestRow,
    Product,
    ProductSource,
    ProductSpecificationRow,
    ProductVerificationRow,
    RecommendationRow,
    SourceEvidenceRow,
    Supplier,
    SupplierQuotationRow,
    UploadedDocument,
)
from verification.identity_matching.matcher import company_key
from verification.source_validation.prices import as_utc
from verification.specification_validation.requirements import values_agree


@dataclass
class SaveSummary:
    products_created: int = 0
    products_matched: int = 0
    specs_added: int = 0
    suppliers_created: int = 0
    quotations_added: int = 0
    quotations_skipped_duplicate: int = 0
    product_ids: dict[str, str] = field(default_factory=dict)  # in-memory id -> stored id
    supplier_ids: dict[str, str] = field(default_factory=dict)


def save_request(db: Session, req: ProcurementRequest, user_id: str | None = None) -> ProcurementRequestRow:
    row = db.get(ProcurementRequestRow, req.id)
    if row is None:
        row = ProcurementRequestRow(
            id=req.id, user_id=user_id, product_name=req.product_name, quantity=req.quantity,
            currency=req.currency, budget_per_unit=req.budget_per_unit, total_budget=req.total_budget,
            delivery_deadline=req.delivery_deadline, raw_text=req.raw_text,
            payload=req.model_dump(mode="json"),
        )
        db.add(row)
        db.flush()
    return row


def _evidence(db: Session, e: SourceEvidence) -> SourceEvidenceRow:
    """Reuse a stored evidence row with the same id, or the same location + excerpt."""
    row = db.get(SourceEvidenceRow, e.id)
    # Only link real uploaded documents; otherwise keep the name for traceability.
    doc_id = e.document_id if e.document_id and db.get(UploadedDocument, e.document_id) else None
    doc_name = e.document_name or (e.document_id if not doc_id else None)
    if row is None:
        row = db.scalar(select(SourceEvidenceRow).where(
            SourceEvidenceRow.source_type == e.source_type.value, SourceEvidenceRow.url.is_(e.url) if e.url is None else SourceEvidenceRow.url == e.url,
            SourceEvidenceRow.document_name.is_(None) if doc_name is None else SourceEvidenceRow.document_name == doc_name,
            SourceEvidenceRow.page.is_(None) if e.page is None else SourceEvidenceRow.page == e.page,
            SourceEvidenceRow.sheet.is_(None) if e.sheet is None else SourceEvidenceRow.sheet == e.sheet,
            SourceEvidenceRow.row.is_(None) if e.row is None else SourceEvidenceRow.row == e.row,
            SourceEvidenceRow.excerpt.is_(None) if e.excerpt is None else SourceEvidenceRow.excerpt == e.excerpt,
        ).limit(1))
    if row is None:
        row = SourceEvidenceRow(
            id=e.id, source_type=e.source_type.value, url=e.url, document_id=doc_id,
            document_name=doc_name,
            page=e.page, sheet=e.sheet, row=e.row, excerpt=e.excerpt, retrieved_at=e.retrieved_at,
            reliability=e.reliability, is_synthetic=e.is_synthetic,
        )
        db.add(row)
        db.flush()
    return row


def _ev_signature(source_type, url, document_name, page, sheet, row) -> tuple:
    return (source_type, url, document_name, page, sheet, row)


def save_product(db: Session, p: ProductRecord, summary: SaveSummary) -> Product:
    key = company_key(p.manufacturer_name)
    mfr = db.scalar(select(Manufacturer).where(Manufacturer.normalized_name == key))
    if mfr is None:
        mfr = Manufacturer(id=p.manufacturer_id or f"mfr_{p.id[4:]}", name=p.manufacturer_name, normalized_name=key)
        db.add(mfr)
        db.flush()

    variant = p.variant or ""
    row = db.scalar(select(Product).where(
        Product.manufacturer_id == mfr.id, Product.normalized_model == p.normalized_model, Product.variant == variant))
    if row is None:
        row = Product(id=p.id, manufacturer_id=mfr.id, model_number=p.model_number, normalized_model=p.normalized_model,
                      variant=variant, product_name=p.product_name, category=p.category,
                      datasheet_url=p.datasheet_url, is_synthetic=p.is_synthetic)
        db.add(row)
        db.flush()
        summary.products_created += 1
    else:
        summary.products_matched += 1
        row.datasheet_url = row.datasheet_url or p.datasheet_url
        row.category = row.category or p.category
    summary.product_ids[p.id] = row.id

    existing = {
        (s.name, s.value_raw, _ev_signature(s.evidence.source_type, s.evidence.url, s.evidence.document_name,
                                            s.evidence.page, s.evidence.sheet, s.evidence.row))
        for s in db.scalars(select(ProductSpecificationRow).where(ProductSpecificationRow.product_id == row.id))
    }
    for s in p.specifications:
        e = s.evidence
        sig = (s.name, s.value_raw, _ev_signature(e.source_type.value, e.url, e.document_name or e.document_id,
                                                  e.page, e.sheet, e.row))
        if sig in existing:
            continue
        existing.add(sig)
        db.add(ProductSpecificationRow(id=s.id, product_id=row.id, name=s.name, value_raw=s.value_raw,
                                       value_numeric=s.value_numeric, unit=s.unit, evidence_id=_evidence(db, e).id))
        summary.specs_added += 1

    linked = set(db.scalars(select(ProductSource.evidence_id).where(ProductSource.product_id == row.id)))
    for e in p.sources:
        ev = _evidence(db, e)
        if ev.id not in linked:
            db.add(ProductSource(id=f"psrc_{ev.id[3:]}"[:32], product_id=row.id, evidence_id=ev.id, role=e.source_type.value))
            linked.add(ev.id)
    db.flush()
    return row


def save_supplier(db: Session, s: SupplierRecord, summary: SaveSummary) -> Supplier:
    row = None
    if s.gstin:
        row = db.scalar(select(Supplier).where(Supplier.gstin == s.gstin))
    if row is None:
        row = db.scalar(select(Supplier).where(Supplier.normalized_name == company_key(s.name)))
    if row is None:
        row = Supplier(id=s.id, name=s.name, normalized_name=company_key(s.name), gstin=s.gstin,
                       gem_seller_id=s.gem_seller_id, website=s.website, location=s.location)
        db.add(row)
        db.flush()
        summary.suppliers_created += 1
    summary.supplier_ids[s.id] = row.id
    return row


def save_quotation(db: Session, q: SupplierQuotation, summary: SaveSummary) -> None:
    product_id = summary.product_ids[q.product_id]
    supplier_id = summary.supplier_ids[q.supplier_id]
    duplicate = db.scalar(select(SupplierQuotationRow.id).where(
        SupplierQuotationRow.product_id == product_id, SupplierQuotationRow.supplier_id == supplier_id,
        SupplierQuotationRow.unit_price == q.unit_price, SupplierQuotationRow.observed_at == q.observed_at))
    if duplicate:
        summary.quotations_skipped_duplicate += 1
        return
    fields = q.model_dump(exclude={"id", "product_id", "supplier_id", "evidence"})
    db.add(SupplierQuotationRow(id=q.id, product_id=product_id, supplier_id=supplier_id,
                                evidence_id=_evidence(db, q.evidence).id, **fields))
    summary.quotations_added += 1


def save_discovery(db: Session, result: DiscoveryResult) -> SaveSummary:
    summary = SaveSummary()
    for d in result.products:
        save_product(db, d.product, summary)
    for s in result.suppliers:
        save_supplier(db, s, summary)
    for q in result.quotations:
        if q.product_id in summary.product_ids and q.supplier_id in summary.supplier_ids:
            save_quotation(db, q, summary)
    db.commit()
    return summary


# ---------------------------------------------------------------- loading back into shared schemas


def _evidence_from_row(row: SourceEvidenceRow) -> SourceEvidence:
    return SourceEvidence(
        id=row.id, source_type=row.source_type, url=row.url, document_id=row.document_id,
        document_name=row.document_name, page=row.page, sheet=row.sheet, row=row.row, excerpt=row.excerpt,
        retrieved_at=as_utc(row.retrieved_at), reliability=row.reliability, is_synthetic=row.is_synthetic,
    )


def load_product(db: Session, product_id: str, apply_reviews: bool = True) -> ProductRecord | None:
    """Load a product. With apply_reviews, conflicts a reviewer has settled are applied
    (see apply_confirmed_values); with False, every stored value is returned (e.g. for the
    product-details page, which shows all sources)."""
    row = db.get(Product, product_id)
    if row is None:
        return None
    sources = [
        _evidence_from_row(ev) for ev in db.scalars(
            select(SourceEvidenceRow).join(ProductSource, ProductSource.evidence_id == SourceEvidenceRow.id)
            .where(ProductSource.product_id == row.id))
    ]
    specs = [
        ProductSpecification(id=s.id, name=s.name, value_raw=s.value_raw, value_numeric=s.value_numeric,
                             unit=s.unit, evidence=_evidence_from_row(s.evidence))
        for s in db.scalars(select(ProductSpecificationRow).where(ProductSpecificationRow.product_id == row.id))
    ]
    if apply_reviews:
        specs = apply_confirmed_values(db, row.id, specs)
    return ProductRecord(
        id=row.id, manufacturer_id=row.manufacturer_id, manufacturer_name=row.manufacturer.name,
        model_number=row.model_number, variant=row.variant or None, product_name=row.product_name,
        category=row.category, datasheet_url=row.datasheet_url, specifications=specs, sources=sources,
        is_synthetic=row.is_synthetic,
    )


# ---------------------------------------------------------------- human decisions fed back into the agents

SETTLED = ("approved", "resolved")


def apply_confirmed_values(db: Session, product_id: str, specs: list[ProductSpecification]) -> list[ProductSpecification]:
    """A reviewer settled a conflict ("90 W is correct"): keep only the values that agree with the
    confirmed one, and add the confirmation itself as evidence. Values set aside stay in the database
    (the product-details page still shows them); they are just not used for decisions."""
    reviews = db.scalars(select(HumanReview).where(
        HumanReview.entity_type == "product", HumanReview.entity_id == product_id,
        HumanReview.reason == "conflicting_specifications", HumanReview.status.in_(SETTLED))
        .order_by(HumanReview.resolved_at)).all()
    for r in reviews:  # oldest first: a later decision on the same attribute wins
        attr, confirmed = (r.details or {}).get("attribute"), (r.details or {}).get("confirmed_value")
        if not attr or confirmed is None:
            continue
        same_attr = [s for s in specs if s.name == attr]
        chosen = [s for s in same_attr if s.value_raw.strip().lower() == str(confirmed).strip().lower()]
        numeric = next((s.value_numeric for s in chosen if s.value_numeric is not None), None)
        if numeric is not None:
            keep = [s for s in same_attr if s.value_numeric is not None and values_agree(attr, s.value_numeric, numeric)]
        else:
            keep = chosen
        unit = next((s.unit for s in keep if s.unit), None)
        reviewer_spec = ProductSpecification(
            name=attr, value_raw=str(confirmed), value_numeric=numeric, unit=unit,
            evidence=SourceEvidence(
                source_type="user_input", reliability=0.9,
                excerpt=f"Confirmed by {r.resolution_note or 'a reviewer'} (review {r.id})"[:1000],
                **({"retrieved_at": as_utc(r.resolved_at)} if r.resolved_at else {})))
        specs = [s for s in specs if s.name != attr] + keep + [reviewer_spec]
    return specs


def supplier_attestations(db: Session, supplier_ids: set[str]) -> dict[str, list[SourceEvidence]]:
    """Approved 'unverified supplier' reviews become reviewer evidence for that supplier."""
    out: dict[str, list[SourceEvidence]] = {}
    for r in db.scalars(select(HumanReview).where(
            HumanReview.entity_type == "supplier", HumanReview.entity_id.in_(supplier_ids),
            HumanReview.reason == "unverified_supplier", HumanReview.status == "approved")):
        out.setdefault(r.entity_id, []).append(SourceEvidence(
            source_type="user_input", reliability=0.8,
            excerpt=f"review: supplier identity confirmed by {r.resolution_note or 'a reviewer'} (review {r.id})"[:1000],
            **({"retrieved_at": as_utc(r.resolved_at)} if r.resolved_at else {})))
    return out


def load_quotations(db: Session, product_ids: list[str]) -> list[SupplierQuotation]:
    rows = db.scalars(select(SupplierQuotationRow).where(SupplierQuotationRow.product_id.in_(product_ids))
                      .order_by(SupplierQuotationRow.observed_at))
    out = []
    for r in rows:
        fields = {c: getattr(r, c) for c in (
            "currency", "unit_price", "price_includes_tax", "tax_rate_percent", "discount_percent", "delivery_charge",
            "other_charges", "min_order_quantity", "available_quantity", "delivery_days", "warranty_months", "valid_until")}
        out.append(SupplierQuotation(id=r.id, product_id=r.product_id, supplier_id=r.supplier_id,
                                     observed_at=as_utc(r.observed_at), evidence=_evidence_from_row(r.evidence), **fields))
    return out


def load_suppliers(db: Session, supplier_ids: set[str]) -> list[SupplierRecord]:
    rows = db.scalars(select(Supplier).where(Supplier.id.in_(supplier_ids)))
    attested = supplier_attestations(db, supplier_ids)
    return [SupplierRecord(id=r.id, name=r.name, website=r.website, gstin=r.gstin, location=r.location,
                           gem_seller_id=r.gem_seller_id, evidence=attested.get(r.id, [])) for r in rows]


def add_candidates(db: Session, request_row: ProcurementRequestRow, product_ids: list[str]) -> None:
    current = list(request_row.candidate_product_ids or [])
    current += [p for p in product_ids if p not in current]
    request_row.candidate_product_ids = current  # assign a NEW list so SQLAlchemy notices the change


def save_verifications(db: Session, report: VerificationReport) -> int:
    for r in report.results:
        db.add(ProductVerificationRow(
            id=r.id, product_id=r.product_id, request_id=report.request_id, identity_verified=r.identity_verified,
            conflict_count=len(r.conflicts), confidence=r.confidence, needs_human_review=r.needs_human_review,
            result=r.model_dump(mode="json"),
        ))
    db.commit()
    return len(report.results)


def save_compliance(db: Session, report: ComplianceReport) -> int:
    for r in report.results:
        db.add(ComplianceResultRow(
            id=r.id, request_id=report.request_id, product_id=r.product_id, mandatory_passed=r.mandatory_passed,
            confidence=r.confidence, needs_human_review=r.needs_human_review, result=r.model_dump(mode="json"),
        ))
    db.commit()
    return len(report.results)


def save_comparison(db: Session, result: ComparisonResult) -> None:
    db.add(ComparisonRow(id=result.id, request_id=result.request_id, confidence=result.confidence,
                         result=result.model_dump(mode="json")))
    db.commit()


def latest_compliance_verdicts(db: Session, request_id: str) -> dict[str, bool | None]:
    """product_id -> mandatory_passed from the most recent compliance check of this request."""
    rows = db.scalars(select(ComplianceResultRow).where(ComplianceResultRow.request_id == request_id)
                      .order_by(ComplianceResultRow.created_at))
    return {r.product_id: r.mandatory_passed for r in rows}  # later rows overwrite earlier ones


def save_recommendation(db: Session, rec: RecommendationResult) -> None:
    db.add(RecommendationRow(
        id=rec.id, request_id=rec.request_id, status=rec.status, confidence=rec.confidence,
        recommended_product_id=rec.recommended.product_id if rec.recommended else None,
        needs_human_review=rec.needs_human_review, result=rec.model_dump(mode="json"),
    ))
    db.commit()


def save_analysis(db: Session, analysis: AnalysisResult) -> None:
    """Store every stage's output of an orchestrated analysis."""
    if analysis.verification:
        save_verifications(db, analysis.verification)
    if analysis.compliance:
        save_compliance(db, analysis.compliance)
    if analysis.comparison:
        save_comparison(db, analysis.comparison)
    if analysis.vendors:
        save_vendor_report(db, analysis.vendors)
    if analysis.delivery:
        save_delivery_report(db, analysis.delivery)
    if analysis.recommendation:
        save_recommendation(db, analysis.recommendation)


def load_analysis_input(db: Session, request: ProcurementRequest, product_ids: list[str],
                        budget_is_hard_limit: bool = True) -> AnalysisInput | None:
    products = [p for p in (load_product(db, pid) for pid in product_ids) if p is not None]
    if not products:
        return None
    quotes = load_quotations(db, [p.id for p in products])
    return AnalysisInput(request=request, products=products, quotations=quotes,
                         suppliers=load_suppliers(db, {q.supplier_id for q in quotes}),
                         budget_is_hard_limit=budget_is_hard_limit)


def save_vendor_report(db: Session, report: VendorReport) -> None:
    for a in report.results:
        db.add(VendorAssessmentRow(id=a.id, supplier_id=a.supplier_id, reliability_score=a.reliability_score,
                                   confidence=a.confidence, result=a.model_dump(mode="json")))
    db.commit()


def save_delivery_report(db: Session, report: DeliveryReport) -> None:
    for d in report.results:
        db.add(DeliveryRiskAssessmentRow(id=d.id, request_id=report.request_id, product_id=d.product_id,
                                         supplier_id=d.supplier_id, risk_level=d.risk_level, confidence=d.confidence,
                                         result=d.model_dump(mode="json")))
    db.commit()
