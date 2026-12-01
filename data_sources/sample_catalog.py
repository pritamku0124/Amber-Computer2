"""Clearly-labelled SYNTHETIC sample catalogue (sample_data/catalog.json).

Used for demos and tests when no real sources are configured. Every record is
marked is_synthetic=True, all URLs use the reserved `.invalid` domain (which can
never resolve to a real website), and manufacturers/suppliers are fictional.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from agents.shared.schemas import (
    ProductSpecification,
    SourceEvidence,
    SourceType,
    SupplierQuotation,
    SupplierRecord,
)

from .base import SourceAdapter, SourceQuery, SourceResult
from .builders import build_product
from .gem.export_adapter import matches

DEFAULT_PATH = Path(__file__).resolve().parents[1] / "sample_data" / "catalog.json"


class SampleCatalogAdapter(SourceAdapter):
    name = "sample_catalog"
    source_type = SourceType.SAMPLE_DATA

    def __init__(self, path: str | Path = DEFAULT_PATH):
        self.path = Path(path)

    def is_available(self) -> bool:
        return self.path.exists()

    @staticmethod
    def _evidence(src: dict) -> SourceEvidence:
        assert ".invalid" in src["url"], "sample data must use .invalid URLs"
        return SourceEvidence(
            source_type=src["type"], url=src["url"], page=src.get("page"),
            excerpt=src.get("excerpt"), is_synthetic=True,
            **({"retrieved_at": datetime.fromisoformat(src["retrieved_at"])} if src.get("retrieved_at") else {}),
        )

    def _search(self, query: SourceQuery) -> SourceResult:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        result = SourceResult(adapter=self.name, warnings=["Results include SYNTHETIC sample data (sample_data/catalog.json)"])

        suppliers = {
            s["key"]: SupplierRecord(name=s["name"], gstin=s.get("gstin"), location=s.get("location"),
                                     website=s.get("website"), evidence=[self._evidence(s["source"])])
            for s in data["suppliers"]
        }
        used_suppliers: set[str] = set()
        for item in data["products"]:
            if not matches(query, f"{item['name']} {item.get('category', '')} {item['manufacturer']} {item['model']}"):
                continue
            specs = [
                ProductSpecification(name=s["name"], value_raw=s["value_raw"], value_numeric=s.get("value_numeric"),
                                     unit=s.get("unit"), evidence=self._evidence(s["source"]))
                for s in item["specs"]
            ]
            product = build_product(
                manufacturer=item["manufacturer"], model=item["model"], product_name=item["name"],
                specs=specs, sources=[self._evidence(s) for s in item["sources"]],
                category=item.get("category"), datasheet_url=item.get("datasheet_url"),
            )
            result.products.append(product)
            for q in item.get("quotations", []):
                supplier = suppliers[q["supplier"]]
                used_suppliers.add(q["supplier"])
                fields = {k: v for k, v in q.items() if k not in ("supplier", "source", "observed_at")}
                result.quotations.append(
                    SupplierQuotation(product_id=product.id, supplier_id=supplier.id,
                                      observed_at=datetime.fromisoformat(q["observed_at"]),
                                      evidence=self._evidence(q["source"]), **fields)
                )
            if len(result.products) >= query.max_results:
                break
        result.suppliers = [suppliers[k] for k in used_suppliers]
        return result
