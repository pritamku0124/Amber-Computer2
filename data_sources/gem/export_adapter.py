"""Government e-Marketplace (GeM) listings, from exported CSV/Excel files.

GeM (gem.gov.in) has no open public product API, and automated scraping of it
is not permitted. So this adapter reads listing exports a buyer downloads or
compiles from their own GeM account, saved in GEM_EXPORT_DIR (or uploaded).
Every row keeps its file/sheet/row reference as evidence.
"""
from __future__ import annotations

from pathlib import Path

from agents.shared.schemas import (
    SourceEvidence,
    SourceType,
    SupplierQuotation,
    SupplierRecord,
    normalize_name,
)
from document_processing.extraction.spec_extractor import extract_specs

from ..base import SourceAdapter, SourceQuery, SourceResult
from ..builders import build_product, product_key, specs_from_extraction
from ..parsing import map_headers, parse_amount, parse_days, parse_months
from ..tabular import file_timestamp, read_table

ALIASES = {
    "product_name": ["product", "product title", "item name", "title"],
    "category": ["category", "product category"],
    "brand": ["brand", "make", "manufacturer", "oem"],
    "model": ["model", "model no", "model number"],
    "seller": ["seller", "seller name", "vendor", "vendor name"],
    "seller_id": ["seller id", "vendor id"],
    "price": ["price", "offer price", "unit price", "price inr", "price (inr)"],
    "warranty": ["warranty", "warranty period"],
    "delivery_days": ["delivery days", "delivery period", "delivery time", "lead time"],
    "url": ["url", "product url", "link", "product link"],
    "min_qty": ["min order qty", "moq", "minimum order quantity"],
}


def _tokens(text: str) -> set[str]:
    return {t for t in normalize_name(text).split() if len(t) > 2}


def matches(query: SourceQuery, haystack: str) -> bool:
    wanted = _tokens(query.text)
    if not wanted:
        return True
    hits = len(wanted & _tokens(haystack))
    return hits >= max(1, (len(wanted) + 1) // 2)


class GeMExportAdapter(SourceAdapter):
    name = "gem_export"
    source_type = SourceType.GEM

    def __init__(self, files: list[tuple[str | Path, str]], *, synthetic: bool = False, import_all: bool = False):
        """files = [(path, document_id), ...]; document_id links to uploaded_documents.

        import_all=True ignores the search text (used when a user uploads an export to import it).
        """
        self.files = [(Path(p), doc_id) for p, doc_id in files]
        self.synthetic = synthetic
        self.import_all = import_all

    def is_available(self) -> bool:
        return any(p.exists() for p, _ in self.files)

    def _search(self, query: SourceQuery) -> SourceResult:
        result = SourceResult(adapter=self.name)
        products: dict[tuple, object] = {}
        suppliers: dict[str, SupplierRecord] = {}

        for path, doc_id in self.files:
            if not path.exists():
                result.warnings.append(f"GeM export not found: {path.name}")
                continue
            captured_at = file_timestamp(path)  # export date = when these prices were observed
            for row in read_table(path):
                known, other = map_headers(row.values, ALIASES)
                haystack = " ".join(str(known.get(k) or "") for k in ("product_name", "category", "brand", "model"))
                if not self.import_all and not matches(query, haystack):
                    continue
                if query.manufacturer and normalize_name(query.manufacturer) not in normalize_name(str(known.get("brand") or "")):
                    continue
                brand, model = str(known.get("brand") or "").strip(), str(known.get("model") or "").strip()
                where = f"{path.name} row {row.row_number}"
                if not brand or not model:
                    result.warnings.append(f"{where}: missing brand or model; skipped")
                    continue

                url = str(known.get("url") or "").strip()

                def evidence(excerpt: str) -> SourceEvidence:
                    return SourceEvidence(
                        source_type=SourceType.GEM,
                        url=url if url.startswith(("http://", "https://")) else None,
                        document_id=doc_id, document_name=path.name,
                        sheet=row.sheet, row=row.row_number, excerpt=excerpt[:300],
                        is_synthetic=self.synthetic, retrieved_at=captured_at,
                    )

                key = product_key(brand, model)
                if key not in products:
                    lines = [f"{h}: {v}" for h, v in other.items()]
                    if known.get("warranty"):
                        lines.append(f"Warranty: {known['warranty']}")
                    extracted = extract_specs(lines)
                    products[key] = build_product(
                        manufacturer=brand, model=model,
                        product_name=str(known.get("product_name") or "") or None,
                        specs=specs_from_extraction(extracted, lambda s: evidence(s.line)),
                        sources=[evidence(haystack)],
                        category=str(known.get("category") or "") or query.category,
                    )
                product = products[key]

                seller = str(known.get("seller") or "").strip()
                price = parse_amount(known.get("price"))
                if not seller or price is None or price <= 0:
                    result.warnings.append(f"{where}: no seller or price; product kept without quotation")
                    continue
                skey = normalize_name(seller)
                if skey not in suppliers:
                    suppliers[skey] = SupplierRecord(
                        name=seller, gem_seller_id=str(known.get("seller_id") or "") or None,
                        evidence=[evidence(f"Seller: {seller}")],
                    )
                result.quotations.append(
                    SupplierQuotation(
                        product_id=product.id, supplier_id=suppliers[skey].id, unit_price=price,
                        delivery_days=parse_days(known.get("delivery_days")),
                        warranty_months=parse_months(known.get("warranty")),
                        min_order_quantity=int(parse_amount(known.get("min_qty")) or 0) or None,
                        observed_at=captured_at,
                        evidence=evidence(f"{seller}: {known.get('price')}"),
                    )
                )
                if len(products) >= query.max_results:
                    break

        result.products = list(products.values())
        result.suppliers = list(suppliers.values())
        return result
