"""Total-cost maths and the Price & Bid Comparison Agent."""
from datetime import datetime, timedelta, timezone

import pytest

from agents.bid_comparison.agent import BidComparisonAgent, latest_per_pair
from agents.bid_comparison.costing import budget_check, compute_cost
from agents.shared.schemas import ProcurementRequest, SourceEvidence, SupplierQuotation
from data_sources.base import SourceQuery
from data_sources.sample_catalog import SampleCatalogAdapter

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
EV = SourceEvidence(source_type="supplier_quotation", document_name="q.xlsx", row=5)


def quote(price=1850, product="prd_a", supplier="sup_a", days_old=1, **kw):
    return SupplierQuotation(product_id=product, supplier_id=supplier, unit_price=price,
                             observed_at=NOW - timedelta(days=days_old), evidence=EV, **kw)


FULL = dict(price_includes_tax=False, tax_rate_percent=18, discount_percent=0, delivery_charge=0)


# ------------------------------------------------------------ cost maths (checked by hand)


def test_full_breakdown_exact():
    b, _ = compute_cost(quote(1850, price_includes_tax=False, tax_rate_percent=18, discount_percent=2,
                              delivery_charge=2500), 100)
    # 185000 - 2% (3700) = 181300; GST 18% = 32634; + 2500 delivery
    assert (b.base_price, b.discount, b.tax, b.delivery_charge) == (185000, 3700, 32634, 2500)
    assert b.total_known_cost == 216434 and b.unit_cost == 2164.34
    assert b.is_complete and b.assumptions == []


def test_gst_inclusive_price_is_split_not_added():
    b, _ = compute_cost(quote(1450, price_includes_tax=True, tax_rate_percent=18, discount_percent=0, delivery_charge=0), 100)
    assert b.total_known_cost == 145000  # nothing added on top
    assert b.base_price == 122881.36 and b.tax == 22118.64


def test_gst_inclusive_without_rate():
    b, _ = compute_cost(quote(1450, price_includes_tax=True, discount_percent=0, delivery_charge=0), 10)
    assert b.tax == 0 and b.total_known_cost == 14500 and b.is_complete
    assert "rate not given" in b.assumptions[0]


def test_unclear_tax_treatment_assumes_extra_and_says_so():
    b, _ = compute_cost(quote(1000, tax_rate_percent=18, discount_percent=0, delivery_charge=0), 10)
    assert b.total_known_cost == 11800
    assert "assumed EXTRA" in b.assumptions[0]


def test_unknown_charges_are_missing_not_zero():
    b, _ = compute_cost(quote(1000, discount_percent=0), 10)
    assert b.tax is None and b.delivery_charge is None
    assert b.missing_components == ["tax", "delivery_charge"] and not b.is_complete
    assert b.total_known_cost == 10000  # only what we know; labelled incomplete


def test_no_discount_stated_is_an_assumption():
    b, _ = compute_cost(quote(1000, price_includes_tax=False, tax_rate_percent=18, delivery_charge=0), 1)
    assert b.discount == 0 and "no discount stated" in b.assumptions[0]


def test_decimal_money_rounds_correctly_where_floats_fail():
    # As a float, 1.005 is really 1.00499999999999989..., so round(1.005, 2) gives 1.0 (wrong paisa).
    assert round(1.005, 2) == 1.0
    b, _ = compute_cost(quote(1.005, price_includes_tax=True, discount_percent=0, delivery_charge=0), 1)
    assert b.total_known_cost == 1.01  # Decimal("1.005") rounded half-up: the correct answer


def test_supply_constraints_noted():
    _, notes = compute_cost(quote(1000, min_order_quantity=500, available_quantity=50, **FULL), 100)
    assert any("minimum order quantity is 500" in n for n in notes)
    assert any("only 50 of 100" in n for n in notes)


@pytest.mark.parametrize("budget,complete,expected", [
    (None, True, None), (300000, True, True), (100000, True, False), (300000, False, None), (100000, False, False),
])
def test_budget_check(budget, complete, expected):
    kw = FULL if complete else {"discount_percent": 0}
    b, _ = compute_cost(quote(1850, **kw), 100)
    assert budget_check(b, budget)[0] is expected


# ------------------------------------------------------------ the agent


def run(req, quotes, **kw):
    return BidComparisonAgent().run({"request": req, "quotations": quotes, "as_of": NOW, "stale_after_days": 30, **kw})


REQ = ProcurementRequest(product_name="fan", quantity=100, budget_per_unit=2000)


def test_latest_observation_per_supplier_only():
    old, new = quote(1700, days_old=40, **FULL), quote(1800, days_old=2, **FULL)
    current, superseded = latest_per_pair([old, new])
    assert current == [new] and superseded == [old.id]
    result = run(REQ, [old, new]).output
    assert [r.quotation_id for r in result.rows] == [new.id] and "history" in result.notes[0]


def test_ranking_complete_fresh_cheap():
    cheap_incomplete = quote(1000, product="prd_a", supplier="s1", discount_percent=0)
    cheap_stale = quote(1100, product="prd_b", supplier="s2", days_old=60, **FULL)
    fair = quote(1500, product="prd_c", supplier="s3", **FULL)
    pricey = quote(1600, product="prd_c", supplier="s4", **FULL)
    out = run(REQ, [cheap_incomplete, cheap_stale, fair, pricey]).output
    assert out.ranking == [fair.id, pricey.id, cheap_stale.id, cheap_incomplete.id]
    assert out.best_quote_per_product == {"prd_c": fair.id, "prd_b": cheap_stale.id, "prd_a": cheap_incomplete.id}
    incomplete_row = next(r for r in out.rows if r.quotation_id == cheap_incomplete.id)
    assert any("looks cheaper" in n for n in incomplete_row.notes)


def test_other_currency_not_compared():
    usd = quote(25, currency="USD", **FULL)
    result = run(REQ, [usd, quote(1500, supplier="s2", **FULL)]).output
    row = next(r for r in result.rows if r.quotation_id == usd.id)
    assert not row.comparable and row.breakdown is None and row.rank is None and "no exchange rate" in row.notes[0]


def test_only_incomplete_quotes_raise_review():
    r = run(REQ, [quote(1500, discount_percent=0)])
    assert r.output.review_reasons[0].value == "missing_mandatory_info" and r.human_reviews


def test_product_filter_and_no_quotes():
    assert run(REQ, [quote(**FULL)], product_ids=["prd_other"]).errors[0].code == "NO_QUOTATIONS"


def test_sample_catalog_sticker_price_trap():
    found = SampleCatalogAdapter().search(SourceQuery(text="industrial fan"))
    out = run(REQ, found.quotations).output
    model = {p.id: p.normalized_model for p in found.products}
    rows = {(model[r.product_id], r.unit_price): r for r in out.rows}
    # BL-EX300's sticker price (1250) is lower than BL-IF450's (1450)...
    # ...but IF450's price already includes GST, so it is actually cheaper in total.
    assert rows[("BLIF450", 1450)].rank == 1 and rows[("BLEX300", 1250)].rank == 2
    assert rows[("BLEX300", 1250)].breakdown.unit_cost == 1475
    # FAN-450E looks within a 2000 budget (1690) but isn't after GST + delivery.
    assert rows[("FAN450E", 1690)].within_budget is False
    prosite = rows[("FAN500", 1790)]
    assert prosite.price_is_stale and not prosite.breakdown.is_complete and prosite.rank == len(out.ranking)
