"""Transparent multi-criteria scoring. Every criterion is a number from 0 to 1.

    total_score = 100 x sum(weight[c] x score[c])     for c in CRITERIA

Weights come from the user's priorities. Scores are RELATIVE to the other eligible
options (e.g. price = cheapest unit cost / this unit cost), so 1.0 means "best here".
Unknown values score 0 for that criterion and are listed as a disadvantage, so
missing information never quietly helps a product.
"""
from __future__ import annotations

from agents.shared.schemas import Priority, ProductRecord, Requirement

CRITERIA = ("price", "performance", "warranty", "delivery", "reliability")

WEIGHTS: dict[Priority, dict[str, float]] = {
    Priority.BEST_VALUE:       {"price": 0.35, "performance": 0.20, "warranty": 0.15, "delivery": 0.10, "reliability": 0.20},
    Priority.LOWEST_PRICE:     {"price": 0.60, "performance": 0.10, "warranty": 0.10, "delivery": 0.05, "reliability": 0.15},
    Priority.BEST_PERFORMANCE: {"price": 0.15, "performance": 0.50, "warranty": 0.10, "delivery": 0.05, "reliability": 0.20},
    Priority.LONGEST_WARRANTY: {"price": 0.20, "performance": 0.10, "warranty": 0.50, "delivery": 0.05, "reliability": 0.15},
    Priority.FASTEST_DELIVERY: {"price": 0.20, "performance": 0.10, "warranty": 0.05, "delivery": 0.50, "reliability": 0.15},
}


def combine_weights(priorities: list[Priority]) -> dict[str, float]:
    """First priority counts fully, the second half as much, the third a quarter. Sums to 1."""
    priorities = priorities or [Priority.BEST_VALUE]
    total = {c: 0.0 for c in CRITERIA}
    for i, p in enumerate(priorities[:3]):
        factor = 0.5 ** i
        for c in CRITERIA:
            total[c] += factor * WEIGHTS[p][c]
    s = sum(total.values())
    return {c: round(v / s, 4) for c, v in total.items()}


def price_score(unit_cost: float, cheapest: float) -> float:
    return cheapest / unit_cost if unit_cost > 0 else 0.0


def warranty_score(months: int | None, best: int | None) -> float:
    return months / best if months and best else 0.0


def delivery_score(days: int | None, fastest: int | None) -> float:
    if days is None or fastest is None:
        return 0.0
    return (fastest + 1) / (days + 1)  # +1 so "0 days" doesn't divide by zero


def conservative_value(product: ProductRecord, attribute: str, larger_is_better: bool) -> float | None:
    """When sources differ, use the LEAST favourable value (we don't reward unconfirmed claims)."""
    values = [s.value_numeric for s in product.specifications if s.name == attribute and s.value_numeric is not None]
    if not values:
        return None
    return min(values) if larger_is_better else max(values)


def performance_score(product: ProductRecord, requirements: list[Requirement]) -> float | None:
    """How far the product exceeds the numeric requirements (headroom), averaged.

    Meeting a ">= 80 W" requirement exactly scores 0; exceeding it by 50% or more scores 1.
    Returns None when there are no numeric requirements to measure against.
    """
    scores = []
    for r in requirements:
        if r.operator not in (">=", "<=") or not isinstance(r.value, (int, float)) or r.value == 0:
            continue
        v = conservative_value(product, r.attribute, larger_is_better=r.operator == ">=")
        if v is None:
            continue
        ratio = v / r.value if r.operator == ">=" else (r.value / v if v else 0.0)
        scores.append(max(0.0, min(1.0, (ratio - 1) / 0.5)))
    return sum(scores) / len(scores) if scores else None


def weighted_total(scores: dict[str, float], weights: dict[str, float]) -> float:
    return round(100 * sum(weights[c] * scores.get(c, 0.0) for c in CRITERIA), 2)
