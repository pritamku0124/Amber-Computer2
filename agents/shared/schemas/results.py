"""What the specialist agents produce. Every result carries evidence + confidence
and says whether a human needs to look at it."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from .common import (
    ComplianceStatus,
    Confidence,
    Priority,
    ReviewReason,
    Severity,
    SourceEvidence,
    StrictModel,
    new_id,
    utcnow,
)
from .product import ProductSpecification


class ReviewableResult(StrictModel):
    """Shared fields for every agent result."""

    confidence: Confidence
    needs_human_review: bool = False
    review_reasons: list[ReviewReason] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utcnow)

    @model_validator(mode="after")
    def _reasons_imply_review(self):
        # Can't have reasons for review but claim no review is needed.
        if self.review_reasons:
            self.needs_human_review = True
        return self


# ---------------------------------------------------------------- verification


class SpecConflict(StrictModel):
    """Two or more sources disagree on one attribute. Each value keeps its evidence."""

    attribute: str
    values: list[ProductSpecification] = Field(min_length=2)
    severity: Severity = Severity.MEDIUM
    note: str | None = None


class VerificationResult(ReviewableResult):
    id: str = Field(default_factory=lambda: new_id("ver"))
    product_id: str
    model_match: Literal["exact", "variant", "mismatch", "unknown"]
    manufacturer_verified: bool | None = None  # None = could not check
    identity_verified: bool
    conflicts: list[SpecConflict] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    stale_quotation_ids: list[str] = Field(default_factory=list)
    duplicate_of: str | None = None
    evidence: list[SourceEvidence] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- compliance


class RequirementFinding(StrictModel):
    attribute: str
    requirement: str  # human-readable, e.g. ">= 5 stars"
    mandatory: bool
    status: ComplianceStatus
    actual_value: str | None = None
    evidence: list[SourceEvidence] = Field(default_factory=list)
    note: str | None = None

    @model_validator(mode="after")
    def _known_status_needs_evidence(self):
        if self.status != ComplianceStatus.UNKNOWN and not self.evidence:
            raise ValueError("a compliant/non-compliant finding must cite evidence")
        return self


class ComplianceResult(ReviewableResult):
    id: str = Field(default_factory=lambda: new_id("cmpl"))
    request_id: str
    product_id: str
    findings: list[RequirementFinding]
    # True = all mandatory pass; False = at least one fails; None = some unknown, none failed
    mandatory_passed: bool | None


# ---------------------------------------------------------------- cost comparison


class CostBreakdown(StrictModel):
    """All amounts for the WHOLE order in `currency`. Missing parts are listed, not zeroed."""

    quantity: int = Field(gt=0)
    currency: str = "INR"
    base_price: float = Field(ge=0)  # pre-tax goods value (unit price x quantity, tax removed if included)
    discount: float | None = Field(default=None, ge=0)
    tax: float | None = Field(default=None, ge=0)
    delivery_charge: float | None = Field(default=None, ge=0)
    other_charges: float | None = Field(default=None, ge=0)
    total_known_cost: float = Field(ge=0)  # sum of the parts we actually know
    unit_cost: float = Field(ge=0)
    missing_components: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)  # every assumption is written down
    is_complete: bool = False  # always recomputed: True when nothing is missing

    @model_validator(mode="after")
    def _completeness(self):
        self.is_complete = not self.missing_components
        return self


class CostComparisonRow(StrictModel):
    product_id: str
    supplier_id: str
    quotation_id: str
    unit_price: float
    breakdown: CostBreakdown | None = None  # None when the quote can't be compared (e.g. other currency)
    comparable: bool = True
    rank: int | None = None  # 1 = best on price among comparable quotes
    within_budget: bool | None = None  # None if budget unknown or the total is incomplete-but-under
    price_is_stale: bool = False
    delivery_days: int | None = None
    warranty_months: int | None = None
    notes: list[str] = Field(default_factory=list)
    evidence: list[SourceEvidence] = Field(default_factory=list)


class ComparisonResult(ReviewableResult):
    id: str = Field(default_factory=lambda: new_id("cmp"))
    request_id: str
    currency: str = "INR"
    quantity: int = Field(default=1, gt=0)
    rows: list[CostComparisonRow]
    ranking: list[str] = Field(default_factory=list)  # quotation ids, best first
    best_quote_per_product: dict[str, str] = Field(default_factory=dict)  # product_id -> quotation_id
    superseded_quotation_ids: list[str] = Field(default_factory=list)  # older observations, kept as history
    notes: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- vendor & delivery


class VendorCheck(StrictModel):
    check: Literal[
        "registration", "gst", "licensing", "financial", "safety", "experience", "legal_records"
    ]
    # verified = confirmed by evidence; partial = consistent but not confirmed (e.g. GSTIN well-formed,
    # registration status not checked); failed = evidence of a problem; unavailable = no data to check
    status: Literal["verified", "partial", "failed", "unavailable"]
    evidence: list[SourceEvidence] = Field(default_factory=list)
    note: str | None = None

    @model_validator(mode="after")
    def _verified_needs_evidence(self):
        if self.status == "verified" and not self.evidence:
            raise ValueError("a 'verified' vendor check must cite evidence")
        return self


class VendorAssessment(ReviewableResult):
    id: str = Field(default_factory=lambda: new_id("vend"))
    supplier_id: str
    supplier_name: str | None = None
    checks: list[VendorCheck]
    reliability_score: Confidence | None = None  # None if too little information
    summary: str = ""


class DeliveryRiskAssessment(ReviewableResult):
    id: str = Field(default_factory=lambda: new_id("dlv"))
    request_id: str
    product_id: str
    supplier_id: str
    quotation_id: str | None = None
    promised_delivery_days: int | None = None
    required_by: date | None = None
    expected_delivery_date: date | None = None
    slack_days: int | None = None  # positive = arrives early
    risk_level: Literal["low", "medium", "high", "unknown"]
    reasons: list[str] = Field(default_factory=list)
    evidence: list[SourceEvidence] = Field(default_factory=list)


# ---------------------------------------------------------------- recommendation


class RankedProduct(StrictModel):
    rank: int = Field(ge=1)
    product_id: str
    supplier_id: str | None = None
    quotation_id: str | None = None
    total_score: float = Field(ge=0, le=100)
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    total_cost: float | None = None
    unit_cost: float | None = None
    cost_is_complete: bool | None = None
    advantages: list[str] = Field(default_factory=list)
    disadvantages: list[str] = Field(default_factory=list)
    # Display fields so Amber / the UI need no extra lookups (brief, step 10)
    manufacturer: str | None = None
    model_number: str | None = None
    product_name: str | None = None
    supplier_name: str | None = None
    compliance: Literal["eligible", "needs_review"] | None = None
    warranty_months: int | None = None
    delivery_days: int | None = None
    provisional_reasons: list[str] = Field(default_factory=list)  # why this option isn't fully confirmed


class RejectedProduct(StrictModel):
    product_id: str
    label: str | None = None
    reasons: list[str] = Field(min_length=1)
    unit_cost: float | None = None  # shown so "cheaper but non-compliant" is visible


class RecommendationResult(ReviewableResult):
    id: str = Field(default_factory=lambda: new_id("rec"))
    request_id: str
    status: Literal["recommended", "provisional", "no_eligible_product"]
    priorities: list[Priority]
    recommended: RankedProduct | None = None
    alternatives: list[RankedProduct] = Field(default_factory=list)
    rejected: list[RejectedProduct] = Field(default_factory=list)
    explanation: str
    evidence: list[SourceEvidence] = Field(default_factory=list)
    weights: dict[str, float] = Field(default_factory=dict)  # criterion weights actually used
    notes: list[str] = Field(default_factory=list)
    contains_synthetic_data: bool = False

    @model_validator(mode="after")
    def _status_consistent(self):
        if self.status == "no_eligible_product" and self.recommended is not None:
            raise ValueError("no_eligible_product cannot have a recommended product")
        if self.status != "no_eligible_product" and self.recommended is None:
            raise ValueError(f"status '{self.status}' requires a recommended product")
        if self.status == "provisional":
            self.needs_human_review = True
        return self


# ---------------------------------------------------------------- human review


class HumanReviewRequest(StrictModel):
    id: str = Field(default_factory=lambda: new_id("rev"))
    request_id: str | None = None
    entity_type: Literal[
        "product", "supplier", "quotation", "verification", "compliance", "recommendation", "agent_run"
    ]
    entity_id: str
    reason: ReviewReason
    severity: Severity = Severity.MEDIUM
    description: str = Field(min_length=1, max_length=2000)
    details: dict[str, Any] = Field(default_factory=dict)
    status: Literal["open", "approved", "rejected", "resolved"] = "open"
    resolved_by: str | None = None
    resolution_note: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    resolved_at: datetime | None = None
