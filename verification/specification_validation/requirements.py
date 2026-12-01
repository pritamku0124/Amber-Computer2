"""Deterministic checks: does a value satisfy a requirement? Do two values agree?

Used by verification (conflict severity) and by the compliance agent (Phase 6).
"""
from __future__ import annotations

from agents.shared.schemas import ProductSpecification, Requirement

# Relative tolerance per attribute when deciding whether two sources "agree".
# Ratings and warranty must match exactly; physical measurements allow rounding.
TOLERANCE: dict[str, float] = {
    "energy_star_rating": 0.0, "warranty_months": 0.0, "ip_rating": 0.0,
    "power": 0.02, "voltage": 0.05, "frequency": 0.0, "speed": 0.02,
    "sweep_size": 0.01, "air_delivery": 0.03, "weight": 0.05,
}
DEFAULT_TOLERANCE = 0.02


def values_agree(attribute: str, a: float, b: float) -> bool:
    tol = TOLERANCE.get(attribute, DEFAULT_TOLERANCE)
    biggest = max(abs(a), abs(b))
    return biggest == 0 or abs(a - b) <= tol * biggest + 1e-9


def units_compatible(req: Requirement, spec: ProductSpecification) -> bool:
    """Both sides are normalised to canonical units upstream; if both state a unit, they must match."""
    return not (req.unit and spec.unit) or req.unit.lower() == spec.unit.lower()


def describe_requirement(req: Requirement) -> str:
    value = ", ".join(req.value) if isinstance(req.value, list) else f"{req.value:g}" if isinstance(req.value, float) else str(req.value)
    return f"{req.attribute} {req.operator} {value}{' ' + req.unit if req.unit else ''}"


def evaluate(req: Requirement, spec: ProductSpecification) -> bool | None:
    """True = meets, False = fails, None = cannot tell (e.g. a non-numeric value for a numeric rule)."""
    if not units_compatible(req, spec):
        return None
    op, target = req.operator, req.value
    if op in (">=", "<="):
        if spec.value_numeric is None:
            return None
        return spec.value_numeric >= target if op == ">=" else spec.value_numeric <= target
    if op in ("==", "!="):
        if isinstance(target, (int, float)):
            if spec.value_numeric is None:
                return None
            equal = values_agree(req.attribute, spec.value_numeric, float(target))
        else:
            equal = spec.value_raw.strip().lower() == str(target).strip().lower()
        return equal if op == "==" else not equal
    if op == "contains":
        return str(target).lower() in spec.value_raw.lower()
    if op == "in":
        return spec.value_raw.strip().lower() in {str(v).strip().lower() for v in target}
    return None
