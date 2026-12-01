"""Products, who makes them, who sells them, and at what price."""
from __future__ import annotations

from datetime import date, datetime

from pydantic import Field, model_validator

from .common import (
    SourceEvidence,
    StrictModel,
    new_id,
    normalize_model_number,
    normalize_name,
    utcnow,
)


class ProductSpecification(StrictModel):
    """ONE value of ONE attribute from ONE source.

    If the supplier says 75 W and the datasheet says 90 W, that is two
    ProductSpecification objects with the same `name` and different evidence.
    The verification engine compares them; nothing here overwrites anything.
    """

    id: str = Field(default_factory=lambda: new_id("spec"))
    product_id: str | None = None
    name: str = Field(min_length=1, max_length=100)  # normalised key, e.g. "power"
    value_raw: str = Field(min_length=1, max_length=500)  # exactly as the source wrote it
    value_numeric: float | None = None  # after unit normalisation
    unit: str | None = None  # normalised unit, e.g. "W"
    evidence: SourceEvidence

    @model_validator(mode="after")
    def _normalise_name(self) -> "ProductSpecification":
        self.name = self.name.strip().lower().replace(" ", "_")
        return self


class ManufacturerRecord(StrictModel):
    id: str = Field(default_factory=lambda: new_id("mfr"))
    name: str = Field(min_length=1, max_length=200)
    website: str | None = None
    country: str | None = None
    evidence: list[SourceEvidence] = Field(default_factory=list)

    normalized_name: str = ""  # always recomputed from `name`

    @model_validator(mode="after")
    def _normalise(self):
        self.normalized_name = normalize_name(self.name)
        return self


# Indian GSTIN: 2-digit state code, 10-char PAN, entity digit, 'Z', checksum.
GSTIN_PATTERN = r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$"


class SupplierRecord(StrictModel):
    id: str = Field(default_factory=lambda: new_id("sup"))
    name: str = Field(min_length=1, max_length=200)
    website: str | None = None
    gstin: str | None = Field(default=None, pattern=GSTIN_PATTERN)
    location: str | None = None
    gem_seller_id: str | None = None
    evidence: list[SourceEvidence] = Field(default_factory=list)

    normalized_name: str = ""  # always recomputed from `name`

    @model_validator(mode="after")
    def _normalise(self):
        self.normalized_name = normalize_name(self.name)
        return self


class ProductRecord(StrictModel):
    """A specific manufacturer + model, with all collected spec values and sources."""

    id: str = Field(default_factory=lambda: new_id("prd"))
    manufacturer_id: str | None = None
    manufacturer_name: str = Field(min_length=1, max_length=200)
    model_number: str = Field(min_length=1, max_length=100)
    variant: str | None = None
    product_name: str = Field(min_length=1, max_length=300)
    category: str | None = None
    datasheet_url: str | None = None
    specifications: list[ProductSpecification] = Field(default_factory=list)
    sources: list[SourceEvidence] = Field(default_factory=list)
    is_synthetic: bool = False
    normalized_model: str = ""  # always recomputed from `model_number`

    @model_validator(mode="after")
    def _link_specs(self) -> "ProductRecord":
        self.normalized_model = normalize_model_number(self.model_number)
        # Specs inherit this product's id so they stay linked when passed around.
        for spec in self.specifications:
            if spec.product_id is None:
                spec.product_id = self.id
            elif spec.product_id != self.id:
                raise ValueError(f"spec {spec.id} belongs to another product")
        return self

    def specs_named(self, name: str) -> list[ProductSpecification]:
        """All values for one attribute, possibly from several sources."""
        key = name.strip().lower().replace(" ", "_")
        return [s for s in self.specifications if s.name == key]


class SupplierQuotation(StrictModel):
    """One price observation. Never edited, only appended (price history).

    `None` means UNKNOWN, not zero: a quote that doesn't mention delivery
    charges has delivery_charge=None, and cost comparison must treat it as missing.
    """

    id: str = Field(default_factory=lambda: new_id("quo"))
    product_id: str
    supplier_id: str
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    unit_price: float = Field(gt=0)
    price_includes_tax: bool | None = None
    tax_rate_percent: float | None = Field(default=None, ge=0, le=100)
    discount_percent: float | None = Field(default=None, ge=0, le=100)
    delivery_charge: float | None = Field(default=None, ge=0)  # total for the order
    other_charges: float | None = Field(default=None, ge=0)
    min_order_quantity: int | None = Field(default=None, gt=0)
    available_quantity: int | None = Field(default=None, ge=0)
    delivery_days: int | None = Field(default=None, ge=0, le=3650)
    warranty_months: int | None = Field(default=None, ge=0, le=600)
    valid_until: date | None = None
    observed_at: datetime = Field(default_factory=utcnow)
    evidence: SourceEvidence
