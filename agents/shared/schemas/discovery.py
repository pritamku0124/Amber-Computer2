"""Output of the Product Discovery Agent (also returned by the MCP `search_products` tool)."""
from __future__ import annotations

from pydantic import Field

from .common import Confidence, SourceEvidence, SourceType, StrictModel
from .procurement import ProcurementRequest
from .product import ProductRecord, SupplierQuotation, SupplierRecord


class DiscoveryInput(StrictModel):
    request: ProcurementRequest
    manufacturer_urls: list[str] = Field(default_factory=list, max_length=20)
    supplier_urls: list[str] = Field(default_factory=list, max_length=20)
    sources: list[str] | None = None  # restrict to these adapter names
    max_results: int = Field(default=20, ge=1, le=100)


class DiscoveredProduct(StrictModel):
    product: ProductRecord
    identity_confidence: Confidence  # how sure we are this exact manufacturer+model exists
    source_types: list[SourceType]
    has_official_source: bool  # manufacturer website / datasheet / certification
    quotation_ids: list[str] = Field(default_factory=list)
    lowest_unit_price: float | None = None
    merged_from: int = 1  # how many source records were merged into this product


class SourceRunSummary(StrictModel):
    adapter: str
    products: int
    quotations: int
    leads: int
    warnings: list[str] = Field(default_factory=list)
    error_codes: list[str] = Field(default_factory=list)
    duration_ms: int | None = None


class SearchLead(StrictModel):
    url: str
    title: str | None = None
    snippet: str | None = None
    evidence: SourceEvidence


class DiscoveryResult(StrictModel):
    request_id: str
    products: list[DiscoveredProduct]
    suppliers: list[SupplierRecord]
    quotations: list[SupplierQuotation]
    leads: list[SearchLead] = Field(default_factory=list)  # web-search URLs worth fetching next
    sources: list[SourceRunSummary]
    contains_synthetic_data: bool
