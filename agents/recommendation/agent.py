"""Product Recommendation Agent.

Input : RecommendationInput (request + products + compliance + comparison [+ verification,
        vendor and delivery assessments])
Output: RecommendationResult: the recommended option, alternatives, rejected options
        with reasons, the score breakdown, and an evidence-based explanation.

1. HARD FILTERS (never traded off against price):
   mandatory requirement failed | no comparable price | over budget (when the budget is a hard limit)
2. SCORE the remaining options (agents/recommendation/scoring.py) with priority-based weights.
3. STATUS: recommended -> provisional (anything about the winner unconfirmed) -> no_eligible_product.
Deterministic. The explanation is generated from the numbers, not written by an LLM.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from agents.shared.base_agent import BaseAgent, RunContext
from agents.shared.schemas import (
    ComplianceStatus,
    CostComparisonRow,
    ProductRecord,
    RankedProduct,
    RecommendationInput,
    RecommendationResult,
    RejectedProduct,
    ReviewReason,
    Severity,
    SourceEvidence,
)

from .scoring import (
    combine_weights,
    conservative_value,
    delivery_score,
    performance_score,
    price_score,
    warranty_score,
    weighted_total,
)

CLOSE_CALL_POINTS = 3.0


def money(amount: float | None, currency: str) -> str:
    if amount is None:
        return "unknown"
    return f"₹{amount:,.2f}" if currency == "INR" else f"{amount:,.2f} {currency}"


def label(p: ProductRecord) -> str:
    return f"{p.manufacturer_name} {p.model_number}"


@dataclass
class Option:
    product: ProductRecord
    row: CostComparisonRow
    compliance_passed: bool | None
    compliance_confidence: float
    supplier_name: str | None
    warranty: int | None = None
    provisional: list[str] = field(default_factory=list)
    disadvantages: list[str] = field(default_factory=list)
    reliability_parts: list[float] = field(default_factory=list)
    scores: dict[str, float] = field(default_factory=dict)
    total: float = 0.0
    delivery_risk: str | None = None
    evidence: list[SourceEvidence] = field(default_factory=list)


class RecommendationAgent(BaseAgent[RecommendationInput, RecommendationResult]):
    name = "product_recommendation"
    input_model = RecommendationInput

    def execute(self, data: RecommendationInput, ctx: RunContext) -> RecommendationResult:
        req = data.request
        cur = req.currency
        weights = combine_weights(req.priorities)
        compliance = {r.product_id: r for r in data.compliance.results}
        rows = {r.quotation_id: r for r in data.comparison.rows}
        verification = {r.product_id: r for r in (data.verification.results if data.verification else [])}
        suppliers = {s.id: s.name for s in data.suppliers}
        vendor = {v.supplier_id: v for v in data.vendor_assessments}
        delivery = {(d.product_id, d.supplier_id): d for d in data.delivery_risks}
        unit_budget = req.effective_unit_budget
        notes: list[str] = []

        # ---------------------------------------------------------- 1. hard filters
        options: list[Option] = []
        rejected: list[RejectedProduct] = []
        for p in data.products:
            c = compliance.get(p.id)
            qid = data.comparison.best_quote_per_product.get(p.id)
            row = rows.get(qid) if qid else None
            unit_cost = row.breakdown.unit_cost if row and row.breakdown else None
            reasons: list[str] = []
            if c is None:
                reasons.append("not checked for compliance")
            elif c.mandatory_passed is False:
                for f in c.findings:
                    if f.mandatory and f.status == ComplianceStatus.NON_COMPLIANT:
                        reasons.append(f"fails {f.requirement}: has {f.actual_value}")
            if row is None or row.breakdown is None:
                reasons.append("no comparable price")
            elif row.within_budget is False:
                over = f"over budget: {money(unit_cost, cur)}/unit vs {money(unit_budget, cur)}/unit"
                if data.budget_is_hard_limit:
                    reasons.append(over)
            if reasons:
                rejected.append(RejectedProduct(product_id=p.id, label=label(p), reasons=reasons, unit_cost=unit_cost))
                continue
            options.append(Option(product=p, row=row, compliance_passed=c.mandatory_passed,
                                  compliance_confidence=c.confidence, supplier_name=suppliers.get(row.supplier_id)))

        # ---------------------------------------------------------- 2. score
        if options:
            self._score(options, data, weights, verification, vendor, delivery, unit_budget)
            options.sort(key=lambda o: (-o.total, o.row.breakdown.unit_cost))

        ranked = [self._ranked(i + 1, o, cur) for i, o in enumerate(options)]
        synthetic = any(p.is_synthetic for p in data.products)
        if synthetic:
            notes.append("based on SYNTHETIC sample data: not for real purchasing")

        # ---------------------------------------------------------- 3. status, confidence, explanation
        if not options:
            status, top = "no_eligible_product", None
            mean_c = sum(r.confidence for r in data.compliance.results) / max(len(data.compliance.results), 1)
            ctx.confidence = 0.8 * mean_c
            ctx.review(entity_type="recommendation", entity_id=req.id, reason=ReviewReason.UNCERTAIN_RECOMMENDATION,
                       severity=Severity.HIGH,
                       description="No option meets every hard requirement; relax a requirement, raise the budget, or source more quotes.")
        else:
            top = options[0]
            status = "provisional" if top.provisional else "recommended"
            row_conf = (1.0 if top.row.breakdown.is_complete else 0.6) * (0.8 if top.row.price_is_stale else 1.0)
            parts = [top.compliance_confidence, row_conf]
            v = verification.get(top.product.id)
            if v:
                parts.append(v.confidence)
            conf = sum(parts) / len(parts)
            if len(options) > 1 and options[0].total - options[1].total < CLOSE_CALL_POINTS:
                conf *= 0.85
                notes.append(f"close call: {label(options[1].product)} scores within {CLOSE_CALL_POINTS:g} points")
                ctx.review(entity_type="recommendation", entity_id=req.id, reason=ReviewReason.UNCERTAIN_RECOMMENDATION,
                           severity=Severity.LOW, description=f"Top two options are within {CLOSE_CALL_POINTS:g} points; "
                           "a human should confirm the trade-off.")
            if top.provisional:
                conf *= 0.7
                ctx.review(entity_type="recommendation", entity_id=req.id, reason=ReviewReason.UNCERTAIN_RECOMMENDATION,
                           severity=Severity.MEDIUM,
                           description=f"Provisional recommendation of {label(top.product)}: " + "; ".join(top.provisional))
            ctx.confidence = conf

        reasons = [ReviewReason.UNCERTAIN_RECOMMENDATION] if (status != "recommended" or any("close call" in n for n in notes)) else []
        explanation = self._explain(data, options, rejected, weights, status, cur)
        evidence: list[SourceEvidence] = []
        if options:
            seen = set()
            for e in options[0].evidence:
                if e.id not in seen:
                    seen.add(e.id)
                    evidence.append(e)
        return RecommendationResult(
            request_id=req.id, status=status, priorities=req.priorities,
            recommended=ranked[0] if ranked else None, alternatives=ranked[1:1 + data.max_alternatives],
            rejected=rejected, explanation=explanation, evidence=evidence[:25], weights=weights, notes=notes,
            contains_synthetic_data=synthetic, confidence=round(ctx.confidence, 3), review_reasons=reasons,
        )

    # ------------------------------------------------------------------ helpers

    def _score(self, options, data, weights, verification, vendor, delivery, unit_budget) -> None:
        req, cur = data.request, data.request.currency
        reqs = list(req.requirements)
        compliance = {r.product_id: r for r in data.compliance.results}
        for o in options:
            b = o.row.breakdown
            spec_w = conservative_value(o.product, "warranty_months", larger_is_better=True)
            candidates = [w for w in (o.row.warranty_months, int(spec_w) if spec_w is not None else None) if w is not None]
            o.warranty = min(candidates) if candidates else None

            c = compliance[o.product.id]
            o.evidence += [e for f in c.findings if f.status != ComplianceStatus.UNKNOWN for e in f.evidence]
            o.evidence += o.row.evidence
            if o.compliance_passed is None:
                unknown = [f.requirement for f in c.findings if f.mandatory and f.status == ComplianceStatus.UNKNOWN]
                o.provisional.append(f"compliance unconfirmed for {unknown}")
            if not b.is_complete:
                o.provisional.append(f"total cost incomplete: {b.missing_components} unknown")
            if o.row.price_is_stale:
                o.provisional.append("price is stale; get a fresh quote")
            if o.row.within_budget is None and unit_budget is not None:
                o.provisional.append("budget fit can't be confirmed until all charges are known")
            if o.row.within_budget is False:  # only reachable when budget is a soft limit
                o.disadvantages.append(f"over budget ({money(b.unit_cost, cur)}/unit vs {money(unit_budget, cur)})")

            v = verification.get(o.product.id)
            if v:
                o.reliability_parts.append(v.confidence)
                serious = [x for x in v.conflicts if x.severity.value in ("critical", "high")]
                if serious:
                    o.provisional.append(f"unresolved source conflicts on {[x.attribute for x in serious]}")
                if not v.identity_verified:
                    o.provisional.append("exact model/manufacturer not confirmed by an official source")
            else:
                o.reliability_parts.append(c.confidence)
            va = vendor.get(o.row.supplier_id)
            if va is not None:
                if va.reliability_score is not None:
                    o.reliability_parts.append(va.reliability_score)
                if va.needs_human_review:
                    o.provisional.append(f"supplier not verified ({va.summary or 'identity unchecked'})")
                elif va.summary:
                    o.disadvantages.append(f"supplier checks: {va.summary}; financial/legal records not checked")
            dr = delivery.get((o.product.id, o.row.supplier_id))
            o.delivery_risk = dr.risk_level if dr is not None else None
            if dr is not None and dr.risk_level in ("high", "unknown") and req.delivery_deadline:
                o.provisional.append(f"delivery risk {dr.risk_level}: {dr.reasons[-1]}")
            elif dr is not None and dr.risk_level == "medium":
                o.disadvantages.append(f"tight delivery: {dr.reasons[-1]}")
            if o.product.is_synthetic:
                o.disadvantages.append("synthetic sample data")

        cheapest = min(o.row.breakdown.unit_cost for o in options)
        best_w = max((o.warranty for o in options if o.warranty), default=None)
        fastest = min((o.row.delivery_days for o in options if o.row.delivery_days is not None), default=None)
        perf = {o.product.id: performance_score(o.product, reqs) for o in options}
        all_perf_unknown = all(v is None for v in perf.values())
        for o in options:
            b = o.row.breakdown
            o.scores = {
                "price": round(price_score(b.unit_cost, cheapest), 4),
                "performance": 0.5 if all_perf_unknown else round(perf[o.product.id] or 0.0, 4),
                "warranty": round(warranty_score(o.warranty, best_w), 4),
                # a supplier that will miss the deadline gets half credit for speed
                "delivery": round(delivery_score(o.row.delivery_days, fastest) * (0.5 if o.delivery_risk == "high" else 1.0), 4),
                "reliability": round(sum(o.reliability_parts) / len(o.reliability_parts), 4) if o.reliability_parts else 0.0,
            }
            o.total = weighted_total(o.scores, weights)
            if o.row.within_budget is False:
                o.total = round(o.total * 0.8, 2)  # soft-budget penalty
            if b.unit_cost > cheapest:
                o.disadvantages.append(f"costs {100 * (b.unit_cost / cheapest - 1):.1f}% more per unit than the cheapest eligible option")
            if o.warranty is None:
                o.disadvantages.append("warranty not stated")
            elif best_w and o.warranty < best_w:
                o.disadvantages.append(f"shorter warranty ({o.warranty} vs {best_w} months)")
            if o.row.delivery_days is None:
                o.disadvantages.append("delivery time not stated")
            elif fastest is not None and o.row.delivery_days > fastest:
                o.disadvantages.append(f"slower delivery ({o.row.delivery_days} vs {fastest} days)")
            if not all_perf_unknown and perf[o.product.id] is None:
                o.disadvantages.append("performance against requirements can't be measured")

    @staticmethod
    def _ranked(rank: int, o: Option, cur: str) -> RankedProduct:
        b = o.row.breakdown
        adv = []
        if o.scores.get("price") == 1:
            adv.append(f"lowest total cost among eligible options ({money(b.unit_cost, cur)}/unit incl. known charges)")
        if o.scores.get("warranty") == 1 and o.warranty:
            adv.append(f"longest warranty ({o.warranty} months)")
        if o.scores.get("delivery") == 1 and o.row.delivery_days is not None:
            adv.append(f"fastest delivery ({o.row.delivery_days} days)")
        if o.scores.get("performance", 0) >= 0.99 and o.scores.get("performance") != 0.5:
            adv.append("most headroom above the technical requirements")
        if o.compliance_passed is True:
            adv.append("meets every mandatory requirement, with evidence")
        return RankedProduct(
            rank=rank, product_id=o.product.id, supplier_id=o.row.supplier_id, quotation_id=o.row.quotation_id,
            total_score=o.total, score_breakdown=o.scores, total_cost=b.total_known_cost, unit_cost=b.unit_cost,
            cost_is_complete=b.is_complete, advantages=adv, disadvantages=o.disadvantages + o.provisional,
            manufacturer=o.product.manufacturer_name, model_number=o.product.model_number,
            product_name=o.product.product_name, supplier_name=o.supplier_name,
            compliance="eligible" if o.compliance_passed else "needs_review",
            warranty_months=o.warranty, delivery_days=o.row.delivery_days, provisional_reasons=o.provisional,
        )

    @staticmethod
    def _explain(data, options, rejected, weights, status, cur) -> str:
        req = data.request
        prio = ", ".join(p.value for p in req.priorities)
        lines = []
        if not options:
            lines.append(f"No product can be recommended for '{req.product_name}' (x{req.quantity}): "
                         "every candidate fails at least one hard requirement.")
            # Helpful next step: options blocked ONLY by the budget.
            verdict = {r.product_id: r.mandatory_passed for r in data.compliance.results}
            budget_only = sorted((r for r in rejected if r.unit_cost is not None
                                  and all(x.startswith("over budget") for x in r.reasons)), key=lambda r: r.unit_cost)
            for r in budget_only[:2]:
                state = "meets every mandatory requirement" if verdict.get(r.product_id) is True else \
                    "has unconfirmed requirements (needs review)"
                lines.append(f"If the budget can be raised: {r.label} {state} at {money(r.unit_cost, cur)}/unit.")
        else:
            top = options[0]
            b = top.row.breakdown
            head = "Recommended" if status == "recommended" else "PROVISIONALLY recommended (needs human review)"
            lines.append(
                f"{head}: {label(top.product)} from {top.supplier_name or top.row.supplier_id} at "
                f"{money(b.unit_cost, cur)}/unit, {money(b.total_known_cost, cur)} for {req.quantity} units "
                f"({'all charges known' if b.is_complete else 'known charges only'}).")
            lines.append(
                f"It ranked #1 of {len(options)} eligible option(s) for priority '{prio}' with score {top.total:g}/100 "
                f"(" + ", ".join(f"{c} {top.scores[c]:.2f}×{weights[c]:.2f}" for c in weights) + ").")
            met = [f for f in data.compliance.results if f.product_id == top.product.id][0].findings
            ok = [f"{f.requirement} ✓ ({f.actual_value})" for f in met if f.mandatory and f.status == ComplianceStatus.COMPLIANT]
            if ok:
                lines.append("Requirements met: " + "; ".join(ok) + ".")
            if top.provisional:
                lines.append("Why provisional: " + "; ".join(top.provisional) + ".")
            for alt in options[1:1 + data.max_alternatives]:
                lines.append(f"Alternative: {label(alt.product)} ({alt.supplier_name or alt.row.supplier_id}), "
                             f"score {alt.total:g}, {money(alt.row.breakdown.unit_cost, cur)}/unit.")
            cheaper = [r for r in rejected if r.unit_cost is not None and r.unit_cost < b.unit_cost]
            for r in cheaper:
                lines.append(f"{r.label} is cheaper ({money(r.unit_cost, cur)}/unit) but was rejected: {'; '.join(r.reasons)}.")
        for r in rejected:
            if not options or r.unit_cost is None or r.unit_cost >= options[0].row.breakdown.unit_cost:
                lines.append(f"Rejected {r.label}: {'; '.join(r.reasons)}.")
        lines.append("Prices are totals including GST and stated delivery charges, computed by the comparison agent. "
                     "No purchase has been made.")
        return "\n".join(lines)  # one statement per line: readable in the UI and in MCP output
