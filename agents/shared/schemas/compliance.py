"""Input/output of the Specification Compliance Agent (also used by the MCP `check_compliance` tool)."""
from __future__ import annotations

from pydantic import Field

from .common import StrictModel
from .procurement import ProcurementRequest
from .product import ProductRecord, SupplierQuotation
from .results import ComplianceResult


class ComplianceInput(StrictModel):
    request: ProcurementRequest
    products: list[ProductRecord] = Field(min_length=1, max_length=200)
    # Supplier quotations may state a warranty; that counts as evidence for warranty requirements.
    quotations: list[SupplierQuotation] = Field(default_factory=list)


class ComplianceReport(StrictModel):
    request_id: str
    results: list[ComplianceResult]
    eligible_product_ids: list[str]  # every mandatory requirement met
    needs_review_product_ids: list[str]  # no mandatory failure, but some mandatory unknown
    rejected_product_ids: list[str]  # at least one mandatory requirement failed
