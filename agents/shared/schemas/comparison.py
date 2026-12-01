"""Input of the Price & Bid Comparison Agent (also used by the MCP `compare_products` tool)."""
from __future__ import annotations

from datetime import datetime

from pydantic import Field

from .common import StrictModel
from .procurement import ProcurementRequest
from .product import SupplierQuotation


class BidComparisonInput(StrictModel):
    request: ProcurementRequest  # quantity, currency and budget come from here
    quotations: list[SupplierQuotation] = Field(min_length=1, max_length=1000)
    product_ids: list[str] | None = None  # restrict to these (e.g. compliance-eligible products)
    as_of: datetime | None = None
    stale_after_days: int | None = Field(default=None, ge=1, le=3650)
