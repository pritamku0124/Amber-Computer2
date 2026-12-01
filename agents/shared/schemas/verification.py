"""Input/output of the Product Verification Agent (also used by the MCP `verify_product` tool)."""
from __future__ import annotations

from datetime import datetime

from pydantic import Field

from .common import StrictModel
from .procurement import ProcurementRequest
from .product import ProductRecord, SupplierQuotation
from .results import VerificationResult


class VerificationInput(StrictModel):
    products: list[ProductRecord] = Field(min_length=1, max_length=200)
    quotations: list[SupplierQuotation] = Field(default_factory=list)
    request: ProcurementRequest | None = None  # enables "missing mandatory info" checks
    as_of: datetime | None = None  # "now" for freshness checks (fixed in tests)
    stale_after_days: int | None = Field(default=None, ge=1, le=3650)


class VerificationReport(StrictModel):
    request_id: str | None
    as_of: datetime
    results: list[VerificationResult]
    verified_count: int
    needs_review_count: int
