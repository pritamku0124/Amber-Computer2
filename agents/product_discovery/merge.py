"""Merge results from many sources into one de-duplicated catalogue.

* Same product (exact model + matching manufacturer) from several sources becomes
  ONE ProductRecord that keeps EVERY spec value with its own evidence. Conflicts
  are preserved for the Verification Agent; nothing is overwritten here.
* Same supplier (same GSTIN, or matching company name) -> one SupplierRecord.
* Quotation product/supplier ids are re-pointed to the merged records.
"""
from __future__ import annotations

from agents.shared.schemas import (
    ProductRecord,
    ProductSpecification,
    SourceEvidence,
    SupplierQuotation,
    SupplierRecord,
)
from verification.identity_matching.matcher import companies_match, models_match
from verification.source_validation.reliability import identity_confidence  # noqa: F401  (re-exported)


def evidence_key(e: SourceEvidence) -> tuple:
    return (e.source_type, e.url, e.document_id, e.page, e.sheet, e.row)


def _best_source_rank(p: ProductRecord) -> float:
    return max((e.reliability or 0 for e in p.sources), default=0)


class ProductGroup:
    def __init__(self, first: ProductRecord):
        self.records = [first]

    def matches(self, p: ProductRecord) -> bool:
        head = self.records[0]
        return models_match(head.model_number, p.model_number) and companies_match(head.manufacturer_name, p.manufacturer_name)

    def merged(self) -> ProductRecord:
        # Identity fields come from the most reliable record (manufacturer docs beat shop pages).
        best = max(self.records, key=_best_source_rank)
        specs: list[ProductSpecification] = []
        seen_specs: set[tuple] = set()
        sources: list[SourceEvidence] = []
        seen_sources: set[tuple] = set()
        for rec in self.records:
            for s in rec.specifications:
                key = (s.name, s.value_numeric if s.value_numeric is not None else s.value_raw.lower(), evidence_key(s.evidence))
                if key not in seen_specs:
                    seen_specs.add(key)
                    specs.append(s.model_copy(update={"product_id": None}))
            for e in rec.sources:
                if evidence_key(e) not in seen_sources:
                    seen_sources.add(evidence_key(e))
                    sources.append(e)
        return ProductRecord(
            id=self.records[0].id,
            manufacturer_name=best.manufacturer_name,
            model_number=best.model_number,
            variant=best.variant,
            product_name=best.product_name,
            category=next((r.category for r in self.records if r.category), None),
            datasheet_url=next((r.datasheet_url for r in self.records if r.datasheet_url), None),
            specifications=specs,
            sources=sources,
            is_synthetic=any(r.is_synthetic for r in self.records),
        )


def _same_supplier(a: SupplierRecord, b: SupplierRecord) -> bool:
    if a.gstin and b.gstin:
        return a.gstin == b.gstin
    return companies_match(a.name, b.name)


def merge_catalog(
    products: list[ProductRecord], suppliers: list[SupplierRecord], quotations: list[SupplierQuotation]
) -> tuple[list[tuple[ProductRecord, int]], list[SupplierRecord], list[SupplierQuotation]]:
    """Returns ([(merged_product, n_records_merged)], suppliers, quotations)."""
    groups: list[ProductGroup] = []
    product_id_map: dict[str, ProductGroup] = {}
    for p in products:
        group = next((g for g in groups if g.matches(p)), None)
        if group is None:
            group = ProductGroup(p)
            groups.append(group)
        else:
            group.records.append(p)
        product_id_map[p.id] = group
    merged_products = {id(g): g.merged() for g in groups}

    merged_suppliers: list[SupplierRecord] = []
    supplier_id_map: dict[str, SupplierRecord] = {}
    for s in suppliers:
        existing = next((m for m in merged_suppliers if _same_supplier(m, s)), None)
        if existing is None:
            merged_suppliers.append(s)
            existing = s
        else:
            # keep the richer record's fields, but the first record's id
            updates = {k: getattr(s, k) for k in ("gstin", "website", "location", "gem_seller_id")
                       if getattr(existing, k) is None and getattr(s, k) is not None}
            if updates or s.evidence:
                idx = merged_suppliers.index(existing)
                seen = {evidence_key(e) for e in existing.evidence}
                extra = [e for e in s.evidence if evidence_key(e) not in seen]
                existing = existing.model_copy(update={**updates, "evidence": existing.evidence + extra})
                merged_suppliers[idx] = existing
                for old_id, rec in supplier_id_map.items():
                    if rec.id == existing.id:
                        supplier_id_map[old_id] = existing
        supplier_id_map[s.id] = existing

    merged_quotes: list[SupplierQuotation] = []
    seen_quotes: set[tuple] = set()
    for q in quotations:
        group = product_id_map.get(q.product_id)
        supplier = supplier_id_map.get(q.supplier_id)
        if group is None or supplier is None:
            continue  # orphan quotation: its product/supplier was not identified
        product = merged_products[id(group)]
        key = (product.id, supplier.id, q.unit_price, q.observed_at, evidence_key(q.evidence))
        if key in seen_quotes:
            continue
        seen_quotes.add(key)
        merged_quotes.append(q.model_copy(update={"product_id": product.id, "supplier_id": supplier.id}))

    return [(merged_products[id(g)], len(g.records)) for g in groups], merged_suppliers, merged_quotes
