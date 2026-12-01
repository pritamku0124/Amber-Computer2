"""Procurement request endpoints: parse free text, create a request, run discovery."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import Field
from sqlalchemy.orm import Session

from agents.bid_comparison.agent import BidComparisonAgent
from agents.compliance.agent import ComplianceAgent
from agents.delivery_risk.agent import DeliveryRiskAgent
from agents.orchestrator.orchestrator import ProcurementOrchestrator
from agents.product_discovery.agent import ProductDiscoveryAgent
from agents.product_discovery.request_parser import ParsedRequest, parse_request
from agents.product_verification.agent import ProductVerificationAgent
from agents.shared.schemas import (
    AgentExecutionResult,
    AnalysisResult,
    BidComparisonInput,
    ComparisonResult,
    ComplianceInput,
    ComplianceReport,
    DeliveryInput,
    DeliveryReport,
    DeliveryUpdate,
    DiscoveryInput,
    DiscoveryResult,
    ProcurementRequest,
    VendorInput,
    VendorReport,
    VerificationInput,
    VerificationReport,
)
from agents.shared.schemas.common import StrictModel
from agents.vendor_verification.agent import VendorVerificationAgent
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

from .deps import Authenticated, get_db, get_llm_client, get_registry, get_session_factory

router = APIRouter(prefix="/api/v1/requests", tags=["procurement requests"], dependencies=[Authenticated])


class ParseBody(StrictModel):
    text: str = Field(min_length=1, max_length=5000)


class DiscoverBody(StrictModel):
    manufacturer_urls: list[str] = Field(default_factory=list, max_length=20)
    supplier_urls: list[str] = Field(default_factory=list, max_length=20)
    sources: list[str] | None = None
    max_results: int = Field(default=20, ge=1, le=100)


class DiscoverResponse(StrictModel):
    run: AgentExecutionResult[DiscoveryResult]
    saved: dict


@router.post("/parse", response_model=ParsedRequest)
def parse(body: ParseBody, llm=Depends(get_llm_client)) -> ParsedRequest:
    """Turn free text into a ProcurementRequest (not saved; review it, then POST /requests)."""
    return parse_request(body.text, llm=llm)


@router.post("", response_model=ProcurementRequest, status_code=status.HTTP_201_CREATED)
def create(req: ProcurementRequest, db: Session = Depends(get_db)) -> ProcurementRequest:
    if db.get(ProcurementRequestRow, req.id):
        raise HTTPException(status.HTTP_409_CONFLICT, f"request {req.id} already exists")
    save_request(db, req)
    db.commit()
    return req


@router.get("/{request_id}", response_model=ProcurementRequest)
def get(request_id: str, db: Session = Depends(get_db)) -> ProcurementRequest:
    row = db.get(ProcurementRequestRow, request_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "request not found")
    return ProcurementRequest.model_validate(row.payload)


@router.post("/{request_id}/discover", response_model=DiscoverResponse)
def discover(request_id: str, body: DiscoverBody, db: Session = Depends(get_db),
             registry=Depends(get_registry), session_factory=Depends(get_session_factory)) -> DiscoverResponse:
    row = db.get(ProcurementRequestRow, request_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "request not found")
    agent = ProductDiscoveryAgent(registry, run_logger=make_run_logger(session_factory))
    run = agent.run(DiscoveryInput(request=ProcurementRequest.model_validate(row.payload), **body.model_dump()))
    saved = {}
    if run.output is not None:
        summary = save_discovery(db, run.output)
        saved = {k: v for k, v in vars(summary).items() if not isinstance(v, dict)}
        add_candidates(db, row, [summary.product_ids[d.product.id] for d in run.output.products])
        row.status = "discovered"
        db.commit()
    return DiscoverResponse(run=run, saved=saved)


def _request_and_candidates(db: Session, request_id: str):
    row = db.get(ProcurementRequestRow, request_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "request not found")
    ids = list(row.candidate_product_ids or [])
    products = [p for p in (load_product(db, pid) for pid in ids) if p is not None]
    if not products:
        raise HTTPException(status.HTTP_409_CONFLICT, "no candidate products yet: run /discover or upload documents first")
    return row, products


class VerifyResponse(StrictModel):
    run: AgentExecutionResult[VerificationReport]
    saved_results: int


@router.post("/{request_id}/verify", response_model=VerifyResponse)
def verify(request_id: str, db: Session = Depends(get_db),
           session_factory=Depends(get_session_factory)) -> VerifyResponse:
    """Verify every candidate product of this request (from discovery and uploaded documents)."""
    row, products = _request_and_candidates(db, request_id)
    agent = ProductVerificationAgent(run_logger=make_run_logger(session_factory))
    run = agent.run(VerificationInput(products=products, quotations=load_quotations(db, [p.id for p in products]),
                                      request=ProcurementRequest.model_validate(row.payload)))
    saved = save_verifications(db, run.output) if run.output else 0
    if run.output:
        row.status = "verified"
        db.commit()
    return VerifyResponse(run=run, saved_results=saved)


class ComplianceResponse(StrictModel):
    run: AgentExecutionResult[ComplianceReport]
    saved_results: int


@router.post("/{request_id}/compliance", response_model=ComplianceResponse)
def compliance(request_id: str, db: Session = Depends(get_db),
               session_factory=Depends(get_session_factory)) -> ComplianceResponse:
    """Check every candidate product against the request's requirements."""
    row, products = _request_and_candidates(db, request_id)
    agent = ComplianceAgent(run_logger=make_run_logger(session_factory))
    run = agent.run(ComplianceInput(request=ProcurementRequest.model_validate(row.payload), products=products,
                                    quotations=load_quotations(db, [p.id for p in products])))
    saved = save_compliance(db, run.output) if run.output else 0
    if run.output:
        row.status = "compliance_checked"
        db.commit()
    return ComplianceResponse(run=run, saved_results=saved)


class CompareBody(StrictModel):
    product_ids: list[str] | None = None  # compare only these
    exclude_rejected: bool = True  # skip products the latest compliance check rejected


class CompareResponse(StrictModel):
    run: AgentExecutionResult[ComparisonResult]
    excluded_product_ids: list[str]


@router.post("/{request_id}/compare", response_model=CompareResponse)
def compare(request_id: str, body: CompareBody | None = None, db: Session = Depends(get_db),
            session_factory=Depends(get_session_factory)) -> CompareResponse:
    """Total cost of every current quote for the candidate products, ranked on price."""
    body = body or CompareBody()
    row, products = _request_and_candidates(db, request_id)
    ids = [p.id for p in products if body.product_ids is None or p.id in body.product_ids]
    excluded: list[str] = []
    if body.exclude_rejected:
        verdicts = latest_compliance_verdicts(db, request_id)
        excluded = [pid for pid in ids if verdicts.get(pid) is False]
        ids = [pid for pid in ids if pid not in excluded]
    quotes = load_quotations(db, ids)
    if not quotes:
        raise HTTPException(status.HTTP_409_CONFLICT, "no price observations for the selected products")
    agent = BidComparisonAgent(run_logger=make_run_logger(session_factory))
    run = agent.run(BidComparisonInput(request=ProcurementRequest.model_validate(row.payload), quotations=quotes))
    if run.output:
        save_comparison(db, run.output)
        row.status = "compared"
        db.commit()
    return CompareResponse(run=run, excluded_product_ids=excluded)


class RecommendBody(StrictModel):
    budget_is_hard_limit: bool = True  # False: over-budget options are penalised, not rejected


def _analyse_candidates(db: Session, row: ProcurementRequestRow, budget_is_hard_limit: bool,
                        orchestrator: ProcurementOrchestrator) -> AnalysisResult:
    data = load_analysis_input(db, ProcurementRequest.model_validate(row.payload),
                               list(row.candidate_product_ids or []), budget_is_hard_limit)
    if data is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "no candidate products yet: run /discover or upload documents first")
    analysis = orchestrator.analyse(data)
    save_analysis(db, analysis)
    if analysis.recommendation:
        row.status = analysis.recommendation.status
        db.commit()
    return analysis


@router.post("/{request_id}/recommend", response_model=AnalysisResult)
def recommend(request_id: str, body: RecommendBody | None = None, db: Session = Depends(get_db),
              session_factory=Depends(get_session_factory)) -> AnalysisResult:
    """Verify -> check compliance -> compare costs -> recommend, for this request's candidates."""
    row = db.get(ProcurementRequestRow, request_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "request not found")
    orchestrator = ProcurementOrchestrator(run_logger=make_run_logger(session_factory))
    return _analyse_candidates(db, row, (body or RecommendBody()).budget_is_hard_limit, orchestrator)


class RunBody(DiscoverBody):
    budget_is_hard_limit: bool = True


class RunResponse(StrictModel):
    discovery: AgentExecutionResult[DiscoveryResult]
    analysis: AnalysisResult | None


@router.post("/{request_id}/run", response_model=RunResponse)
def run_pipeline(request_id: str, body: RunBody | None = None, db: Session = Depends(get_db),
                 registry=Depends(get_registry), session_factory=Depends(get_session_factory)) -> RunResponse:
    """The whole workflow in one call: discover, then analyse every candidate."""
    body = body or RunBody()
    row = db.get(ProcurementRequestRow, request_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "request not found")
    orchestrator = ProcurementOrchestrator(registry, run_logger=make_run_logger(session_factory))
    request = ProcurementRequest.model_validate(row.payload)
    disc = orchestrator.discover(DiscoveryInput(request=request, **body.model_dump(exclude={"budget_is_hard_limit"})))
    if disc.output is None:
        return RunResponse(discovery=disc, analysis=None)
    summary = save_discovery(db, disc.output)
    add_candidates(db, row, [summary.product_ids[d.product.id] for d in disc.output.products])
    db.commit()
    if not row.candidate_product_ids:
        return RunResponse(discovery=disc, analysis=None)
    return RunResponse(discovery=disc, analysis=_analyse_candidates(db, row, body.budget_is_hard_limit, orchestrator))


class VendorResponse(StrictModel):
    run: AgentExecutionResult[VendorReport]


@router.post("/{request_id}/vendors", response_model=VendorResponse)
def vendors(request_id: str, db: Session = Depends(get_db), session_factory=Depends(get_session_factory)) -> VendorResponse:
    """Check every supplier that quoted for this request's candidates."""
    row, products = _request_and_candidates(db, request_id)
    quotes = load_quotations(db, [p.id for p in products])
    suppliers = load_suppliers(db, {q.supplier_id for q in quotes})
    if not suppliers:
        raise HTTPException(status.HTTP_409_CONFLICT, "no suppliers have quoted for this request yet")
    run = VendorVerificationAgent(run_logger=make_run_logger(session_factory)).run(
        VendorInput(suppliers=suppliers, quotations=quotes), request_id=request_id)
    if run.output:
        save_vendor_report(db, run.output)
    return VendorResponse(run=run)


class DeliveryBody(StrictModel):
    order_date: date | None = None
    updates: list[DeliveryUpdate] = []


class DeliveryResponse(StrictModel):
    run: AgentExecutionResult[DeliveryReport]


@router.post("/{request_id}/delivery", response_model=DeliveryResponse)
def delivery(request_id: str, body: DeliveryBody | None = None, db: Session = Depends(get_db),
             session_factory=Depends(get_session_factory)) -> DeliveryResponse:
    """Delivery risk of every current quote against the request's deadline."""
    body = body or DeliveryBody()
    row, products = _request_and_candidates(db, request_id)
    quotes = load_quotations(db, [p.id for p in products])
    if not quotes:
        raise HTTPException(status.HTTP_409_CONFLICT, "no quotations for this request yet")
    run = DeliveryRiskAgent(run_logger=make_run_logger(session_factory)).run(DeliveryInput(
        request=ProcurementRequest.model_validate(row.payload), quotations=quotes, order_date=body.order_date,
        updates=body.updates), request_id=request_id)
    if run.output:
        save_delivery_report(db, run.output)
    return DeliveryResponse(run=run)
