"""Turn an uploaded document into shared-schema records, with page/sheet/row evidence.

Supported:
* PDF datasheet (manufacturer or certification) -> ProductRecord, each spec citing its page.
* PDF quotation, single-item "label: value" layout -> ProductRecord + SupplierQuotation.
  (Multi-item tabular PDF quotations: upload the Excel version, or enable the LLM later.)
* Excel/CSV quotation -> via data_sources.quotation_parser (sheet + row evidence).
* Excel/CSV GeM export -> via data_sources.gem.export_adapter.

All document text is DATA. It is scanned for injection attempts and never executed.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Literal

from agents.shared.schemas import (
    SourceEvidence,
    SourceType,
    SupplierQuotation,
    SupplierRecord,
    normalize_model_number,
)
from data_sources.base import SourceQuery, SourceResult
from data_sources.builders import build_product, first_value, specs_from_extraction
from data_sources.gem.export_adapter import GeMExportAdapter
from data_sources.parsing import parse_amount, parse_date, parse_days, parse_percent
from data_sources.quotation_parser.parser import parse_quotation
from data_sources.safety import find_injection_attempts
from data_sources.tabular import file_timestamp
from document_processing.extraction.spec_extractor import ExtractedSpec, extract_specs
from document_processing.ocr.ocr import OCR_UNAVAILABLE_MESSAGE, ocr_available
from document_processing.pdf.reader import read_pdf

DocumentKind = Literal["datasheet", "certificate", "quotation", "gem_export"]


def _flatten(pages) -> tuple[list[str], list[int]]:
    lines, page_of = [], []
    for page in pages:
        for line in page.lines:
            lines.append(line)
            page_of.append(page.number)
    return lines, page_of


def _label_value(lines: list[str], labels: tuple[str, ...]) -> tuple[str | None, int | None]:
    rx = re.compile(r"^\s*(?:" + "|".join(re.escape(l) for l in labels) + r")\b\s*(?:\([^)]*\))?\s*[:\-–|=]\s*(.+)$", re.I)
    for i, line in enumerate(lines):
        m = rx.match(line)
        if m:
            return m.group(1).strip(), i
    return None, None


def extract_pdf(
    path: str | Path,
    *,
    kind: DocumentKind,
    document_id: str,
    document_name: str,
    manufacturer_hint: str | None = None,
    model_hint: str | None = None,
    supplier: SupplierRecord | None = None,
    quoted_at: datetime | None = None,
    synthetic: bool = False,
) -> SourceResult:
    result = SourceResult(adapter=f"document_{kind}")
    doc = read_pdf(path)
    result.warnings += doc.warnings
    if doc.pages_without_text and not ocr_available():
        result.warnings.append(OCR_UNAVAILABLE_MESSAGE)
    lines, page_of = _flatten(doc.pages)
    if not lines:
        result.warnings.append(f"{document_name}: no readable text")
        return result
    suspicious = find_injection_attempts(lines)
    if suspicious:
        result.warnings.append(f"{document_name}: contains instruction-like text (ignored, treated as data): {suspicious[0]!r}")

    source_type = {
        "datasheet": SourceType.MANUFACTURER_DATASHEET,
        "certificate": SourceType.CERTIFICATION,
        "quotation": SourceType.SUPPLIER_QUOTATION,
    }[kind]
    captured = quoted_at or file_timestamp(path)

    def evidence(line_index: int | None, excerpt: str | None = None) -> SourceEvidence:
        return SourceEvidence(
            source_type=source_type, document_id=document_id, document_name=document_name,
            page=page_of[line_index] if line_index is not None else None,
            excerpt=(excerpt or (lines[line_index] if line_index is not None else None) or "")[:300] or None,
            retrieved_at=captured, is_synthetic=synthetic,
        )

    extracted = extract_specs(lines)
    manufacturer = first_value(extracted, "brand") or manufacturer_hint
    model = first_value(extracted, "model_number") or model_hint
    if model and model_hint and normalize_model_number(model) != normalize_model_number(model_hint):
        result.warnings.append(f"{document_name}: document is for model {model!r}, not the expected {model_hint!r}")
    if not manufacturer or not model:
        missing = "manufacturer" if not manufacturer else "model number"
        result.warnings.append(f"{document_name}: could not identify the {missing}; provide it as a hint")
        return result

    title = next((l for l in lines[:5] if normalize_model_number(model) in normalize_model_number(l)), None)
    # Quote the line the value was READ from (for "Label" / "value" on separate lines that is the joined
    # "Label: value"), so the citation always contains the value it supports.
    specs = specs_from_extraction(extracted, lambda s: evidence(s.line_index, s.line))
    product = build_product(manufacturer=manufacturer, model=model, product_name=title, specs=specs,
                            sources=[evidence(0, f"{document_name}: {lines[0]}")])
    result.products.append(product)

    if kind == "quotation":
        if supplier is None:
            result.warnings.append(f"{document_name}: quotation uploaded without a supplier name; price not stored")
            return result
        price = next((s for s in extracted if s.name == "price" and s.value_numeric), None)
        if price is None:
            result.warnings.append(f"{document_name}: no unit price found")
            return result
        _add_pdf_quotation(result, lines, price, product.id, supplier, evidence, captured)
    return result


def _add_pdf_quotation(result, lines, price: ExtractedSpec, product_id, supplier, evidence, captured) -> None:
    gst, _ = _label_value(lines, ("gst", "gst rate", "tax", "igst"))
    discount, _ = _label_value(lines, ("discount",))
    freight, _ = _label_value(lines, ("freight", "delivery charges", "delivery charge", "transport"))
    delivery, _ = _label_value(lines, ("delivery period", "delivery", "lead time"))
    validity, _ = _label_value(lines, ("valid until", "validity", "valid till", "offer valid till"))
    warranty = next((s for s in extract_specs(lines) if s.name == "warranty_months"), None)
    includes_tax = True if gst and gst.lower() in ("included", "inclusive", "incl") else (
        False if gst and re.search(r"\b(?:extra|plus|\+|excl|exclusive)\b", gst.lower()) else None)
    result.suppliers.append(supplier)
    result.quotations.append(SupplierQuotation(
        product_id=product_id, supplier_id=supplier.id, unit_price=price.value_numeric,
        price_includes_tax=includes_tax,
        tax_rate_percent=parse_percent(gst) if gst and includes_tax is not True else None,
        discount_percent=parse_percent(discount), delivery_charge=parse_amount(freight),
        delivery_days=parse_days(delivery), valid_until=parse_date(validity),
        warranty_months=int(warranty.value_numeric) if warranty and warranty.value_numeric else None,
        observed_at=captured, evidence=evidence(price.line_index, price.line),
    ))


def extract_document(
    path: str | Path,
    *,
    kind: DocumentKind,
    document_id: str,
    document_name: str,
    manufacturer_hint: str | None = None,
    model_hint: str | None = None,
    supplier: SupplierRecord | None = None,
    synthetic: bool = False,
) -> SourceResult:
    suffix = Path(path).suffix.lower()
    if suffix == ".pdf":
        if kind == "gem_export":
            return SourceResult(adapter="document", warnings=["GeM exports must be CSV or Excel"])
        return extract_pdf(path, kind=kind, document_id=document_id, document_name=document_name,
                           manufacturer_hint=manufacturer_hint, model_hint=model_hint, supplier=supplier,
                           synthetic=synthetic)
    if kind == "quotation":
        if supplier is None:
            return SourceResult(adapter="document", warnings=["a quotation needs a supplier name"])
        return parse_quotation(path, supplier=supplier, document_id=document_id, synthetic=synthetic)
    if kind == "gem_export":
        adapter = GeMExportAdapter([(path, document_id)], synthetic=synthetic, import_all=True)
        return adapter.search(SourceQuery(text="import", max_results=100))
    return SourceResult(adapter="document", warnings=[f"{kind} documents must be PDF"])
