"""Deterministic total-cost calculation for one quotation. Pure function, no AI.

Order of operations (Indian B2B convention: GST is charged on the discounted value):
    gross      = unit price x quantity
    base       = gross, or gross / (1 + GST) when the price INCLUDES GST and the rate is known
    discount   = base x discount%                  (no discount stated -> 0, written as an assumption)
    taxable    = base - discount
    tax        = taxable x GST%                    (unknown rate -> MISSING, unless the price includes tax)
    total      = taxable + tax + delivery + other  (unknown delivery -> MISSING, never 0)

Money uses Decimal: binary floats cannot represent 0.1 exactly, and totals must be exact to the paisa.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from agents.shared.schemas import CostBreakdown, SupplierQuotation

PAISA = Decimal("0.01")


def _d(value: float | int) -> Decimal:
    return Decimal(str(value))  # str() avoids importing float noise: Decimal(0.1) != Decimal("0.1")


def _money(value: Decimal) -> float:
    return float(value.quantize(PAISA, rounding=ROUND_HALF_UP))


def compute_cost(q: SupplierQuotation, quantity: int) -> tuple[CostBreakdown, list[str]]:
    """Returns (breakdown, notes). Notes describe supply constraints, not cost assumptions."""
    assumptions: list[str] = []
    missing: list[str] = []
    notes: list[str] = []
    qty = Decimal(quantity)
    gross = _d(q.unit_price) * qty
    rate = _d(q.tax_rate_percent) / 100 if q.tax_rate_percent is not None else None

    # --- GST treatment
    if q.price_includes_tax is True:
        if rate is not None:
            base = gross / (1 + rate)
        else:
            base = gross
            assumptions.append("price stated as GST-inclusive; rate not given, so tax is not shown separately")
    else:
        base = gross
        if q.price_includes_tax is None and rate is not None:
            assumptions.append(f"quote does not say whether {q.tax_rate_percent:g}% GST is included; "
                               "assumed EXTRA (the higher, safer total)")

    # --- discount
    if q.discount_percent is None:
        discount = Decimal(0)
        assumptions.append("no discount stated; none applied")
    else:
        discount = base * _d(q.discount_percent) / 100
    taxable = base - discount

    # --- tax
    if q.price_includes_tax is True:
        tax = taxable * rate if rate is not None else Decimal(0)
    elif rate is not None:
        tax = taxable * rate
    else:
        tax = None
        missing.append("tax")

    # --- delivery & other charges
    delivery = _d(q.delivery_charge) if q.delivery_charge is not None else None
    if delivery is None:
        missing.append("delivery_charge")
    other = _d(q.other_charges) if q.other_charges is not None else None

    total = taxable + (tax or 0) + (delivery or 0) + (other or 0)

    # --- supply constraints (don't change the maths, but matter for the decision)
    if q.min_order_quantity and q.min_order_quantity > quantity:
        notes.append(f"minimum order quantity is {q.min_order_quantity}; you need {quantity}")
    if q.available_quantity is not None and q.available_quantity < quantity:
        notes.append(f"supplier offered only {q.available_quantity} of {quantity} units")

    breakdown = CostBreakdown(
        quantity=quantity, currency=q.currency, base_price=_money(base), discount=_money(discount),
        tax=_money(tax) if tax is not None else None,
        delivery_charge=_money(delivery) if delivery is not None else None,
        other_charges=_money(other) if other is not None else None,
        total_known_cost=_money(total), unit_cost=_money(total / qty),
        missing_components=missing, assumptions=assumptions,
    )
    return breakdown, notes


def budget_check(breakdown: CostBreakdown, total_budget: float | None) -> tuple[bool | None, str | None]:
    """True = fits, False = over, None = can't tell (no budget, or incomplete but under so far)."""
    if total_budget is None:
        return None, None
    if breakdown.total_known_cost > total_budget:
        over = breakdown.total_known_cost - total_budget
        return False, f"over budget by {over:,.2f} {breakdown.currency}" + (
            " even before unknown charges" if not breakdown.is_complete else "")
    if not breakdown.is_complete:
        return None, f"known cost is within budget, but {breakdown.missing_components} are unknown"
    return True, None
