"""Verification services and the Product Verification Agent."""
from datetime import date, datetime, timedelta, timezone

import pytest

from agents.product_verification.agent import ProductVerificationAgent
from agents.shared.schemas import (
    ProcurementRequest,
    ProductRecord,
    ProductSpecification,
    Requirement,
    SourceEvidence,
    SupplierQuotation,
)
from data_sources.sample_catalog import SampleCatalogAdapter
from data_sources.base import SourceQuery
from verification.conflict_detection.detector import detect_conflicts
from verification.identity_matching.matcher import domain_matches_company, models_are_variants
from verification.source_validation.prices import price_outliers, stale_quotations

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
SHOP = "https://shop.example/fan"
MAKER_DS = "https://ventrix.example/ds.pdf"


def ev(t="manufacturer_datasheet", url=MAKER_DS, **kw):
    return SourceEvidence(source_type=t, url=url, **kw)


def spec(name, raw, num, t="manufacturer_datasheet", url=MAKER_DS, **kw):
    return ProductSpecification(name=name, value_raw=raw, value_numeric=num, evidence=ev(t, url, **kw))


def product(specs, sources=None, maker="Ventrix", model="FAN-500"):
    return ProductRecord(manufacturer_name=maker, model_number=model, product_name=f"{maker} {model}",
                         specifications=specs, sources=sources if sources is not None else [ev()])


def quote(pid, price=1850, days_old=1, **kw):
    return SupplierQuotation(product_id=pid, supplier_id="sup_x", unit_price=price,
                             observed_at=NOW - timedelta(days=days_old), evidence=ev("supplier_website", SHOP), **kw)


# ------------------------------------------------------------ conflict detection


def test_brief_example_conflict_is_flagged_not_resolved():
    p = product([spec("power", "75 W", 75, "supplier_website", SHOP), spec("power", "90 W", 90, page=2)])
    [c] = detect_conflicts(p)
    assert c.attribute == "power" and c.severity.value == "high"  # 75 vs 90 = 17% apart
    assert {s.value_numeric for s in c.values} == {75, 90}
    assert "not applied automatically" in c.note and "manufacturer_datasheet" in c.note


def test_conflict_that_decides_compliance_is_critical():
    p = product([spec("power", "75 W", 75, "supplier_website", SHOP), spec("power", "90 W", 90)])
    [c] = detect_conflicts(p, [Requirement(attribute="power", operator=">=", value=80)])
    assert c.severity.value == "critical"


def test_values_within_tolerance_do_not_conflict():
    p = product([spec("power", "90 W", 90), spec("power", "0.0905 kW", 90.5, "gem", "https://gem.example/x")])
    assert detect_conflicts(p) == []


def test_small_difference_is_medium_and_ratings_must_match_exactly():
    p = product([spec("power", "90 W", 90), spec("power", "94 W", 94, "gem", "https://gem.example/x"),
                 spec("energy_star_rating", "5 Star", 5), spec("energy_star_rating", "4 Star", 4, "gem", "https://gem.example/x")])
    sev = {c.attribute: c.severity.value for c in detect_conflicts(p)}
    assert sev == {"power": "medium", "energy_star_rating": "high"}


def test_text_conflict_is_low():
    p = product([spec("ip_rating", "IP55", None), spec("ip_rating", "IP44", None, "gem", "https://gem.example/x")])
    assert detect_conflicts(p)[0].severity.value == "low"


# ------------------------------------------------------------ prices, variants, domains


def test_stale_and_expired_quotes():
    fresh, old = quote("p", days_old=3), quote("p", days_old=77)
    expired = quote("p", days_old=2, valid_until=date(2026, 11, 30))
    problems = stale_quotations([fresh, old, expired], NOW, 30)
    assert set(problems) == {old.id, expired.id}
    assert "77 days" in problems[old.id] and "expired" in problems[expired.id]


def test_naive_database_timestamps_are_treated_as_utc():
    q = quote("p", days_old=40).model_copy(update={"observed_at": (NOW - timedelta(days=40)).replace(tzinfo=None)})
    assert q.id in stale_quotations([q], NOW, 30)


def test_price_outlier():
    qs = [quote("p", 1850), quote("p", 1790), quote("p", 185)]  # 185: probably a typo or per-part price
    assert set(price_outliers(qs)) == {qs[2].id}


@pytest.mark.parametrize("a,b,expected", [("FAN-450", "FAN-450E", True), ("KX600", "KX-600-HD", True),
                                          ("FAN-500", "FAN-500", False), ("FAN-500", "FAN-450", False), ("AB", "ABC", False)])
def test_variants(a, b, expected):
    assert models_are_variants(a, b) is expected


def test_domain_matching():
    assert domain_matches_company("www.ventrix.com", "Ventrix Industries Pvt Ltd")
    assert not domain_matches_company("cheap-fans-deals.example", "Ventrix Industries")


# ------------------------------------------------------------ the agent


def run(products, quotes=(), request=None):
    return ProductVerificationAgent().run({"products": products, "quotations": list(quotes), "request": request,
                                           "as_of": NOW, "stale_after_days": 30})


def test_clean_product_is_verified():
    p = product([spec("power", "90 W", 90)], sources=[ev("manufacturer_website", "https://www.ventrix.example/fan-500")])
    r = run([p], [quote(p.id)]).output.results[0]
    assert r.identity_verified and r.manufacturer_verified and r.model_match == "exact"
    assert not r.needs_human_review and r.conflicts == [] and r.missing_fields == []


def test_unofficial_only_product_needs_review():
    p = product([spec("power", "90 W", 90, "supplier_website", SHOP)], sources=[ev("supplier_website", SHOP)])
    result = run([p], [quote(p.id)])
    r = result.output.results[0]
    assert r.model_match == "unknown" and not r.identity_verified
    assert "unknown_model" in [x.value for x in r.review_reasons]
    assert result.human_reviews[0].reason.value == "unknown_model"


def test_fake_official_domain_is_caught():
    p = product([], sources=[ev("manufacturer_website", "https://best-fan-deals.example/ventrix-fan-500")])
    r = run([p], [quote(p.id)]).output.results[0]
    assert r.manufacturer_verified is False and not r.identity_verified
    assert any("does not look like" in n for n in r.notes)


def test_missing_mandatory_info_stale_price_and_duplicates():
    req = ProcurementRequest(product_name="fan", quantity=10, min_warranty_months=36,
                             requirements=[Requirement(attribute="energy_star_rating", operator=">=", value=5)])
    a = product([spec("power", "90 W", 90)])
    dup = product([spec("power", "90 W", 90)], maker="Ventrix Industries Pvt Ltd", model="fan 500")
    variant = product([], model="FAN-500E")
    result = run([a, dup, variant], [quote(a.id, days_old=60)], req)
    ra, rdup, rvar = result.output.results
    assert ra.missing_fields == ["energy_star_rating", "warranty_months"]
    reasons = {x.value for x in ra.review_reasons}
    assert {"missing_mandatory_info", "stale_price"} <= reasons
    assert rdup.duplicate_of == a.id
    assert any("variant" in n for n in rvar.notes)
    assert "price" in rvar.missing_fields


def test_sample_catalog_end_to_end_is_deterministic():
    found = SampleCatalogAdapter().search(SourceQuery(text="industrial fan"))
    req = ProcurementRequest(product_name="industrial fan", quantity=100, budget_per_unit=2000, min_warranty_months=36,
                             requirements=[Requirement(attribute="energy_star_rating", operator=">=", value=5),
                                           Requirement(attribute="power", operator=">=", value=80)])
    first, second = run(found.products, found.quotations, req), run(found.products, found.quotations, req)
    by_model = {p.id: p.normalized_model for p in found.products}
    results = {by_model[r.product_id]: r for r in first.output.results}
    fan = results["FAN500"]
    assert fan.conflicts[0].severity.value == "critical" and len(fan.stale_quotation_ids) == 1
    assert results["FAN450E"].missing_fields == ["energy_star_rating"]
    assert not results["BLEX300"].needs_human_review
    assert [r.confidence for r in first.output.results] == [r.confidence for r in second.output.results]
    assert first.output.needs_review_count == 2
