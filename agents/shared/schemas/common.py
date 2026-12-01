"""Building blocks shared by every schema: IDs, enums, confidence, source evidence.

Design rule: every important fact in the system carries a `SourceEvidence`
saying exactly where it came from (URL, document page, sheet/row, ...).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from enum import Enum
from typing import Annotated
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

# ---------------------------------------------------------------- helpers


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    """Readable, globally unique IDs like `prd_3f9a1c0b7d2e`.

    The prefix tells you what kind of object an ID points to when you read logs.
    """
    return f"{prefix}_{uuid4().hex[:12]}"


_MODEL_JUNK = re.compile(r"[\s\-_./]+")


def normalize_model_number(model: str) -> str:
    """`fan-500`, `FAN 500`, `Fan_500` -> `FAN500` so they can be matched exactly."""
    return _MODEL_JUNK.sub("", model).upper()


def normalize_name(name: str) -> str:
    """Company names: lower-case, collapse whitespace, drop punctuation."""
    cleaned = re.sub(r"[^\w\s]", " ", name.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


# Confidence is always a probability-like number between 0 and 1.
Confidence = Annotated[float, Field(ge=0.0, le=1.0)]


class StrictModel(BaseModel):
    """Base for all schemas: reject unknown fields and strip whitespace.

    `extra="forbid"` means a typo like `quantitty=5` is an error, not silently ignored.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------- enums


class SourceType(str, Enum):
    MANUFACTURER_WEBSITE = "manufacturer_website"
    MANUFACTURER_DATASHEET = "manufacturer_datasheet"
    CERTIFICATION = "certification"
    GEM = "gem"
    SUPPLIER_WEBSITE = "supplier_website"
    SUPPLIER_QUOTATION = "supplier_quotation"
    CATALOGUE = "catalogue"
    WEB_SEARCH = "web_search"
    USER_INPUT = "user_input"
    SAMPLE_DATA = "sample_data"  # clearly-labelled synthetic data


# Default trust level per source type. Official manufacturer documents are the
# most authoritative for specifications; web search snippets the least.
DEFAULT_RELIABILITY: dict[SourceType, float] = {
    SourceType.MANUFACTURER_DATASHEET: 0.95,
    SourceType.CERTIFICATION: 0.95,
    SourceType.MANUFACTURER_WEBSITE: 0.9,
    SourceType.GEM: 0.85,
    SourceType.SUPPLIER_QUOTATION: 0.8,
    SourceType.CATALOGUE: 0.75,
    SourceType.SUPPLIER_WEBSITE: 0.65,
    SourceType.USER_INPUT: 0.6,
    SourceType.WEB_SEARCH: 0.4,
    SourceType.SAMPLE_DATA: 0.5,
}


class ComplianceStatus(str, Enum):
    COMPLIANT = "compliant"
    NON_COMPLIANT = "non_compliant"
    UNKNOWN = "unknown"


class Priority(str, Enum):
    LOWEST_PRICE = "lowest_price"
    BEST_PERFORMANCE = "best_performance"
    LONGEST_WARRANTY = "longest_warranty"
    FASTEST_DELIVERY = "fastest_delivery"
    BEST_VALUE = "best_value"


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ReviewReason(str, Enum):
    CONFLICTING_SPECIFICATIONS = "conflicting_specifications"
    UNKNOWN_MODEL = "unknown_model"
    UNVERIFIED_SUPPLIER = "unverified_supplier"
    MISSING_MANDATORY_INFO = "missing_mandatory_info"
    STALE_PRICE = "stale_price"
    UNCERTAIN_RECOMMENDATION = "uncertain_recommendation"
    LOW_CONFIDENCE = "low_confidence"
    AGENT_FAILURE = "agent_failure"


# ---------------------------------------------------------------- evidence


class SourceEvidence(StrictModel):
    """Where one fact came from. Attached to every spec value, price and finding."""

    id: str = Field(default_factory=lambda: new_id("ev"))
    source_type: SourceType
    url: str | None = None
    document_id: str | None = None  # uploaded_documents.id
    document_name: str | None = None
    page: int | None = Field(default=None, ge=1)
    sheet: str | None = None
    row: int | None = Field(default=None, ge=1)
    excerpt: str | None = Field(default=None, max_length=1000)  # short quote, not whole pages
    retrieved_at: datetime = Field(default_factory=utcnow)
    reliability: Confidence | None = None
    is_synthetic: bool = False

    @model_validator(mode="after")
    def _check_traceable(self) -> "SourceEvidence":
        # Evidence must point somewhere a human could go and check.
        if self.source_type not in (SourceType.USER_INPUT, SourceType.SAMPLE_DATA):
            if not (self.url or self.document_id or self.document_name):
                raise ValueError(
                    f"{self.source_type.value} evidence needs a url, document_id or document_name"
                )
        if self.url and not self.url.startswith(("http://", "https://")):
            raise ValueError("url must start with http:// or https://")
        if self.source_type == SourceType.SAMPLE_DATA:
            self.is_synthetic = True
        if self.reliability is None:
            self.reliability = DEFAULT_RELIABILITY[self.source_type]
        return self
