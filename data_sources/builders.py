"""Turn extracted values into shared-schema records, attaching evidence to each one."""
from __future__ import annotations

from collections.abc import Callable

from agents.shared.schemas import (
    ProductRecord,
    ProductSpecification,
    SourceEvidence,
    normalize_model_number,
    normalize_name,
)
from document_processing.extraction.spec_extractor import ExtractedSpec

# Identity fields describe the product itself; they are not "specifications".
IDENTITY_FIELDS = {"brand", "model_number", "price", "seller"}
# A document stating a warranty or price is not a technical specification of the product,
# but warranty IS a product attribute we compare, so it stays a spec.


def product_key(manufacturer: str, model: str) -> tuple[str, str]:
    return normalize_name(manufacturer), normalize_model_number(model)


def specs_from_extraction(
    extracted: list[ExtractedSpec], evidence_for: Callable[[ExtractedSpec], SourceEvidence]
) -> list[ProductSpecification]:
    return [
        ProductSpecification(
            name=s.name, value_raw=s.value_raw, value_numeric=s.value_numeric, unit=s.unit, evidence=evidence_for(s)
        )
        for s in extracted
        if s.name not in IDENTITY_FIELDS
    ]


def first_value(extracted: list[ExtractedSpec], name: str) -> str | None:
    for s in extracted:
        if s.name == name:
            return s.value_raw
    return None


def build_product(
    *,
    manufacturer: str,
    model: str,
    product_name: str | None,
    specs: list[ProductSpecification],
    sources: list[SourceEvidence],
    category: str | None = None,
    datasheet_url: str | None = None,
) -> ProductRecord:
    return ProductRecord(
        manufacturer_name=manufacturer,
        model_number=model,
        product_name=(product_name or f"{manufacturer} {model}")[:300],
        category=category,
        datasheet_url=datasheet_url,
        specifications=specs,
        sources=sources,
        is_synthetic=any(e.is_synthetic for e in sources),
    )
