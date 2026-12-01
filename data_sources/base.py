"""The contract every data source follows (the Adapter pattern).

Each adapter turns one kind of source into the SAME output type, `SourceResult`,
made of our shared schemas. The Discovery Agent can then query every source
the same way and doesn't need to know how any of them work.
"""
from __future__ import annotations

import time
from abc import ABC, abstractmethod

from pydantic import Field

from agents.shared.schemas import (
    AgentError,
    ProductRecord,
    SourceEvidence,
    SourceType,
    SupplierQuotation,
    SupplierRecord,
)
from agents.shared.schemas.common import StrictModel


class SourceQuery(StrictModel):
    text: str = Field(min_length=2, max_length=300)  # e.g. "industrial exhaust fan"
    category: str | None = None
    manufacturer: str | None = None
    model_number: str | None = None
    manufacturer_urls: list[str] = Field(default_factory=list, max_length=20)  # pages the USER supplied
    supplier_urls: list[str] = Field(default_factory=list, max_length=20)
    max_results: int = Field(default=20, ge=1, le=100)


class SourceLead(StrictModel):
    """A search hit worth fetching, not yet a verified product."""

    url: str
    title: str | None = None
    snippet: str | None = None
    evidence: SourceEvidence


class SourceResult(StrictModel):
    adapter: str
    products: list[ProductRecord] = Field(default_factory=list)
    suppliers: list[SupplierRecord] = Field(default_factory=list)
    quotations: list[SupplierQuotation] = Field(default_factory=list)
    leads: list[SourceLead] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[AgentError] = Field(default_factory=list)
    duration_ms: int | None = None

    def merge(self, other: "SourceResult") -> None:
        self.products += other.products
        self.suppliers += other.suppliers
        self.quotations += other.quotations
        self.leads += other.leads
        self.warnings += other.warnings
        self.errors += other.errors


class SourceAdapter(ABC):
    name: str
    source_type: SourceType

    def is_available(self) -> bool:
        """False when the adapter can't run (e.g. missing API key)."""
        return True

    @abstractmethod
    def _search(self, query: SourceQuery) -> SourceResult: ...

    def search(self, query: SourceQuery) -> SourceResult:
        """Public entry point: times the call and never lets an exception escape."""
        start = time.perf_counter()
        try:
            result = self._search(query)
        except Exception as exc:  # one broken source must not break discovery
            result = SourceResult(
                adapter=self.name,
                errors=[AgentError(code="ADAPTER_FAILURE", message=f"{type(exc).__name__}: {exc}"[:500])],
            )
        result.duration_ms = int((time.perf_counter() - start) * 1000)
        return result
