"""Inputs/outputs for the Recommendation Agent and the Procurement Orchestrator."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Confidence, StrictModel
from .compliance import ComplianceReport
from .procurement import ProcurementRequest
from .product import ProductRecord, SupplierQuotation, SupplierRecord
from .results import (
    ComparisonResult,
    DeliveryRiskAssessment,
    HumanReviewRequest,
    RecommendationResult,
    VendorAssessment,
)
from .vendor_delivery import DeliveryReport, DeliveryUpdate, VendorReport
from .verification import VerificationReport


class RecommendationInput(StrictModel):
    request: ProcurementRequest  # its `priorities` set the weights
    products: list[ProductRecord] = Field(min_length=1)
    compliance: ComplianceReport
    comparison: ComparisonResult
    verification: VerificationReport | None = None
    suppliers: list[SupplierRecord] = Field(default_factory=list)  # for names in the output
    vendor_assessments: list[VendorAssessment] = Field(default_factory=list)  # Phase 10 plugs in here
    delivery_risks: list[DeliveryRiskAssessment] = Field(default_factory=list)  # Phase 10 plugs in here
    budget_is_hard_limit: bool = True  # over-budget options are rejected (False: only penalised)
    max_alternatives: int = Field(default=3, ge=0, le=10)


class AnalysisInput(StrictModel):
    """Everything the orchestrator needs to analyse already-found candidates."""

    request: ProcurementRequest
    products: list[ProductRecord] = Field(min_length=1)
    quotations: list[SupplierQuotation] = Field(default_factory=list)
    suppliers: list[SupplierRecord] = Field(default_factory=list)
    budget_is_hard_limit: bool = True
    delivery_updates: list[DeliveryUpdate] = Field(default_factory=list)


class StepSummary(StrictModel):
    agent: str
    run_id: str | None = None
    status: Literal["success", "partial", "failed", "skipped"]
    attempts: int = 1
    confidence: Confidence = 0.0
    duration_ms: int | None = None
    error_codes: list[str] = Field(default_factory=list)
    note: str | None = None


class AnalysisResult(StrictModel):
    """The final answer (brief, step 10) plus the trail of how it was produced."""

    request_id: str
    status: Literal["completed", "completed_with_review", "failed"]
    steps: list[StepSummary]
    verification: VerificationReport | None = None
    compliance: ComplianceReport | None = None
    comparison: ComparisonResult | None = None
    vendors: VendorReport | None = None
    delivery: DeliveryReport | None = None
    recommendation: RecommendationResult | None = None
    human_reviews: list[HumanReviewRequest] = Field(default_factory=list)
    run_ids: dict[str, str] = Field(default_factory=dict)  # agent name -> run id
