"""Manufacturers, suppliers, products, specifications, evidence and quotations."""
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database.base import Base, IdMixin, TimestampMixin, utcnow


class Manufacturer(IdMixin, TimestampMixin, Base):
    __tablename__ = "manufacturers"

    name: Mapped[str] = mapped_column(String(200))
    normalized_name: Mapped[str] = mapped_column(String(200), unique=True)
    website: Mapped[str | None] = mapped_column(String(500))
    country: Mapped[str | None] = mapped_column(String(100))

    products = relationship("Product", back_populates="manufacturer")


class Supplier(IdMixin, TimestampMixin, Base):
    __tablename__ = "suppliers"

    name: Mapped[str] = mapped_column(String(200))
    normalized_name: Mapped[str] = mapped_column(String(200), index=True)
    gstin: Mapped[str | None] = mapped_column(String(15), unique=True)  # NULLs don't clash
    gem_seller_id: Mapped[str | None] = mapped_column(String(100))
    website: Mapped[str | None] = mapped_column(String(500))
    location: Mapped[str | None] = mapped_column(String(200))


class Product(IdMixin, TimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (
        # Same manufacturer + same model + same variant = same product.
        UniqueConstraint("manufacturer_id", "normalized_model", "variant", name="uq_products_identity"),
    )

    manufacturer_id: Mapped[str] = mapped_column(
        ForeignKey("manufacturers.id", ondelete="RESTRICT"), index=True
    )
    model_number: Mapped[str] = mapped_column(String(100))
    normalized_model: Mapped[str] = mapped_column(String(100), index=True)
    variant: Mapped[str] = mapped_column(String(100), default="")  # "" not NULL so uniqueness works
    product_name: Mapped[str] = mapped_column(String(300))
    category: Mapped[str | None] = mapped_column(String(100), index=True)
    datasheet_url: Mapped[str | None] = mapped_column(String(1000))
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)

    manufacturer = relationship("Manufacturer", back_populates="products")
    specifications = relationship(
        "ProductSpecificationRow", back_populates="product", cascade="all, delete-orphan"
    )
    quotations = relationship("SupplierQuotationRow", back_populates="product")


class SourceEvidenceRow(IdMixin, Base):
    """Where a fact came from. Referenced by specs, quotations and product_sources."""

    __tablename__ = "source_evidence"

    source_type: Mapped[str] = mapped_column(String(40), index=True)
    url: Mapped[str | None] = mapped_column(String(2000))
    document_id: Mapped[str | None] = mapped_column(
        ForeignKey("uploaded_documents.id", ondelete="SET NULL"), index=True
    )
    document_name: Mapped[str | None] = mapped_column(String(255))
    page: Mapped[int | None] = mapped_column(Integer)
    sheet: Mapped[str | None] = mapped_column(String(100))
    row: Mapped[int | None] = mapped_column(Integer)
    excerpt: Mapped[str | None] = mapped_column(Text)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reliability: Mapped[float | None] = mapped_column(Float)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)


class ProductSource(IdMixin, TimestampMixin, Base):
    """Links a product to every source where it was found (listing, datasheet, GeM, ...)."""

    __tablename__ = "product_sources"
    __table_args__ = (UniqueConstraint("product_id", "evidence_id", name="uq_product_sources_pair"),)

    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    evidence_id: Mapped[str] = mapped_column(ForeignKey("source_evidence.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(40), default="listing")


class ProductSpecificationRow(IdMixin, TimestampMixin, Base):
    """One attribute value from one source. Several rows per attribute are normal."""

    __tablename__ = "product_specifications"
    __table_args__ = (Index("ix_product_specifications_product_name", "product_id", "name"),)

    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    value_raw: Mapped[str] = mapped_column(String(500))
    value_numeric: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str | None] = mapped_column(String(30))
    evidence_id: Mapped[str] = mapped_column(ForeignKey("source_evidence.id", ondelete="RESTRICT"))

    product = relationship("Product", back_populates="specifications")
    evidence = relationship("SourceEvidenceRow")


class SupplierQuotationRow(IdMixin, Base):
    """Price observations: APPEND-ONLY. See the listener below."""

    __tablename__ = "supplier_quotations"
    __table_args__ = (
        Index("ix_supplier_quotations_history", "product_id", "supplier_id", "observed_at"),
    )

    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"))
    supplier_id: Mapped[str] = mapped_column(ForeignKey("suppliers.id", ondelete="RESTRICT"), index=True)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    unit_price: Mapped[float] = mapped_column(Float)
    price_includes_tax: Mapped[bool | None] = mapped_column(Boolean)
    tax_rate_percent: Mapped[float | None] = mapped_column(Float)
    discount_percent: Mapped[float | None] = mapped_column(Float)
    delivery_charge: Mapped[float | None] = mapped_column(Float)  # NULL = unknown, not zero
    other_charges: Mapped[float | None] = mapped_column(Float)
    min_order_quantity: Mapped[int | None] = mapped_column(Integer)
    available_quantity: Mapped[int | None] = mapped_column(Integer)
    delivery_days: Mapped[int | None] = mapped_column(Integer)
    warranty_months: Mapped[int | None] = mapped_column(Integer)
    valid_until: Mapped[date | None] = mapped_column(Date)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    evidence_id: Mapped[str] = mapped_column(ForeignKey("source_evidence.id", ondelete="RESTRICT"))

    product = relationship("Product", back_populates="quotations")
    supplier = relationship("Supplier")
    evidence = relationship("SourceEvidenceRow")


class PriceHistoryError(Exception):
    """Raised when code tries to edit a stored price observation."""


@event.listens_for(SupplierQuotationRow, "before_update")
def _forbid_price_overwrite(mapper, connection, target):
    raise PriceHistoryError(
        "supplier_quotations is append-only: insert a new observation instead of editing "
        f"quotation {target.id}"
    )
