"""Parse a supplier quotation spreadsheet (CSV/Excel) into SupplierQuotation records.

Each line item -> one ProductRecord (identity) + one SupplierQuotation (price).
Evidence keeps the exact sheet + row, so a reviewer can open the file and check.
Missing charges stay None (unknown); only explicit "Free"/"Included" becomes 0.
(PDF quotations are handled by the document processing phase.)
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from agents.shared.schemas import SourceEvidence, SourceType, SupplierQuotation, SupplierRecord

from ..base import SourceResult
from ..builders import build_product, product_key, specs_from_extraction
from ..parsing import map_headers, parse_amount, parse_date, parse_days, parse_months, parse_percent
from ..tabular import file_timestamp, read_table
from document_processing.extraction.spec_extractor import extract_specs

ALIASES = {
    "description": ["description", "item", "item description", "particulars", "product"],
    "brand": ["make", "brand", "manufacturer", "oem"],
    "model": ["model", "model no", "model number", "part no", "part number"],
    "quantity": ["qty", "quantity", "nos"],
    "unit_price": ["unit price", "rate", "unit rate", "price", "basic rate", "rate per unit"],
    "tax_percent": ["gst %", "gst", "tax %", "tax", "gst rate", "igst %"],
    "price_includes_tax": ["inclusive of gst", "incl gst", "tax included"],
    "discount_percent": ["discount %", "discount", "disc %"],
    "delivery_charge": ["freight", "delivery charges", "delivery charge", "transport", "freight charges"],
    "other_charges": ["other charges", "installation", "packing", "installation charges"],
    "delivery_days": ["delivery", "delivery period", "lead time", "delivery days"],
    "warranty": ["warranty", "warranty period"],
    "valid_until": ["valid until", "validity", "offer valid till", "valid till"],
}

YES = {"yes", "y", "true", "included", "inclusive", "incl"}
NO = {"no", "n", "false", "extra", "exclusive", "excl", "plus gst", "+gst"}


def _yes_no(value) -> bool | None:
    text = str(value or "").strip().lower()
    return True if text in YES else False if text in NO else None


def parse_quotation(
    path: str | Path,
    *,
    supplier: SupplierRecord,
    document_id: str,
    quoted_at: datetime | None = None,
    synthetic: bool = False,
) -> SourceResult:
    path = Path(path)
    # Without an explicit quotation date, the file's own date is the observation time
    # (re-reading the same file must not create "new" price observations).
    quoted_at = quoted_at or file_timestamp(path)
    result = SourceResult(adapter="supplier_quotation", suppliers=[supplier])
    products: dict[tuple, object] = {}

    for row in read_table(path):
        known, other = map_headers(row.values, ALIASES)
        where = f"{path.name}{f' [{row.sheet}]' if row.sheet else ''} row {row.row_number}"
        price = parse_amount(known.get("unit_price"))
        brand, model = str(known.get("brand") or "").strip(), str(known.get("model") or "").strip()
        if price is None and not model:
            continue  # totals / notes / blank-ish rows
        if not brand or not model:
            result.warnings.append(f"{where}: line item has no make/model; cannot identify product, skipped")
            continue
        if price is None or price <= 0:
            result.warnings.append(f"{where}: no valid unit price for {brand} {model}; skipped")
            continue

        excerpt = " | ".join(f"{k}: {v}" for k, v in row.values.items() if v not in (None, ""))[:300]
        evidence = SourceEvidence(
            source_type=SourceType.SUPPLIER_QUOTATION, document_id=document_id, document_name=path.name,
            sheet=row.sheet, row=row.row_number, excerpt=excerpt, is_synthetic=synthetic,
            retrieved_at=quoted_at,
        )
        key = product_key(brand, model)
        if key not in products:
            extracted = extract_specs([f"{h}: {v}" for h, v in other.items()])
            products[key] = build_product(
                manufacturer=brand, model=model,
                product_name=str(known.get("description") or "") or None,
                specs=specs_from_extraction(extracted, lambda s: evidence), sources=[evidence],
            )
        tax_flag = known.get("price_includes_tax")
        tax_percent_raw = known.get("tax_percent")
        includes_tax = _yes_no(tax_flag) if tax_flag is not None else None
        if includes_tax is None and str(tax_percent_raw or "").strip().lower() in YES:
            includes_tax, tax_percent_raw = True, None  # "GST: Included"

        result.quotations.append(
            SupplierQuotation(
                product_id=products[key].id,
                supplier_id=supplier.id,
                unit_price=price,
                price_includes_tax=includes_tax,
                tax_rate_percent=parse_percent(tax_percent_raw),
                discount_percent=parse_percent(known.get("discount_percent")),
                delivery_charge=parse_amount(known.get("delivery_charge")),
                other_charges=parse_amount(known.get("other_charges")),
                available_quantity=int(parse_amount(known.get("quantity")) or 0) or None,
                delivery_days=parse_days(known.get("delivery_days")),
                warranty_months=parse_months(known.get("warranty")),
                valid_until=parse_date(known.get("valid_until")),
                evidence=evidence,
                observed_at=quoted_at,
            )
        )

    result.products = list(products.values())
    if not result.quotations:
        result.warnings.append(f"{path.name}: no usable line items found")
    return result
