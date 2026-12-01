"""Inputs/outputs of the Vendor Verification and Delivery Risk agents (MCP `assess_vendor`, `assess_delivery_risk`)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field

from .common import SourceEvidence, StrictModel
from .procurement import ProcurementRequest
from .product import SupplierQuotation, SupplierRecord
from .results import DeliveryRiskAssessment, VendorAssessment


class VendorInput(StrictModel):
    suppliers: list[SupplierRecord] = Field(min_length=1, max_length=200)
    quotations: list[SupplierQuotation] = Field(default_factory=list)  # their evidence counts as supplier history


class VendorReport(StrictModel):
    results: list[VendorAssessment]
    unverified_supplier_ids: list[str]


class DeliveryUpdate(StrictModel):
    """Optional information from a purchase order or the supplier after ordering."""

    product_id: str
    supplier_id: str
    status: Literal["confirmed", "dispatched", "delayed", "delivered"]
    expected_date: date | None = None
    evidence: SourceEvidence


class DeliveryInput(StrictModel):
    request: ProcurementRequest  # delivery_deadline and quantity come from here
    quotations: list[SupplierQuotation] = Field(min_length=1, max_length=1000)
    order_date: date | None = None  # when the order would be placed (default: as_of date)
    updates: list[DeliveryUpdate] = Field(default_factory=list)
    as_of: datetime | None = None
    stale_after_days: int | None = Field(default=None, ge=1, le=3650)


class DeliveryReport(StrictModel):
    request_id: str
    order_date: date
    required_by: date | None
    results: list[DeliveryRiskAssessment]
