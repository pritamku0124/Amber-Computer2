"""What the user wants to buy: ProcurementRequest and its technical requirements."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field, model_validator

from .common import Priority, StrictModel, new_id, utcnow

Operator = Literal[">=", "<=", "==", "!=", "contains", "in"]
NUMERIC_OPERATORS = {">=", "<="}


class Requirement(StrictModel):
    """One technical condition, e.g. `energy_star_rating >= 5`.

    `attribute` uses the same normalised spec names as ProductSpecification.name,
    so the compliance agent can match them without guessing.
    """

    attribute: str = Field(min_length=1, max_length=100)
    operator: Operator
    value: float | str | list[str]
    unit: str | None = None
    mandatory: bool = True
    weight: float = Field(default=1.0, ge=0.0, le=10.0)  # importance when ranking
    description: str | None = None

    @model_validator(mode="after")
    def _check_operator_matches_value(self) -> "Requirement":
        if self.operator in NUMERIC_OPERATORS and not isinstance(self.value, (int, float)):
            raise ValueError(f"operator {self.operator} needs a numeric value")
        if self.operator == "in" and not isinstance(self.value, list):
            raise ValueError("operator 'in' needs a list of allowed values")
        self.attribute = self.attribute.strip().lower().replace(" ", "_")
        return self


class ProcurementRequest(StrictModel):
    """The validated version of e.g. "100 industrial fans, 5-star, 3 yr warranty, ₹2,000/unit"."""

    id: str = Field(default_factory=lambda: new_id("req"))
    product_name: str = Field(min_length=2, max_length=200)
    category: str | None = None
    quantity: int = Field(gt=0, le=10_000_000)
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    budget_per_unit: float | None = Field(default=None, gt=0)
    total_budget: float | None = Field(default=None, gt=0)
    min_warranty_months: int | None = Field(default=None, ge=0, le=600)
    requirements: list[Requirement] = Field(default_factory=list)
    delivery_deadline: date | None = None
    delivery_location: str | None = None
    priorities: list[Priority] = Field(default_factory=lambda: [Priority.BEST_VALUE])
    project_name: str | None = None
    notes: str | None = Field(default=None, max_length=5000)
    raw_text: str | None = Field(default=None, max_length=5000)  # original free-text request
    created_at: datetime = Field(default_factory=utcnow)

    @model_validator(mode="after")
    def _check_budget(self) -> "ProcurementRequest":
        if self.budget_per_unit and self.total_budget:
            if self.budget_per_unit * self.quantity > self.total_budget * 1.0001:
                raise ValueError(
                    "budget_per_unit × quantity exceeds total_budget; the two budgets disagree"
                )
        if len(set(self.priorities)) != len(self.priorities):
            raise ValueError("priorities must not contain duplicates")
        return self

    @property
    def effective_unit_budget(self) -> float | None:
        """Per-unit budget, derived from total_budget if only that was given."""
        if self.budget_per_unit is not None:
            return self.budget_per_unit
        if self.total_budget is not None:
            return self.total_budget / self.quantity
        return None
