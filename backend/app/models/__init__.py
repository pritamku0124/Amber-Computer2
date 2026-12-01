"""All ORM tables. Importing this package registers every table on Base.metadata
(Alembic and `create_all` rely on that)."""
from backend.app.database.base import Base

from .catalog import (
    Manufacturer,
    PriceHistoryError,
    Product,
    ProductSource,
    ProductSpecificationRow,
    SourceEvidenceRow,
    Supplier,
    SupplierQuotationRow,
)
from .core import ProcurementRequestRow, UploadedDocument, User
from .results import (
    AgentRun,
    ComparisonRow,
    ComplianceResultRow,
    DeliveryRiskAssessmentRow,
    HumanReview,
    McpToolLog,
    ProductVerificationRow,
    RecommendationRow,
    VendorAssessmentRow,
)

__all__ = [name for name in dir() if not name.startswith("_")]
