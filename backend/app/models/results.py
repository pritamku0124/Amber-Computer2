"""Agent outputs, reviews and logs.

Pattern: a few columns we filter/sort on + the full Pydantic result as JSON in `result`.
That keeps the tables simple while preserving every detail (evidence, findings, ...).
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database.base import Base, IdMixin, TimestampMixin


def _request_fk(nullable: bool = False):
    return mapped_column(
        ForeignKey("procurement_requests.id", ondelete="CASCADE"), index=True, nullable=nullable
    )


class ProductVerificationRow(IdMixin, TimestampMixin, Base):
    __tablename__ = "product_verifications"

    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    request_id: Mapped[str | None] = _request_fk(nullable=True)
    identity_verified: Mapped[bool] = mapped_column(Boolean)
    conflict_count: Mapped[int] = mapped_column(Integer, default=0)
    confidence: Mapped[float] = mapped_column(Float)
    needs_human_review: Mapped[bool] = mapped_column(Boolean, default=False)
    result: Mapped[dict]


class ComplianceResultRow(IdMixin, TimestampMixin, Base):
    __tablename__ = "compliance_results"

    request_id: Mapped[str] = _request_fk()
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    mandatory_passed: Mapped[bool | None] = mapped_column(Boolean)
    confidence: Mapped[float] = mapped_column(Float)
    needs_human_review: Mapped[bool] = mapped_column(Boolean, default=False)
    result: Mapped[dict]


class ComparisonRow(IdMixin, TimestampMixin, Base):
    __tablename__ = "comparisons"

    request_id: Mapped[str] = _request_fk()
    confidence: Mapped[float] = mapped_column(Float)
    result: Mapped[dict]


class RecommendationRow(IdMixin, TimestampMixin, Base):
    __tablename__ = "recommendations"

    request_id: Mapped[str] = _request_fk()
    recommended_product_id: Mapped[str | None] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(30))
    confidence: Mapped[float] = mapped_column(Float)
    needs_human_review: Mapped[bool] = mapped_column(Boolean, default=False)
    result: Mapped[dict]

    request = relationship("ProcurementRequestRow", back_populates="recommendations")


class VendorAssessmentRow(IdMixin, TimestampMixin, Base):
    __tablename__ = "vendor_assessments"

    supplier_id: Mapped[str] = mapped_column(ForeignKey("suppliers.id", ondelete="CASCADE"), index=True)
    reliability_score: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)
    result: Mapped[dict]


class DeliveryRiskAssessmentRow(IdMixin, TimestampMixin, Base):
    __tablename__ = "delivery_risk_assessments"

    request_id: Mapped[str] = _request_fk()
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    supplier_id: Mapped[str] = mapped_column(ForeignKey("suppliers.id", ondelete="CASCADE"))
    risk_level: Mapped[str] = mapped_column(String(10), index=True)
    confidence: Mapped[float] = mapped_column(Float)
    result: Mapped[dict]


class AgentRun(IdMixin, Base):
    """Execution log: one row per agent call."""

    __tablename__ = "agent_runs"
    __table_args__ = (Index("ix_agent_runs_agent_started", "agent_name", "started_at"),)

    request_id: Mapped[str | None] = _request_fk(nullable=True)
    agent_name: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(20))
    confidence: Mapped[float | None] = mapped_column(Float)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    input: Mapped[dict | None]
    output: Mapped[dict | None]
    errors: Mapped[list | None]


class McpToolLog(IdMixin, TimestampMixin, Base):
    __tablename__ = "mcp_tool_logs"
    __table_args__ = (Index("ix_mcp_tool_logs_tool_created", "tool_name", "created_at"),)

    tool_name: Mapped[str] = mapped_column(String(60))
    arguments: Mapped[dict]
    status: Mapped[str] = mapped_column(String(20))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)


class HumanReview(IdMixin, TimestampMixin, Base):
    __tablename__ = "human_reviews"

    request_id: Mapped[str | None] = _request_fk(nullable=True)
    entity_type: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[str] = mapped_column(String(32), index=True)
    reason: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(10))
    description: Mapped[str] = mapped_column(Text)
    details: Mapped[dict]
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    resolved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    resolution_note: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
