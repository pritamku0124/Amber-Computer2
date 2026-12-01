"""Specification Compliance Agent.

Input : ComplianceInput (request + products [+ quotations for supplier-stated warranties])
Output: ComplianceReport: one ComplianceResult per product, one finding per requirement.

Decision rule per requirement (deterministic, conservative):
  * every credible value passes              -> COMPLIANT      (cites all agreeing sources)
  * every credible value fails               -> NON_COMPLIANT  (cites all failing sources)
  * values disagree (some pass, some fail)   -> UNKNOWN + conflict review (never pick a side)
  * no source states the attribute           -> UNKNOWN + missing-info review
  * a value can't be evaluated (wrong unit, text for a number) -> ignored, noted
Product verdict (`mandatory_passed`):
  False if any MANDATORY requirement is non-compliant; None if any mandatory is unknown;
  True only when every mandatory requirement is compliant.
"""
from __future__ import annotations

from agents.shared.base_agent import BaseAgent, RunContext
from agents.shared.schemas import (
    ComplianceInput,
    ComplianceReport,
    ComplianceResult,
    ComplianceStatus,
    ProductRecord,
    ProductSpecification,
    Requirement,
    RequirementFinding,
    ReviewReason,
    Severity,
    SupplierQuotation,
)
from verification.source_validation.reliability import reliability
from verification.specification_validation.requirements import describe_requirement, evaluate

UNKNOWN_WEIGHT = 0.3  # an unknown mandatory requirement contributes little confidence
WEAK_SOURCE = 0.7  # decisions resting only on sources below this get a low-confidence review


def effective_requirements(request) -> list[Requirement]:
    """Request requirements + the warranty minimum, without duplicates."""
    reqs = list(request.requirements)
    if request.min_warranty_months is not None and not any(
        r.attribute == "warranty_months" and r.operator == ">=" for r in reqs
    ):
        reqs.append(Requirement(attribute="warranty_months", operator=">=", value=float(request.min_warranty_months),
                                unit="months", description="minimum warranty"))
    return reqs


def warranty_specs_from_quotes(product: ProductRecord, quotes: list[SupplierQuotation]) -> list[ProductSpecification]:
    """A supplier's written warranty commitment is evidence too."""
    return [
        ProductSpecification(product_id=product.id, name="warranty_months", value_raw=f"{q.warranty_months} months",
                             value_numeric=float(q.warranty_months), unit="months", evidence=q.evidence)
        for q in quotes if q.product_id == product.id and q.warranty_months is not None
    ]


def _where(s: ProductSpecification) -> str:
    e = s.evidence
    loc = e.source_type.value + (f" p.{e.page}" if e.page else "") + (f" row {e.row}" if e.row else "")
    return f"{s.value_raw} ({loc})"


def assess(req: Requirement, specs: list[ProductSpecification]) -> tuple[RequirementFinding, ReviewReason | None, float]:
    """Returns (finding, review reason or None, confidence contribution)."""
    text = describe_requirement(req)
    if not specs:
        finding = RequirementFinding(attribute=req.attribute, requirement=text, mandatory=req.mandatory,
                                     status=ComplianceStatus.UNKNOWN, note=f"no source states {req.attribute}")
        return finding, ReviewReason.MISSING_MANDATORY_INFO if req.mandatory else None, UNKNOWN_WEIGHT

    outcomes = [(s, evaluate(req, s)) for s in specs]
    passing = [s for s, ok in outcomes if ok is True]
    failing = [s for s, ok in outcomes if ok is False]
    unusable = [s for s, ok in outcomes if ok is None]
    actual = "; ".join(_where(s) for s in specs)[:500]
    extra = f" ({len(unusable)} value(s) could not be evaluated: unit/format)" if unusable else ""

    if passing and failing:
        finding = RequirementFinding(
            attribute=req.attribute, requirement=text, mandatory=req.mandatory, status=ComplianceStatus.UNKNOWN,
            actual_value=actual, evidence=[s.evidence for s in passing + failing],
            note=f"sources disagree: passes per {[s.evidence.source_type.value for s in passing]}, "
                 f"fails per {[s.evidence.source_type.value for s in failing]}; resolve before deciding" + extra)
        return finding, ReviewReason.CONFLICTING_SPECIFICATIONS if req.mandatory else None, UNKNOWN_WEIGHT
    if not passing and not failing:
        finding = RequirementFinding(attribute=req.attribute, requirement=text, mandatory=req.mandatory,
                                     status=ComplianceStatus.UNKNOWN, actual_value=actual,
                                     note="values present but not comparable with the requirement" + extra)
        return finding, ReviewReason.MISSING_MANDATORY_INFO if req.mandatory else None, UNKNOWN_WEIGHT

    decided = passing or failing
    status = ComplianceStatus.COMPLIANT if passing else ComplianceStatus.NON_COMPLIANT
    best = max(reliability(s.evidence) for s in decided)
    note = f"{len(decided)} source(s) agree" + extra
    reason = None
    if best < WEAK_SOURCE and req.mandatory:
        note += f"; only weak sources (best reliability {best:.2f})"
        reason = ReviewReason.LOW_CONFIDENCE
    finding = RequirementFinding(attribute=req.attribute, requirement=text, mandatory=req.mandatory, status=status,
                                 actual_value=actual, evidence=[s.evidence for s in decided], note=note)
    return finding, reason, best


class ComplianceAgent(BaseAgent[ComplianceInput, ComplianceReport]):
    name = "specification_compliance"
    input_model = ComplianceInput

    def execute(self, data: ComplianceInput, ctx: RunContext) -> ComplianceReport:
        requirements = effective_requirements(data.request)
        if not requirements:
            ctx.warn("request has no technical requirements; every product is trivially compliant")

        results: list[ComplianceResult] = []
        for product in data.products:
            quote_warranties = warranty_specs_from_quotes(product, data.quotations)
            findings, reasons, weights = [], [], []
            for req in requirements:
                specs = [s for s in product.specifications if s.name == req.attribute]
                if req.attribute == "warranty_months":
                    specs += quote_warranties
                finding, reason, weight = assess(req, specs)
                findings.append(finding)
                if reason:
                    reasons.append(reason)
                if req.mandatory:
                    weights.append(weight)

            mandatory = [f for f in findings if f.mandatory]
            if any(f.status == ComplianceStatus.NON_COMPLIANT for f in mandatory):
                passed = False
            elif any(f.status == ComplianceStatus.UNKNOWN for f in mandatory):
                passed = None
            else:
                passed = True
            confidence = round(sum(weights) / len(weights), 3) if weights else 1.0
            if passed is False:
                # A clear, evidenced failure: the remaining unknowns no longer change the outcome.
                reasons = [r for r in reasons if r == ReviewReason.LOW_CONFIDENCE]
            result = ComplianceResult(request_id=data.request.id, product_id=product.id, findings=findings,
                                      mandatory_passed=passed, confidence=confidence,
                                      review_reasons=list(dict.fromkeys(reasons)))
            results.append(result)
            self._reviews(ctx, product, result)

        ctx.confidence = sum(r.confidence for r in results) / len(results)
        return ComplianceReport(
            request_id=data.request.id, results=results,
            eligible_product_ids=[r.product_id for r in results if r.mandatory_passed is True],
            needs_review_product_ids=[r.product_id for r in results if r.mandatory_passed is None],
            rejected_product_ids=[r.product_id for r in results if r.mandatory_passed is False],
        )

    @staticmethod
    def _reviews(ctx: RunContext, product: ProductRecord, result: ComplianceResult) -> None:
        label = f"{product.manufacturer_name} {product.model_number}"
        for reason in result.review_reasons:
            open_findings = [f for f in result.findings if f.mandatory and (
                f.status == ComplianceStatus.UNKNOWN or (reason == ReviewReason.LOW_CONFIDENCE and "weak" in (f.note or "")))]
            ctx.review(
                entity_type="compliance", entity_id=result.id, reason=reason,
                severity=Severity.HIGH if reason == ReviewReason.CONFLICTING_SPECIFICATIONS else Severity.MEDIUM,
                description=f"{label}: cannot confirm {[f.requirement for f in open_findings]}",
                details={"product_id": product.id, "findings": [f.model_dump(mode="json", exclude={"evidence"}) for f in open_findings]},
            )
