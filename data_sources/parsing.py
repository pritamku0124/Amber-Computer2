"""Small, strict parsers for values found in spreadsheets and quotations.

Convention: return None for "unknown", never invent a 0.
A value is 0 only when the source explicitly says so ("Free", "Included", "Nil").
"""
from __future__ import annotations

import re
from datetime import date, datetime

from document_processing.extraction.spec_extractor import NUM, to_float

EXPLICIT_ZERO = {"free", "included", "inclusive", "nil", "none", "0", "no charge", "free delivery"}
UNKNOWN = {"", "-", "na", "n/a", "extra", "as applicable", "as actual", "as actuals", "tbd", "to be confirmed"}


def _clean(value) -> str:
    return str(value).strip().lower() if value is not None else ""


def parse_amount(value) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    text = _clean(value)
    if text in UNKNOWN:
        return None
    if text in EXPLICIT_ZERO:
        return 0.0
    m = re.search(NUM, text)
    return to_float(m.group(1)) if m else None


def parse_percent(value) -> float | None:
    if isinstance(value, (int, float)):
        # Excel stores 18% as 0.18
        return float(value) * 100 if 0 < value < 1 else float(value)
    text = _clean(value)
    if text in UNKNOWN:
        return None
    if text in EXPLICIT_ZERO:
        return 0.0
    m = re.search(NUM, text)
    return to_float(m.group(1)) if m else None


def parse_days(value) -> int | None:
    """'10 days' -> 10, '2 weeks' -> 14, '7-10 days' -> 10 (take the worst case)."""
    if isinstance(value, (int, float)):
        return int(value)
    text = _clean(value)
    if text in UNKNOWN:
        return None
    numbers = [to_float(n) for n in re.findall(NUM, text)]
    if not numbers:
        return None
    worst = max(numbers)
    if "week" in text:
        worst *= 7
    elif "month" in text:
        worst *= 30
    return int(worst)


def parse_months(value) -> int | None:
    """Warranty: '3 years' -> 36, '18 months' -> 18, bare number = years if <= 10 else months."""
    if isinstance(value, (int, float)):
        return int(value * 12) if value <= 10 else int(value)
    text = _clean(value)
    if text in UNKNOWN or text in EXPLICIT_ZERO - {"0"}:
        return None
    m = re.search(NUM, text)
    if not m:
        return None
    n = to_float(m.group(1))
    if "month" in text:
        return int(n)
    if "year" in text or "yr" in text:
        return int(n * 12)
    return int(n * 12) if n <= 10 else int(n)


def parse_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None  # Indian format dd/mm is assumed; ambiguous/other formats -> unknown


def normalize_header(header) -> str:
    return re.sub(r"[^a-z0-9%]+", " ", str(header or "").lower()).strip()


def map_headers(row: dict, aliases: dict[str, list[str]]) -> tuple[dict, dict]:
    """Split a row into (known canonical fields, other columns).

    aliases = {"unit_price": ["rate", "unit rate", "price"], ...}
    """
    lookup = {normalize_header(a): canon for canon, names in aliases.items() for a in [canon, *names]}
    known, other = {}, {}
    for header, value in row.items():
        canon = lookup.get(normalize_header(header))
        if canon and canon not in known:
            known[canon] = value
        elif value not in (None, ""):
            other[str(header)] = value
    return known, other
