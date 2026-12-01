"""Delivery Risk & Lead Time Agent.

Input : DeliveryInput (request with deadline + quotations [+ order date, delivery updates])
Output: DeliveryReport: one DeliveryRiskAssessment per current quote (latest per supplier+product).

    expected delivery = order date + the SUPPLIER'S OWN stated lead time (calendar days)
    slack             = deadline - expected delivery

    risk = high     slack < 0 (misses the deadline), a delay reported, or can't supply the quantity
           medium   slack below max(3 days, 20% of the lead time), or the lead time comes from a stale quote
           low      comfortable slack, or no deadline to miss
           unknown  the supplier stated no lead time: we never invent one
A later delivery update (PO confirmation, dispatch, delay notice) overrides the quoted lead time.
"""
from __future__ import annotations

from datetime import timedelta

from agents.bid_comparison.agent import latest_per_pair
from agents.shared.base_agent import BaseAgent, RunContext
from agents.shared.schemas import (
    DeliveryInput,
    DeliveryReport,
    DeliveryRiskAssessment,
    ReviewReason,
    Severity,
    utcnow,
)
from backend.app.core.config import settings
from verification.source_validation.prices import stale_quotations

RANK = {"low": 0, "medium": 1, "high": 2}


def _worse(a: str, b: str) -> str:
    return a if RANK.get(a, -1) >= RANK.get(b, -1) else b


class DeliveryRiskAgent(BaseAgent[DeliveryInput, DeliveryReport]):
    name = "delivery_risk"
    input_model = DeliveryInput

    def execute(self, data: DeliveryInput, ctx: RunContext) -> DeliveryReport:
        req = data.request
        as_of = data.as_of or utcnow()
        order_date = data.order_date or as_of.date()
        deadline = req.delivery_deadline
        current, _ = latest_per_pair(data.quotations)
        stale = stale_quotations(current, as_of, data.stale_after_days or settings.price_stale_after_days)
        updates = {(u.product_id, u.supplier_id): u for u in data.updates}
        if deadline and deadline < order_date:
            ctx.warn(f"the deadline {deadline} is before the order date {order_date}")

        results: list[DeliveryRiskAssessment] = []
        for q in current:
            reasons: list[str] = []
            evidence = [q.evidence]
            update = updates.get((q.product_id, q.supplier_id))
            expected = None
            confidence = 0.3

            if update and update.expected_date:
                expected = update.expected_date
                evidence.append(update.evidence)
                reasons.append(f"supplier update ({update.status}): expected {expected.isoformat()}")
                confidence = 0.9
            elif q.delivery_days is not None:
                expected = order_date + timedelta(days=q.delivery_days)
                reasons.append(f"supplier states {q.delivery_days} days lead time; if ordered {order_date.isoformat()}, "
                               f"expected by {expected.isoformat()} (supplier's commitment, not a guarantee)")
                confidence = 0.85

            if expected is None:
                risk = "unknown"
                reasons.append("supplier did not state a delivery time; ask before ordering")
            elif deadline is None:
                risk = "low"
                reasons.append("no project deadline given, so no schedule conflict can be assessed")
            else:
                slack = (deadline - expected).days
                lead = (expected - order_date).days
                if slack < 0:
                    risk = "high"
                    reasons.append(f"misses the {deadline.isoformat()} deadline by {-slack} day(s)")
                elif slack < max(3, round(0.2 * lead)):
                    risk = "medium"
                    reasons.append(f"only {slack} day(s) of slack before the deadline")
                else:
                    risk = "low"
                    reasons.append(f"{slack} days of slack before the deadline")

            if update and update.status == "delayed":
                risk = _worse(risk, "high") if risk != "unknown" else "high"
                reasons.append("supplier reported a delay")
            if q.available_quantity is not None and q.available_quantity < req.quantity:
                risk = "high"
                reasons.append(f"supplier offered only {q.available_quantity} of {req.quantity} units")
            if q.id in stale and not update and risk in ("low", "medium"):
                risk = _worse(risk, "medium")
                confidence *= 0.8
                reasons.append(f"lead time comes from a stale quote ({stale[q.id]}); reconfirm")
            if q.valid_until and q.valid_until < order_date:
                reasons.append(f"quote expired on {q.valid_until.isoformat()}; terms may change")

            slack_days = (deadline - expected).days if (deadline and expected) else None
            review = []
            if risk == "high" and deadline:
                review = [ReviewReason.UNCERTAIN_RECOMMENDATION]
            elif risk == "unknown" and deadline:
                review = [ReviewReason.MISSING_MANDATORY_INFO]
            a = DeliveryRiskAssessment(
                request_id=req.id, product_id=q.product_id, supplier_id=q.supplier_id, quotation_id=q.id,
                promised_delivery_days=q.delivery_days, required_by=deadline, expected_delivery_date=expected,
                slack_days=slack_days, risk_level=risk, reasons=reasons, evidence=evidence,
                confidence=round(confidence, 3), review_reasons=review)
            results.append(a)
            if review:
                ctx.review(entity_type="quotation", entity_id=q.id, reason=review[0],
                           severity=Severity.HIGH if risk == "high" else Severity.MEDIUM,
                           description=f"delivery risk {risk}: {reasons[-1]}", details={"assessment_id": a.id})

        ctx.confidence = sum(r.confidence for r in results) / len(results)
        return DeliveryReport(request_id=req.id, order_date=order_date, required_by=deadline, results=results)
