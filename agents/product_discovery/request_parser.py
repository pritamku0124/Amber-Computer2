"""Turn a free-text purchasing need into a validated ProcurementRequest.

"I need 100 industrial fans with a minimum 5-star energy rating, at least 3 years
 of warranty and a budget of ₹2,000 per unit."
  -> ProcurementRequest(product_name="industrial fans", quantity=100,
                        budget_per_unit=2000, min_warranty_months=36,
                        requirements=[energy_star_rating >= 5, warranty_months >= 36])

Strategy:
1. Deterministic rules first: free, instant, testable, explainable.
2. If an LLM is configured, it fills ONLY the fields the rules missed.
3. Every number the LLM returns must literally appear in the text, otherwise
   it is dropped (a cheap but effective hallucination guard).
4. If product or quantity is still missing, we return what we have plus a list
   of missing fields, and ask the user. We never guess.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from pydantic import BaseModel, Field, ValidationError

from agents.shared.llm import LLMClient, LLMError
from agents.shared.schemas import Priority, ProcurementRequest, Requirement
from agents.shared.schemas.common import StrictModel
from document_processing.extraction.spec_extractor import NUM, to_float

STOP_WORDS = r"(?:with|having|that|which|for|at|under|within|by|and|of\s+(?:at\s+least|minimum)|budget|costing|rated|to\s+be|delivered|before|,|\.|;|$)"
QTY_UNITS = r"(?:nos?\.?|numbers?|units?|pcs\.?|pieces?|sets?|qty)"
MULTIPLIER = {"k": 1e3, "thousand": 1e3, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "crore": 1e7, "crores": 1e7, "cr": 1e7}
MONEY = r"(?:₹|rs\.?|inr)\s*" + NUM + r"\s*(k|thousand|lakhs?|lacs?|crores?|cr)?\b"
PER_UNIT = r"\s*(?:/-)?\s*(?:per|/|a|each)\s*(?:unit|piece|pc|no|item|each|fan|[a-z]+)?\b|\s*each\b"

# numeric constraints like "at least 80 W" -> (attribute, unit regex, factor)
CONSTRAINT_UNITS = [
    ("power", r"kw\b", 1000.0, "W"), ("power", r"w(?:atts?)?\b", 1.0, "W"),
    ("speed", r"rpm\b", 1.0, "rpm"),
    ("sweep_size", r"mm\b", 1.0, "mm"), ("sweep_size", r"(?:inch(?:es)?|\")", 25.4, "mm"),
    ("air_delivery", r"(?:cmm|m3/min|m³/min)", 1.0, "CMM"), ("air_delivery", r"(?:m3/h|m³/h|cmh)\b", 1 / 60, "CMM"),
    ("weight", r"kgs?\b", 1.0, "kg"),
]
MIN_WORDS = r"(?:at\s+least|minimum(?:\s+of)?|min\.?|not\s+less\s+than|more\s+than|above|over|>=|≥)"
MAX_WORDS = r"(?:at\s+most|maximum(?:\s+of)?|max\.?|not\s+more\s+than|less\s+than|below|under|up\s+to|<=|≤)"
PRIORITY_WORDS = [
    (Priority.LOWEST_PRICE, r"\b(?:cheapest|lowest\s+(?:price|cost)|least\s+expensive|minimi[sz]e\s+cost)\b"),
    (Priority.FASTEST_DELIVERY, r"\b(?:fastest|quickest|urgent(?:ly)?|asap|as\s+soon\s+as\s+possible|quick\s+delivery)\b"),
    (Priority.LONGEST_WARRANTY, r"\b(?:longest|best|maximum)\s+warranty\b"),
    (Priority.BEST_PERFORMANCE, r"\b(?:best|highest|top)\s+(?:performance|quality|efficiency)|most\s+efficient\b"),
    (Priority.BEST_VALUE, r"\b(?:best\s+value|value\s+for\s+money)\b"),
]


class ParsedRequest(StrictModel):
    request: ProcurementRequest | None
    method: str  # "rules" | "rules+llm"
    missing_fields: list[str] = Field(default_factory=list)
    llm_fields: list[str] = Field(default_factory=list)  # fields filled by the LLM
    notes: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)


class LLMRequestDraft(BaseModel):
    """What we ask the LLM for. Everything nullable: null = not stated."""

    product_name: str | None
    quantity: int | None
    budget_per_unit: float | None
    total_budget: float | None
    min_warranty_months: int | None
    min_energy_star_rating: int | None
    delivery_deadline: str | None = Field(description="ISO date YYYY-MM-DD if an absolute date is stated")
    delivery_location: str | None


def _money(m: re.Match) -> float:
    value = to_float(m.group(1))
    return value * MULTIPLIER.get((m.group(2) or "").lower(), 1)


def _parse_date(text: str) -> date | None:
    text = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", text.strip().rstrip("."))
    for fmt in ("%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.replace(",", ""), fmt).date()
        except ValueError:
            continue
    return None


def parse_with_rules(text: str, today: date) -> tuple[dict, list[Requirement], list[str]]:
    """Return (fields, requirements, notes)."""
    t = " ".join(text.split())
    low = t.lower()
    fields: dict = {}
    reqs: list[Requirement] = []
    notes: list[str] = []

    # --- quantity + product name: "100 industrial fans", "50 nos. of exhaust fans"
    for m in re.finditer(r"(?<![₹\d.,])\b(\d{1,3}(?:,\d{2,3})+|\d+)\s+(?:" + QTY_UNITS + r"\s+(?:of\s+)?)?([a-z][a-z0-9\- ]{2,80}?)\s*(?=" + STOP_WORDS + ")", low):
        noun = m.group(2).strip()
        if re.match(r"(?:star|years?|months?|days?|weeks?|w|kw|watts?|mm|rpm|%|percent|kg|inch)\b", noun):
            continue
        before = low[max(0, m.start() - 8):m.start()]
        if re.search(r"(₹|rs\.?|inr)\s*$", before):
            continue
        fields["quantity"] = int(to_float(m.group(1)))
        fields["product_name"] = re.sub(r"^(?:numbers?|units?|of)\s+", "", noun)
        break

    # --- budget
    per_unit = re.search(MONEY + r"(?=" + PER_UNIT + ")", low)
    if per_unit:
        fields["budget_per_unit"] = _money(per_unit)
    total = re.search(r"(?:total\s+budget|overall\s+budget|budget\s+(?:of|is)?\s*(?:total)?)\s*(?:of|is|:)?\s*" + MONEY, low)
    if total and not (per_unit and total.start(1) == per_unit.start(1)):
        fields["total_budget"] = _money(total)
    if "budget_per_unit" not in fields and "total_budget" not in fields:
        notes.append("no budget stated")

    # --- energy star rating
    star = re.search(r"(?:(?:" + MIN_WORDS + r")\s*(?:an?\s+)?)?([1-5])\s*-?\s*star", low)
    if star:
        reqs.append(Requirement(attribute="energy_star_rating", operator=">=", value=float(star.group(1)),
                                unit="star", description=f"at least {star.group(1)}-star energy rating"))

    # --- warranty
    w = re.search(r"(\d{1,2})\s*(years?|yrs?|months?)\s*(?:of\s+)?(?:\w+\s+)?warranty", low) or re.search(
        r"warranty\s*(?:of|:)?\s*(?:" + MIN_WORDS + r"\s*)?(\d{1,2})\s*(years?|yrs?|months?)", low)
    if w:
        months = int(w.group(1)) * (1 if w.group(2).startswith("m") else 12)
        fields["min_warranty_months"] = months
        reqs.append(Requirement(attribute="warranty_months", operator=">=", value=float(months), unit="months",
                                description=f"warranty of at least {months} months"))

    # --- numeric technical constraints ("at least 80 W", "max 1400 rpm")
    for words, op in ((MIN_WORDS, ">="), (MAX_WORDS, "<=")):
        for attr, unit_re, factor, unit in CONSTRAINT_UNITS:
            for m in re.finditer(words + r"\s*" + NUM + r"\s*" + unit_re, low):
                value = round(to_float(m.group(1)) * factor, 4)
                if not any(r.attribute == attr and r.operator == op for r in reqs):
                    reqs.append(Requirement(attribute=attr, operator=op, value=value, unit=unit, description=m.group(0)))

    # --- delivery deadline
    within = re.search(r"within\s+(\d{1,3})\s*(days?|weeks?|months?)", low)
    if within:
        n = int(within.group(1))
        days = n * (7 if within.group(2).startswith("w") else 30 if within.group(2).startswith("m") else 1)
        fields["delivery_deadline"] = today + timedelta(days=days)
        notes.append(f"deadline computed as {days} days from {today.isoformat()}")
    else:
        by = re.search(r"\b(?:by|before|no\s+later\s+than)\s+(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9},?\s+\d{4}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{1,2}[/-]\d{1,2}[/-]\d{4}|\d{4}-\d{2}-\d{2})", t, re.I)
        if by:
            parsed = _parse_date(by.group(1))
            if parsed:
                fields["delivery_deadline"] = parsed
            else:
                notes.append(f"could not read date {by.group(1)!r}")

    # --- delivery location ("delivered to our Pune site", "delivery at Bengaluru")
    loc = re.search(r"deliver(?:ed|y)?\s+(?:to|at)\s+(?:our\s+|the\s+)?([A-Z][\w .\-]{1,60}?)(?=\s+(?:by|within|before|site)\b|[.,;]|$)", t)
    if loc:
        fields["delivery_location"] = loc.group(1).strip()

    # --- priorities, in the order they appear
    found = sorted(((m.start(), p) for p, rx in PRIORITY_WORDS for m in [re.search(rx, low)] if m), key=lambda x: x[0])
    priorities: list[Priority] = []
    for _, p in found:
        if p not in priorities:
            priorities.append(p)
    if priorities:
        fields["priorities"] = priorities
    return fields, reqs, notes


def _appears_in(value: float | int, text: str) -> bool:
    """Does this number literally appear in the text? (commas ignored)"""
    digits = re.sub(r"(?<=\d),(?=\d)", "", text)
    v = float(value)
    candidates = {f"{v:g}", str(int(v)) if v.is_integer() else f"{v}"}
    if v.is_integer() and v % 12 == 0:
        candidates.add(str(int(v // 12)))  # 36 months may be written as "3 years"
    return any(re.search(rf"(?<![\d.]){re.escape(c)}(?![\d])", digits) for c in candidates)


def parse_request(text: str, *, llm: LLMClient | None = None, today: date | None = None) -> ParsedRequest:
    today = today or date.today()
    if not text or len(text.strip()) < 5:
        return ParsedRequest(request=None, method="rules", missing_fields=["product_name", "quantity"],
                             notes=["request text is empty"], confidence=0.0)
    text = text.strip()[:5000]
    fields, reqs, notes = parse_with_rules(text, today)
    method, llm_fields = "rules", []

    gaps = [f for f in ("product_name", "quantity", "budget_per_unit", "min_warranty_months") if f not in fields]
    if llm and gaps:
        try:
            draft = llm.extract("Extract the procurement request fields.", text, LLMRequestDraft)
            method = "rules+llm"
            for name in ("product_name", "quantity", "budget_per_unit", "total_budget", "min_warranty_months", "delivery_location"):
                value = getattr(draft, name)
                if value is None or name in fields:
                    continue
                if isinstance(value, (int, float)) and not _appears_in(value, text):
                    notes.append(f"LLM value for {name} ({value}) not found in the text; discarded")
                    continue
                if isinstance(value, str) and value.lower() not in text.lower():
                    notes.append(f"LLM value for {name} ({value!r}) not found in the text; discarded")
                    continue
                fields[name] = value
                llm_fields.append(name)
            if draft.min_energy_star_rating and not any(r.attribute == "energy_star_rating" for r in reqs):
                if _appears_in(draft.min_energy_star_rating, text):
                    reqs.append(Requirement(attribute="energy_star_rating", operator=">=",
                                            value=float(draft.min_energy_star_rating), unit="star"))
                    llm_fields.append("energy_star_rating")
            if draft.delivery_deadline and "delivery_deadline" not in fields:
                try:
                    fields["delivery_deadline"] = date.fromisoformat(draft.delivery_deadline)
                    llm_fields.append("delivery_deadline")
                except ValueError:
                    notes.append("LLM returned an invalid deadline; discarded")
            if "min_warranty_months" in llm_fields and not any(r.attribute == "warranty_months" for r in reqs):
                reqs.append(Requirement(attribute="warranty_months", operator=">=",
                                        value=float(fields["min_warranty_months"]), unit="months"))
        except LLMError as exc:
            notes.append(f"LLM unavailable ({exc.code}); used rules only")

    missing = [f for f in ("product_name", "quantity") if f not in fields]
    if missing:
        return ParsedRequest(request=None, method=method, missing_fields=missing, llm_fields=llm_fields,
                             notes=notes + ["please state the product and quantity"], confidence=0.0)
    try:
        request = ProcurementRequest(requirements=reqs, raw_text=text, **fields)
    except ValidationError as exc:
        return ParsedRequest(request=None, method=method, missing_fields=[], llm_fields=llm_fields,
                             notes=notes + [f"invalid request: {exc.errors()[0]['msg']}"], confidence=0.0)

    # Confidence: rule-extracted core fields are trusted most; LLM-filled ones less.
    core = ["product_name", "quantity", "budget", "warranty"]
    have = {"product_name": True, "quantity": True,
            "budget": request.effective_unit_budget is not None,
            "warranty": request.min_warranty_months is not None}
    score = sum(0.9 if (k in llm_fields or (k == "budget" and "budget_per_unit" in llm_fields)) else 1.0
                for k in core if have[k]) / len(core)
    return ParsedRequest(request=request, method=method, missing_fields=[], llm_fields=llm_fields,
                         notes=notes, confidence=round(score, 3))
