"""Shared logic for adapters that read a product web page the user pointed us to."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from agents.shared.schemas import (
    AgentError,
    SourceEvidence,
    SourceType,
    SupplierQuotation,
    SupplierRecord,
    normalize_name,
)
from document_processing.extraction.spec_extractor import ExtractedSpec, extract_specs

from .base import SourceAdapter, SourceQuery, SourceResult
from .builders import build_product, first_value, specs_from_extraction
from .html_text import html_to_text
from .http import FetchedDocument, FetchError, SafeFetcher
from .safety import find_injection_attempts

# Headings after which a product page lists OTHER products (carousels, comparisons). Specs and
# prices below them must not be attributed to this product.
OTHER_PRODUCTS = re.compile(
    r"^\s*(you may also like|compare with similar (items|products)|similar (items|products)|related products|"
    r"view more similar products|customers (also|who) (viewed|bought)|people also (viewed|bought)|"
    r"frequently bought together|recently viewed|more from this (brand|seller)|top picks)\b", re.I)


def main_product_lines(lines: list[str]) -> tuple[list[str], str | None]:
    """Cut the page at the first 'other products' heading (ignoring the very top: menus)."""
    for i, line in enumerate(lines):
        if i > 5 and OTHER_PRODUCTS.match(line):
            return lines[:i], line.strip()
    return lines, None


class WebPageAdapter(SourceAdapter):
    """Fetch -> clean text -> extract specs -> ProductRecord (+ hook for prices)."""

    def __init__(self, fetcher: SafeFetcher):
        self.fetcher = fetcher

    def urls_for(self, query: SourceQuery) -> list[str]:  # pragma: no cover - overridden
        raise NotImplementedError

    def _search(self, query: SourceQuery) -> SourceResult:
        result = SourceResult(adapter=self.name)
        for url in self.urls_for(query)[: query.max_results]:
            try:
                doc = self.fetcher.fetch(url)
            except FetchError as exc:
                result.errors.append(AgentError(code=exc.code, message=str(exc), retryable=exc.retryable))
                continue
            if doc.is_pdf:
                result.warnings.append(f"{url}: PDF datasheets are handled by document processing (upload it)")
                continue
            result.merge(self.parse_page(doc, query))
        return result

    def evidence(self, doc: FetchedDocument, spec: ExtractedSpec | None = None) -> SourceEvidence:
        return SourceEvidence(
            source_type=self.source_type,
            url=doc.final_url,
            excerpt=spec.line[:300] if spec else None,
            retrieved_at=doc.fetched_at,
        )

    def parse_page(self, doc: FetchedDocument, query: SourceQuery) -> SourceResult:
        result = SourceResult(adapter=self.name)
        page = html_to_text(doc.text)
        suspicious = find_injection_attempts(page.lines)
        if suspicious:
            result.warnings.append(
                f"{doc.final_url}: page contains instruction-like text (ignored, treated as data): {suspicious[0]!r}"
            )
        lines, cut_at = main_product_lines(page.lines)
        if cut_at:
            result.warnings.append(f"{doc.final_url}: ignored everything after '{cut_at[:60]}' (other products)")
        extracted = extract_specs(lines)
        manufacturer = first_value(extracted, "brand") or query.manufacturer
        model = first_value(extracted, "model_number") or query.model_number
        if not manufacturer or not model:
            # We never guess identity. Unknown model = no product record.
            result.warnings.append(
                f"{doc.final_url}: could not identify {'manufacturer' if not manufacturer else 'model number'}; skipped"
            )
            return result
        specs = specs_from_extraction(extracted, lambda s: self.evidence(doc, s))
        product = build_product(
            manufacturer=manufacturer,
            model=model,
            product_name=page.title,
            specs=specs,
            sources=[self.evidence(doc)],
            category=query.category,
        )
        result.products.append(product)
        self.after_product(result, product, extracted, doc)
        return result

    def after_product(self, result, product, extracted, doc) -> None:
        """If the page shows a price, record it as a price observation from whoever sells on that page
        (the named seller, else the site itself, e.g. a manufacturer's own online shop)."""
        price_spec = next((s for s in extracted if s.name == "price"), None)
        if price_spec is None or not price_spec.value_numeric:
            result.warnings.append(f"{doc.final_url}: no price on the page (e.g. 'price on request'); none recorded")
            return
        name = first_value(extracted, "seller") or site_name(doc.final_url)
        supplier = next((s for s in result.suppliers if s.normalized_name == normalize_name(name)), None)
        if supplier is None:
            supplier = SupplierRecord(name=name, website=f"https://{site_name(doc.final_url)}",
                                      evidence=[self.evidence(doc)])
            result.suppliers.append(supplier)
        text = price_spec.line.lower()
        includes_tax = True if re.search(r"incl\w*\.?\s*(of\s+)?(all\s+)?(taxes|tax|gst)", text) else (
            False if re.search(r"\+\s*gst|excl\w*\.?\s*(of\s+)?(gst|tax)", text) else None)
        warranty = next((s for s in extracted if s.name == "warranty_months"), None)
        result.quotations.append(SupplierQuotation(
            product_id=product.id, supplier_id=supplier.id, unit_price=price_spec.value_numeric,
            price_includes_tax=includes_tax,
            warranty_months=int(warranty.value_numeric) if warranty and warranty.value_numeric else None,
            observed_at=doc.fetched_at, evidence=self.evidence(doc, price_spec)))


def site_name(url: str) -> str:
    host = urlsplit(url).hostname or url
    return host.removeprefix("www.")
