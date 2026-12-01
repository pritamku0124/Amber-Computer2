"""Read-only views for the frontend, plus human review decisions.

These endpoints only READ what the agents stored (latest result per product / supplier),
so every number the UI shows comes from a real agent run or a real record.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from agents.shared.schemas.common import StrictModel
from backend.app.core.config import PROJECT_ROOT, settings
from backend.app.models import (
    AgentRun,
    ComparisonRow,
    ComplianceResultRow,
    DeliveryRiskAssessmentRow,
    HumanReview,
    McpToolLog,
    ProcurementRequestRow,
    Product,
    ProductVerificationRow,
    RecommendationRow,
    Supplier,
    SupplierQuotationRow,
    VendorAssessmentRow,
)
from backend.app.services.catalog_repository import load_product, load_quotations
from verification.source_validation.reliability import identity_confidence

from .deps import Authenticated, get_db, get_session_factory

router = APIRouter(prefix="/api/v1", tags=["views"], dependencies=[Authenticated])


def _latest_by(rows, key) -> dict:
    """rows ordered oldest -> newest; later rows overwrite earlier ones."""
    out = {}
    for r in rows:
        out[key(r)] = r
    return out


# ---------------------------------------------------------------- requests


@router.get("/requests")
def list_requests(db: Session = Depends(get_db), limit: int = Query(50, ge=1, le=200)) -> list[dict]:
    rows = db.scalars(select(ProcurementRequestRow).order_by(ProcurementRequestRow.created_at.desc()).limit(limit)).all()
    open_reviews = dict(db.execute(select(HumanReview.request_id, func.count()).where(HumanReview.status == "open")
                                   .group_by(HumanReview.request_id)).all())
    return [{
        "id": r.id, "product_name": r.product_name, "quantity": r.quantity, "status": r.status,
        "created_at": r.created_at, "budget_per_unit": r.budget_per_unit, "total_budget": r.total_budget,
        "currency": r.currency, "delivery_deadline": r.delivery_deadline,
        "candidate_count": len(r.candidate_product_ids or []), "open_reviews": open_reviews.get(r.id, 0),
    } for r in rows]


@router.get("/requests/{request_id}/workspace")
def workspace(request_id: str, db: Session = Depends(get_db)) -> dict:
    """Everything the request screens show: candidates and the latest result of every agent."""
    row = db.get(ProcurementRequestRow, request_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "request not found")
    ids = list(row.candidate_product_ids or [])
    products = [p for p in (load_product(db, pid) for pid in ids) if p is not None]
    quotes = load_quotations(db, [p.id for p in products])
    supplier_ids = {q.supplier_id for q in quotes}
    suppliers = {s.id: s.name for s in db.scalars(select(Supplier).where(Supplier.id.in_(supplier_ids)))}

    candidates = []
    for p in products:
        conf, types, official = identity_confidence(p)
        pq = [q for q in quotes if q.product_id == p.id]
        candidates.append({
            "id": p.id, "manufacturer": p.manufacturer_name, "model_number": p.model_number, "product_name": p.product_name,
            "category": p.category, "identity_confidence": conf, "source_types": [t.value for t in types],
            "has_official_source": official, "spec_attributes": sorted({s.name for s in p.specifications}),
            "quotation_count": len(pq), "lowest_unit_price": min((q.unit_price for q in pq), default=None),
            "suppliers": sorted({suppliers.get(q.supplier_id, q.supplier_id) for q in pq}), "is_synthetic": p.is_synthetic,
        })

    def latest(model, *where, key):
        rows = db.scalars(select(model).where(*where).order_by(model.created_at)).all()
        return _latest_by(rows, key)

    verification = latest(ProductVerificationRow, ProductVerificationRow.request_id == request_id, key=lambda r: r.product_id)
    compliance = latest(ComplianceResultRow, ComplianceResultRow.request_id == request_id, key=lambda r: r.product_id)
    delivery = latest(DeliveryRiskAssessmentRow, DeliveryRiskAssessmentRow.request_id == request_id,
                      key=lambda r: (r.product_id, r.supplier_id))
    vendors = latest(VendorAssessmentRow, VendorAssessmentRow.supplier_id.in_(supplier_ids), key=lambda r: r.supplier_id)
    comparison = db.scalars(select(ComparisonRow).where(ComparisonRow.request_id == request_id)
                            .order_by(ComparisonRow.created_at.desc()).limit(1)).first()
    recommendation = db.scalars(select(RecommendationRow).where(RecommendationRow.request_id == request_id)
                                .order_by(RecommendationRow.created_at.desc()).limit(1)).first()
    reviews = db.scalars(select(HumanReview).where(HumanReview.request_id == request_id, HumanReview.status == "open")
                         .order_by(HumanReview.created_at.desc())).all()
    return {
        "request": row.payload, "status": row.status, "created_at": row.created_at,
        "candidates": candidates, "suppliers": suppliers,
        "verification": {k: v.result for k, v in verification.items()},
        "compliance": {k: v.result for k, v in compliance.items()},
        "comparison": comparison.result if comparison else None,
        "recommendation": recommendation.result if recommendation else None,
        "vendors": {k: v.result for k, v in vendors.items()},
        "delivery": [v.result for v in delivery.values()],
        "open_reviews": [_review(r) for r in reviews],
    }


@router.get("/products/{product_id}")
def product_detail(product_id: str, session_factory=Depends(get_session_factory)) -> dict:
    from mcp_server.service import ProcurementService, ServiceError

    try:
        return ProcurementService(session_factory, registry=None).get_product_sources(product_id).data.model_dump(mode="json")
    except ServiceError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


# ---------------------------------------------------------------- human reviews


def _review(r: HumanReview) -> dict:
    return {"id": r.id, "request_id": r.request_id, "entity_type": r.entity_type, "entity_id": r.entity_id,
            "reason": r.reason, "severity": r.severity, "description": r.description, "details": r.details,
            "status": r.status, "resolution_note": r.resolution_note, "created_at": r.created_at,
            "resolved_at": r.resolved_at}


@router.get("/reviews")
def list_reviews(db: Session = Depends(get_db), status_filter: str = Query("open", alias="status"),
                 request_id: str | None = None, limit: int = Query(200, ge=1, le=500)) -> list[dict]:
    q = select(HumanReview).order_by(HumanReview.created_at.desc()).limit(limit)
    if status_filter != "all":
        q = q.where(HumanReview.status == status_filter)
    if request_id:
        q = q.where(HumanReview.request_id == request_id)
    return [_review(r) for r in db.scalars(q)]


class ReviewDecision(StrictModel):
    decision: Literal["approved", "rejected", "resolved"]
    reviewer: str = Field(min_length=2, max_length=100)
    note: str = Field(min_length=3, max_length=2000)
    # For a conflict: which of the listed source values is correct. The next analysis uses it.
    confirmed_value: str | None = Field(default=None, max_length=500)


@router.post("/reviews/{review_id}/decision")
def decide_review(review_id: str, body: ReviewDecision, db: Session = Depends(get_db)) -> dict:
    r = db.get(HumanReview, review_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "review not found")
    if r.status != "open":
        raise HTTPException(status.HTTP_409_CONFLICT, f"review already {r.status}")
    if body.confirmed_value is not None:
        values = [str(v.get("value")) for v in (r.details or {}).get("values", [])]
        if r.reason != "conflicting_specifications" or r.entity_type != "product" or not values:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "confirmed_value only applies to a product conflict")
        if body.decision == "rejected":
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "a rejected review cannot confirm a value")
        if body.confirmed_value not in values:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"confirmed_value must be one of {values}")
        r.details = {**(r.details or {}), "confirmed_value": body.confirmed_value}  # new dict: SQLAlchemy sees the change
    r.status = body.decision
    r.resolution_note = f"{body.reviewer}: {body.note}"
    r.resolved_at = datetime.now(timezone.utc)
    db.commit()
    return _review(r)


# ---------------------------------------------------------------- agent runs


@router.get("/agent-runs")
def list_runs(db: Session = Depends(get_db), request_id: str | None = None, agent: str | None = None,
              status_filter: str | None = Query(None, alias="status"), limit: int = Query(100, ge=1, le=500)) -> list[dict]:
    q = select(AgentRun).order_by(AgentRun.started_at.desc()).limit(limit)
    if request_id:
        q = q.where(AgentRun.request_id == request_id)
    if agent:
        q = q.where(AgentRun.agent_name == agent)
    if status_filter:
        q = q.where(AgentRun.status == status_filter)
    return [{"id": r.id, "request_id": r.request_id, "agent_name": r.agent_name, "status": r.status,
             "confidence": r.confidence, "started_at": r.started_at, "duration_ms": r.duration_ms,
             "errors": r.errors or []} for r in db.scalars(q)]


@router.get("/agent-runs/{run_id}")
def get_run(run_id: str, db: Session = Depends(get_db)) -> dict:
    r = db.get(AgentRun, run_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "run not found")
    return {"id": r.id, "request_id": r.request_id, "agent_name": r.agent_name, "status": r.status,
            "confidence": r.confidence, "started_at": r.started_at, "finished_at": r.finished_at,
            "duration_ms": r.duration_ms, "errors": r.errors or [], "input": r.input, "output": r.output}


# ---------------------------------------------------------------- MCP status


@router.get("/mcp/status")
async def mcp_status(session_factory=Depends(get_session_factory)) -> dict:
    from mcp_server.server import create_server
    from mcp_server.service import ProcurementService

    server = create_server(ProcurementService(session_factory, registry=None))
    tools = await server.list_tools()
    with session_factory() as db:
        stats = db.execute(select(McpToolLog.tool_name, McpToolLog.status, func.count(), func.avg(McpToolLog.duration_ms))
                           .group_by(McpToolLog.tool_name, McpToolLog.status)).all()
        recent = db.scalars(select(McpToolLog).order_by(McpToolLog.created_at.desc()).limit(30)).all()
    usage: dict[str, dict] = {}
    for name, st, count, avg in stats:
        u = usage.setdefault(name, {"calls": 0, "errors": 0, "avg_ms": None})
        u["calls"] += count
        if st != "ok":
            u["errors"] += count
        else:
            u["avg_ms"] = round(avg) if avg is not None else None
    python = str(PROJECT_ROOT / ".venv" / "Scripts" / "python.exe") if sys.platform == "win32" else sys.executable
    return {
        "server": {"name": "procurement-intelligence", "version": "0.10.0", "transports": ["stdio", "streamable-http"],
                   "http_token_configured": bool(settings.mcp_api_key and len(settings.mcp_api_key) >= 16)},
        "tools": [{"name": t.name, "title": t.title, "description": t.description,
                   "read_only": bool(t.annotations and t.annotations.read_only_hint),
                   "required_args": t.input_schema.get("required", []),
                   "usage": usage.get(t.name, {"calls": 0, "errors": 0, "avg_ms": None})} for t in tools],
        "recent_calls": [{"id": c.id, "tool": c.tool_name, "status": c.status, "duration_ms": c.duration_ms,
                          "error": c.error, "created_at": c.created_at} for c in recent],
        "stdio_config": {"mcpServers": {"procurement-intelligence": {
            "command": python, "args": ["-m", "mcp_server.server"], "env": {"PYTHONPATH": str(PROJECT_ROOT)}}}},
    }


# ---------------------------------------------------------------- dashboard


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db)) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=1)
    by_status = dict(db.execute(select(ProcurementRequestRow.status, func.count()).group_by(ProcurementRequestRow.status)).all())
    open_by_severity = dict(db.execute(select(HumanReview.severity, func.count()).where(HumanReview.status == "open")
                                       .group_by(HumanReview.severity)).all())
    runs_24h = dict(db.execute(select(AgentRun.status, func.count()).where(AgentRun.started_at >= since)
                               .group_by(AgentRun.status)).all())
    agent_perf = [{"agent": a, "runs": n, "avg_ms": round(avg) if avg is not None else None}
                  for a, n, avg in db.execute(select(AgentRun.agent_name, func.count(), func.avg(AgentRun.duration_ms))
                                              .group_by(AgentRun.agent_name)).all()]
    mcp = dict(db.execute(select(McpToolLog.status, func.count()).group_by(McpToolLog.status)).all())
    count = lambda model: db.scalar(select(func.count()).select_from(model))  # noqa: E731
    recs = dict(db.execute(select(RecommendationRow.status, func.count()).group_by(RecommendationRow.status)).all())
    return {
        "requests": {"total": sum(by_status.values()), "by_status": by_status},
        "reviews": {"open": sum(open_by_severity.values()), "open_by_severity": open_by_severity},
        "agent_runs_24h": {"total": sum(runs_24h.values()), "by_status": runs_24h},
        "agent_performance": sorted(agent_perf, key=lambda x: x["agent"]),
        "recommendations": recs,
        "mcp_calls": {"total": sum(mcp.values()), "by_status": mcp},
        "catalog": {"products": count(Product), "suppliers": count(Supplier), "price_observations": count(SupplierQuotationRow),
                    "synthetic_products": db.scalar(select(func.count()).select_from(Product).where(Product.is_synthetic))},
        "sample_data_enabled": settings.sample_data_enabled,
        "recent_requests": list_requests(db, limit=6),
    }
