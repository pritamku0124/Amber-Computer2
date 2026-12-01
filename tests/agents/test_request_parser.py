"""Free text -> ProcurementRequest, with and without a (fake) LLM."""
from datetime import date

import pytest

from agents.product_discovery.request_parser import LLMRequestDraft, parse_request
from agents.shared.llm import LLMError, strict_json_schema

TODAY = date(2026, 12, 1)
BRIEF = ("I need 100 industrial fans with a minimum 5-star energy rating, at least 3 years of warranty "
         "and a budget of ₹2,000 per unit.")


def reqs(parsed):
    return {(r.attribute, r.operator, r.value) for r in parsed.request.requirements}


def test_brief_example():
    p = parse_request(BRIEF, today=TODAY)
    r = p.request
    assert (r.product_name, r.quantity, r.budget_per_unit, r.min_warranty_months) == ("industrial fans", 100, 2000, 36)
    assert reqs(p) == {("energy_star_rating", ">=", 5), ("warranty_months", ">=", 36)}
    assert p.method == "rules" and p.confidence == 1.0
    assert r.raw_text == BRIEF  # original text preserved


def test_total_budget_in_lakh_deadline_location_priority():
    p = parse_request("Need 50 nos. of exhaust fans, at least 80 W, total budget Rs 1.5 lakh, delivered to "
                      "Pune site within 30 days. Cheapest option preferred.", today=TODAY)
    r = p.request
    assert (r.product_name, r.quantity, r.total_budget, r.budget_per_unit) == ("exhaust fans", 50, 150000, None)
    assert r.effective_unit_budget == 3000
    assert r.delivery_deadline == date(2026, 12, 31) and r.delivery_location == "Pune"
    assert ("power", ">=", 80) in reqs(p)
    assert [x.value for x in r.priorities] == ["lowest_price"]


@pytest.mark.parametrize("text,expected", [
    ("2,000 LED flood lights by 15 January 2027", date(2027, 1, 15)),
    ("20 water pumps by 31/03/2027", date(2027, 3, 31)),
    ("10 fans within 2 weeks", date(2026, 12, 15)),
])
def test_deadlines(text, expected):
    assert parse_request(text, today=TODAY).request.delivery_deadline == expected


def test_maximum_constraint_and_unit_conversion():
    p = parse_request("Supply 30 ceiling fans, max 0.075 kW power and sweep at least 48 inch", today=TODAY)
    assert ("power", "<=", 75) in reqs(p)
    assert ("sweep_size", ">=", 1219.2) in reqs(p)


def test_prices_and_ratings_are_not_mistaken_for_quantity():
    p = parse_request("Budget ₹2000 each, 5 star rated, we need 40 exhaust fans", today=TODAY)
    assert p.request.quantity == 40 and p.request.product_name == "exhaust fans"


def test_vague_request_is_not_guessed():
    p = parse_request("We need some fans with good warranty", today=TODAY)
    assert p.request is None
    assert set(p.missing_fields) == {"product_name", "quantity"}


def test_contradictory_budget_is_reported_not_crashed():
    p = parse_request("100 fans at ₹2,000 per unit, total budget ₹50,000", today=TODAY)
    assert p.request is None and any("disagree" in n for n in p.notes)


# ------------------------------------------------------------ with a fake LLM


class FakeLLM:
    name, model = "fake", "fake-1"

    def __init__(self, draft=None, error=None):
        self.draft, self.error, self.calls = draft, error, 0

    def extract(self, instruction, text, schema):
        self.calls += 1
        if self.error:
            raise self.error
        return self.draft


def draft(**kw):
    base = dict(product_name=None, quantity=None, budget_per_unit=None, total_budget=None, min_warranty_months=None,
                min_energy_star_rating=None, delivery_deadline=None, delivery_location=None)
    return LLMRequestDraft(**{**base, **kw})


def test_llm_fills_only_gaps_and_is_labelled():
    text = "Kindly arrange a hundred and twenty pedestal fans; quantity 120; warranty three years (36 months)"
    llm = FakeLLM(draft(product_name="pedestal fans", quantity=120, min_warranty_months=36))
    p = parse_request(text, llm=llm, today=TODAY)
    assert p.request.product_name == "pedestal fans" and p.request.quantity == 120
    assert p.method == "rules+llm" and "product_name" in p.llm_fields
    assert p.confidence < 1.0  # LLM-filled fields are trusted slightly less


def test_llm_hallucinated_numbers_are_discarded():
    text = "Please supply pedestal fans for the new warehouse"
    llm = FakeLLM(draft(product_name="pedestal fans", quantity=250, budget_per_unit=1999))
    p = parse_request(text, llm=llm, today=TODAY)
    assert p.request is None and "quantity" in p.missing_fields
    assert any("250" in n and "discarded" in n for n in p.notes)


def test_llm_not_called_when_rules_found_everything():
    llm = FakeLLM(draft())
    parse_request(BRIEF, llm=llm, today=TODAY)
    assert llm.calls == 0


def test_llm_failure_falls_back_to_rules():
    llm = FakeLLM(error=LLMError("LLM_UNREACHABLE", "down", retryable=True))
    p = parse_request("100 industrial fans", llm=llm, today=TODAY)
    assert p.request.quantity == 100 and any("LLM_UNREACHABLE" in n for n in p.notes)


def test_llm_schema_is_strict():
    schema = strict_json_schema(LLMRequestDraft)
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
