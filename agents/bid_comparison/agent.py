"""Price & Bid Comparison Agent.

Input : BidComparisonInput (request + price observations [+ product filter])
Output: ComparisonResult: one row per CURRENT quote with a full cost breakdown, a price
        ranking, and the best quote per product.

Steps:
 1. Keep only the latest observation per (product, supplier); older ones are history.
 2. Quotes in another currency are marked not comparable (we never invent exchange rates).
 3. compute_cost() for each quote; check budget and freshness.
 4. Rank comparable quotes: complete before incomplete, fresh before stale, then unit cost.
This ranks PRICE only. The Recommendation Agent weighs price against compliance,
warranty, delivery and supplier reliability.
"""
from __future__ import annotations

from agents.shared.base_agent import AgentFailure, BaseAgent, RunContext
from agents.shared.schemas import (
    BidComparisonInput,
    ComparisonResult,
    CostComparisonRow,
    ReviewReason,
    Severity,
    SupplierQuotation,
    utcnow,
)
from backend.app.core.config import settings
from verification.source_validation.prices import as_utc, stale_quotations

from .costing import budget_check, compute_cost


def latest_per_pair(quotes: list[SupplierQuotation]) -> tuple[list[SupplierQuotation], list[str]]:
    latest: dict[tuple[str, str], SupplierQuotation] = {}
    for q in quotes:
        key = (q.product_id, q.supplier_id)
        if key not in latest or as_utc(q.observed_at) > as_utc(latest[key].observed_at):
            latest[key] = q
    keep = set(id(q) for q in latest.values())
    return list(latest.values()), [q.id for q in quotes if id(q) not in keep]


def _row_confidence(row: CostComparisonRow) -> float:
    if not row.comparable or row.breakdown is None:
        return 0.0
    c = 1.0 if row.breakdown.is_complete else 0.6
    return c * (0.8 if row.price_is_stale else 1.0)


class BidComparisonAgent(BaseAgent[BidComparisonInput, ComparisonResult]):
    name = "bid_comparison"
    input_model = BidComparisonInput

    def execute(self, data: BidComparisonInput, ctx: RunContext) -> ComparisonResult:
        req = data.request
        quotes = [q for q in data.quotations if data.product_ids is None or q.product_id in data.product_ids]
        if not quotes:
            raise AgentFailure("NO_QUOTATIONS", "no price observations for the selected products")
        current, superseded = latest_per_pair(quotes)
        notes = [f"{len(superseded)} older price observation(s) kept as history, not compared"] if superseded else []

        as_of = data.as_of or utcnow()
        stale = stale_quotations(current, as_of, data.stale_after_days or settings.price_stale_after_days)
        total_budget = req.total_budget or (req.budget_per_unit * req.quantity if req.budget_per_unit else None)

        rows: list[CostComparisonRow] = []
        for q in current:
            row_notes = [f"stale: {stale[q.id]}"] if q.id in stale else []
            common = dict(product_id=q.product_id, supplier_id=q.supplier_id, quotation_id=q.id, unit_price=q.unit_price,
                          price_is_stale=q.id in stale, delivery_days=q.delivery_days,
                          warranty_months=q.warranty_months, evidence=[q.evidence])
            if q.currency != req.currency:
                rows.append(CostComparisonRow(**common, comparable=False, notes=row_notes + [
                    f"quoted in {q.currency}, request is in {req.currency}; no exchange rate applied"]))
                continue
            breakdown, supply_notes = compute_cost(q, req.quantity)
            fits, budget_note = budget_check(breakdown, total_budget)
            rows.append(CostComparisonRow(**common, breakdown=breakdown, within_budget=fits,
                                          notes=row_notes + supply_notes + ([budget_note] if budget_note else [])))

        comparable = [r for r in rows if r.comparable]
        comparable.sort(key=lambda r: (not r.breakdown.is_complete, r.price_is_stale, r.breakdown.unit_cost))
        for rank, r in enumerate(comparable, start=1):
            r.rank = rank
        ranking = [r.quotation_id for r in comparable]
        best: dict[str, str] = {}
        for r in comparable:
            best.setdefault(r.product_id, r.quotation_id)

        # A cheaper-looking incomplete quote may really cost more: say so explicitly.
        complete = [r for r in comparable if r.breakdown.is_complete]
        cheaper_incomplete = [r for r in comparable if not r.breakdown.is_complete and complete
                              and r.breakdown.unit_cost < complete[0].breakdown.unit_cost]
        for r in cheaper_incomplete:
            r.notes.append(f"looks cheaper than the best complete quote, but {r.breakdown.missing_components} "
                           "are unknown; get them before deciding")

        reasons: list[ReviewReason] = []
        if comparable and not comparable[0].breakdown.is_complete:
            reasons.append(ReviewReason.MISSING_MANDATORY_INFO)
            ctx.review(entity_type="quotation", entity_id=comparable[0].quotation_id,
                       reason=ReviewReason.MISSING_MANDATORY_INFO, severity=Severity.MEDIUM,
                       description=f"No complete quote available; best known quote is missing "
                                   f"{comparable[0].breakdown.missing_components}")
        if comparable and comparable[0].price_is_stale:
            reasons.append(ReviewReason.STALE_PRICE)
            ctx.review(entity_type="quotation", entity_id=comparable[0].quotation_id, reason=ReviewReason.STALE_PRICE,
                       severity=Severity.MEDIUM, description="the best-ranked price is stale; request a fresh quote")
        if not comparable:
            ctx.partial = True
            ctx.warn("no quotes could be compared (currency mismatch)")

        confidence = sum(_row_confidence(r) for r in rows) / len(rows)
        ctx.confidence = confidence
        return ComparisonResult(
            request_id=req.id, currency=req.currency, quantity=req.quantity, rows=rows, ranking=ranking,
            best_quote_per_product=best, superseded_quotation_ids=superseded, notes=notes,
            confidence=round(confidence, 3), review_reasons=reasons,
        )
