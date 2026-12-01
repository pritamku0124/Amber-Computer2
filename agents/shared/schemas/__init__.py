"""Shared schemas: the common language every agent, the API and the MCP server speak.

Import from here:  `from agents.shared.schemas import ProcurementRequest, ProductRecord`
"""
from .common import (
    DEFAULT_RELIABILITY,
    ComplianceStatus,
    Confidence,
    Priority,
    ReviewReason,
    Severity,
    SourceEvidence,
    SourceType,
    new_id,
    normalize_model_number,
    normalize_name,
    utcnow,
)
from .comparison import BidComparisonInput
from .compliance import ComplianceInput, ComplianceReport
from .discovery import DiscoveredProduct, DiscoveryInput, DiscoveryResult, SearchLead, SourceRunSummary
from .execution import AgentError, AgentExecutionResult
from .verification import VerificationInput, VerificationReport
from .vendor_delivery import DeliveryInput, DeliveryReport, DeliveryUpdate, VendorInput, VendorReport
from .recommendation import AnalysisInput, AnalysisResult, RecommendationInput, StepSummary
from .procurement import ProcurementRequest, Requirement
from .product import (
    ManufacturerRecord,
    ProductRecord,
    ProductSpecification,
    SupplierQuotation,
    SupplierRecord,
)
from .results import (
    ComparisonResult,
    ComplianceResult,
    CostBreakdown,
    CostComparisonRow,
    DeliveryRiskAssessment,
    HumanReviewRequest,
    RankedProduct,
    RecommendationResult,
    RejectedProduct,
    RequirementFinding,
    SpecConflict,
    VendorAssessment,
    VendorCheck,
    VerificationResult,
)

__all__ = [name for name in dir() if not name.startswith("_")]
