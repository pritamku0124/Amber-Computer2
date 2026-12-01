"""Deterministic (rule-based) specification extraction.

Input: lines of text (from a web page, PDF page or spreadsheet row).
Output: ExtractedSpec objects with the value AS WRITTEN plus a normalised number
and unit, and the line it came from (so evidence can quote it).

Why rules and not an LLM here? Rules are free, instant, repeatable and testable.
An optional LLM pass (later phase) can fill gaps, but its output will be
cross-checked against these rules, never trusted blindly.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

# A number such as 75, 0.09, 1,850 or 1,85,000.50 (Indian grouping).
NUM = r"(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"


def to_float(text: str) -> float:
    return float(text.replace(",", "").replace(" ", ""))


@dataclass(frozen=True)
class ExtractedSpec:
    name: str
    value_raw: str
    value_numeric: float | None
    unit: str | None
    line_index: int
    line: str


# A parser takes the value text and returns (numeric, unit) or None if it can't parse.
Parser = Callable[[str], "tuple[float | None, str | None] | None"]


def unit_parser(canonical_unit: str, units: list[tuple[str, float]]) -> Parser:
    """Build a parser for `<number> <unit>` with conversion factors to one canonical unit.

    `units` is checked in order, so put longer units first (kW before W, kg before g).
    """
    compiled = [(re.compile(NUM + r"\s*(?:" + u + r")", re.I), f) for u, f in units]

    def parse(text: str):
        for pattern, factor in compiled:
            m = pattern.search(text)
            if m:
                return round(to_float(m.group(1)) * factor, 4), canonical_unit
        return None

    return parse


def text_parser(max_len: int = 100) -> Parser:
    def parse(text: str):
        value = text.strip(" :-|\t")
        return (None, None) if 0 < len(value) <= max_len else None

    return parse


def _ip_parser(text: str):
    m = re.search(r"\bIP\s?(\d{2})\b", text, re.I)
    return (float(m.group(1)), "IP") if m else None


# After a currency sign, thousands may also be separated by spaces: "₹ 4 849.00" (common on Indian shops).
MONEY_NUM = r"(\d{1,3}(?:[ ,]\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"


def _price_parser(text: str):
    m = re.search(r"(?:₹|rs\.?|inr)\s*" + MONEY_NUM, text, re.I) or re.search(NUM + r"\s*(?:inr|/-)", text, re.I)
    return (to_float(m.group(1)), "INR") if m else None


@dataclass(frozen=True)
class AttributeRule:
    name: str
    labels: tuple[str, ...]
    parse: Parser
    keep_raw_value_only: bool = False  # text attributes like model number


RULES: list[AttributeRule] = [
    AttributeRule("model_number", ("model number", "model no", "model name", "model code", "product code",
                                   "item code", "part number", "part no", "sku", "model"), text_parser(), True),
    AttributeRule("brand", ("manufacturer", "brand"), text_parser(), True),
    AttributeRule("seller", ("sold by", "seller name", "seller"), text_parser(), True),
    AttributeRule(
        "power",
        ("rated power", "power consumption", "input power", "wattage", "power"),
        unit_parser("W", [(r"kw\b", 1000.0), (r"w(?:atts?)?\b", 1.0)]),
    ),
    AttributeRule("voltage", ("rated voltage", "operating voltage", "voltage"), unit_parser("V", [(r"v(?:olts?)?\b", 1.0)])),
    AttributeRule("frequency", ("frequency",), unit_parser("Hz", [(r"hz\b", 1.0)])),
    AttributeRule("speed", ("rated speed", "speed", "rpm"), unit_parser("rpm", [(r"rpm\b", 1.0)])),
    AttributeRule(
        "sweep_size",
        ("sweep size", "blade sweep", "sweep", "blade size", "blade diameter"),
        unit_parser("mm", [(r"mm\b", 1.0), (r"cm\b", 10.0), (r"(?:inch(?:es)?\b|in\b|\")", 25.4)]),
    ),
    AttributeRule(
        "air_delivery",
        ("air delivery", "air flow", "airflow"),
        unit_parser(
            "CMM",
            [
                (r"(?:cmm|m3/min|m³/min)", 1.0),
                (r"(?:m3/h(?:r)?|m³/h(?:r)?|cmh)\b", 1 / 60),
                (r"cfm\b", 0.0283168),
            ],
        ),
    ),
    AttributeRule(
        "energy_star_rating",
        ("energy star rating", "bee star rating", "star rating", "energy rating", "bee rating"),
        unit_parser("star", [(r"-?\s*stars?\b", 1.0), (r"", 1.0)]),
    ),
    AttributeRule(
        "warranty_months",
        ("warranty period", "product warranty", "warranty"),
        unit_parser("months", [(r"y(?:ea)?rs?\b", 12.0), (r"months?\b", 1.0)]),
    ),
    AttributeRule("weight", ("net weight", "weight"), unit_parser("kg", [(r"kgs?\b", 1.0), (r"g(?:rams?)?\b", 0.001)])),
    AttributeRule("ip_rating", ("ip rating", "ingress protection", "protection class"), _ip_parser),
    AttributeRule("price", ("unit price", "unit rate", "basic rate", "special price", "sale price", "offer price", "deal price",
                                    "our price", "selling price", "mrp", "price", "rate"), _price_parser),
]


def _label_regex(labels: Iterable[str]) -> re.Pattern:
    alternatives = "|".join(re.escape(l) for l in sorted(labels, key=len, reverse=True))
    # "<label> (optional note) <separator> <value>"
    return re.compile(r"^\s*(?:" + alternatives + r")\b\s*(?:\([^)]*\))?\s*[:\-–|=]?\s*(.+)$", re.I)


_LABEL_PATTERNS = [(rule, _label_regex(rule.labels)) for rule in RULES]

# Phrases found anywhere in running text ("5 Star rated", "3 years warranty").
_FREE_TEXT = [
    ("energy_star_rating", re.compile(r"\b([1-5])\s*-?\s*star\b", re.I), lambda m: (float(m.group(1)), "star")),
    (
        "warranty_months",
        re.compile(r"\b(\d{1,2})\s*(years?|yrs?|months?)\s+(?:of\s+)?(?:\w+\s+)?warranty\b", re.I),
        lambda m: (float(m.group(1)) * (1 if m.group(2).lower().startswith("m") else 12), "months"),
    ),
]


ALL_LABELS = {label for rule in RULES for label in rule.labels}


def _is_label_only(line: str) -> bool:
    return line.strip().rstrip(":").strip().lower() in ALL_LABELS


def pair_label_lines(lines: list[str]) -> list[tuple[int, str]]:
    """Many spec tables put the label and the value on separate lines ("Power Consumption" / "350 W").
    Join such pairs into "Label: value", keeping the LABEL's line index for evidence."""
    out: list[tuple[int, str]] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        if _is_label_only(line) and nxt and len(nxt) <= 120 and not _is_label_only(nxt):
            out.append((i, f"{line.strip().rstrip(':')}: {nxt.strip()}"))
            i += 2
            continue
        out.append((i, line))
        i += 1
    return out


_ENERGY_CONTEXT = re.compile(r"\b(bee|energy|star[\s-]*rat(ed|ing))\b", re.I)


def _is_energy_star_context(line: str) -> bool:
    """A free-text "N star" counts as an ENERGY rating only when the line talks about energy/BEE ratings,
    and never when it lists several star counts (review widgets, rating filters)."""
    return bool(_ENERGY_CONTEXT.search(line)) and len(re.findall(r"\b[1-5]\s*-?\s*stars?\b", line, re.I)) == 1


def extract_specs(lines: list[str]) -> list[ExtractedSpec]:
    """Extract every recognisable attribute from the lines, keeping line references."""
    found: list[ExtractedSpec] = []
    seen: set[tuple] = set()

    def add(name, raw, numeric, unit, idx, line):
        key = (name, numeric if numeric is not None else raw.lower(), idx)
        if key not in seen:
            seen.add(key)
            found.append(ExtractedSpec(name, raw.strip()[:500], numeric, unit, idx, line.strip()))

    for idx, line in pair_label_lines(lines):
        if not line or len(line) > 2000:
            continue
        matched_names: set[str] = set()
        for rule, pattern in _LABEL_PATTERNS:
            m = pattern.match(line)
            if not m:
                continue
            value_text = m.group(1)
            parsed = rule.parse(value_text)
            if parsed is None:
                continue  # e.g. "Power factor: 0.9" has no W unit, so it isn't power
            numeric, unit = parsed
            add(rule.name, value_text.strip(" :-|\t"), numeric, unit, idx, line)
            matched_names.add(rule.name)
            break  # one labelled attribute per line
        for name, pattern, convert in _FREE_TEXT:
            if name in matched_names:
                continue
            if name == "energy_star_rating" and not _is_energy_star_context(line):
                continue  # e.g. a customer-review widget: "1 star 2 stars 3 stars 4 stars 5 stars"
            m = pattern.search(line)
            if m:
                numeric, unit = convert(m)
                add(name, m.group(0), numeric, unit, idx, line)
    return found
