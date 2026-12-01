"""Price checks: freshness (stale or expired quotes) and outliers (likely data errors)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median

from agents.shared.schemas import SupplierQuotation


def as_utc(dt: datetime) -> datetime:
    """SQLite gives back naive datetimes; we store everything in UTC, so attach UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def stale_quotations(quotes: list[SupplierQuotation], as_of: datetime, stale_after_days: int) -> dict[str, str]:
    """Returns {quotation_id: reason} for prices that are too old or past their validity date."""
    as_of = as_utc(as_of)
    problems: dict[str, str] = {}
    for q in quotes:
        age = as_of - as_utc(q.observed_at)
        if q.valid_until and q.valid_until < as_of.date():
            problems[q.id] = f"quotation expired on {q.valid_until.isoformat()}"
        elif age > timedelta(days=stale_after_days):
            problems[q.id] = f"price observed {age.days} days ago (limit {stale_after_days})"
    return problems


def price_outliers(quotes: list[SupplierQuotation], max_ratio: float = 1.5) -> dict[str, str]:
    """Flag prices far from the others: often a unit error (per box vs per piece) or a typo."""
    prices = [q.unit_price for q in quotes]
    if len(prices) < 2:
        return {}
    mid = median(prices)
    return {
        q.id: f"price {q.unit_price:g} is far from the median {mid:g} of {len(prices)} quotes; check units/quantity"
        for q in quotes
        if q.unit_price > mid * max_ratio or q.unit_price < mid / max_ratio
    }
