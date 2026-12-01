"""Users, uploaded documents and procurement requests."""
from datetime import date, datetime

from sqlalchemy import BigInteger, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database.base import Base, IdMixin, TimestampMixin, utcnow


class User(IdMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(30), default="procurement_manager")
    api_key_hash: Mapped[str | None] = mapped_column(String(128))  # never store raw keys


class UploadedDocument(IdMixin, Base):
    __tablename__ = "uploaded_documents"

    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    original_filename: Mapped[str] = mapped_column(String(255))
    stored_path: Mapped[str] = mapped_column(String(500))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)  # dedupe identical uploads
    document_kind: Mapped[str | None] = mapped_column(String(40))  # datasheet, quotation, ...
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProcurementRequestRow(IdMixin, TimestampMixin, Base):
    """Key fields as columns (for filtering) + the full validated request as JSON."""

    __tablename__ = "procurement_requests"

    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    product_name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    budget_per_unit: Mapped[float | None] = mapped_column(Float)
    total_budget: Mapped[float | None] = mapped_column(Float)
    delivery_deadline: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(30), default="submitted", index=True)
    raw_text: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict]  # ProcurementRequest.model_dump(mode="json")
    # Products found for this request (by discovery or document uploads), in ranked order.
    candidate_product_ids: Mapped[list | None]

    recommendations = relationship("RecommendationRow", back_populates="request")
