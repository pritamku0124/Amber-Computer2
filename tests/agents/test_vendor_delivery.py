"""GSTIN validation, the Vendor Verification Agent and the Delivery Risk Agent."""
from datetime import date, datetime, timedelta, timezone

import pytest

from agents.delivery_risk.agent import DeliveryRiskAgent
from agents.shared.schemas import ProcurementRequest, SourceEvidence, SupplierQuotation, SupplierRecord
from agents.vendor_verification.agent import VendorVerificationAgent, assess_supplier
from verification.source_validation.gstin import check_character, state_from_location, validate_gstin

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
EV = SourceEvidence(source_type="supplier_quotation", document_name="q.xlsx", row=5)
GEM_EV = SourceEvidence(source_type="gem", url="https://gem.example/listing/1")


# ------------------------------------------------------------ GSTIN


@pytest.mark.parametrize("gstin,state", [("27AAPFU0939F1ZV", "Maharashtra"), ("29AAGCB7383J1Z4", "Karnataka")])
def test_known_valid_gstins(gstin, state):
    r = validate_gstin(gstin)
    assert r.structurally_valid and r.state == state and r.problems == []


def test_single_typo_is_caught_by_check_character():
    good = "27AAPFU0939F1ZV"
    typo = good[:5] + "X" + good[6:]
    assert not validate_gstin(typo).checksum_ok


@pytest.mark.parametrize("bad", ["", "27AAPFU0939F1Z", "27AAPFU0939F1XV", "AAAPFU0939F1ZVX", "99AAPFU0939F1Z" + "0"])
def test_malformed_or_unknown_state(bad):
    assert not validate_gstin(bad).structurally_valid


def test_check_character_and_entity_type():
    assert check_character("27AAPFU0939F1Z") == "V"
    assert validate_gstin("29AAGCB7383J1Z4").entity_type == "company"


@pytest.mark.parametrize("loc,state", [("Bengaluru, Karnataka", "Karnataka"), ("Pune", "Maharashtra"),
                                       ("Andheri, Mumbai", "Maharashtra"), ("Somewhere", None), (None, None)])
def test_state_from_location(loc, state):
    assert state_from_location(loc) == state


# ------------------------------------------------------------ vendor verification


def statuses(a):
    return {c.check: c.status for c in a.checks}


def test_valid_gstin_is_partial_never_verified():
    a = assess_supplier(SupplierRecord(name="A", gstin="27AAPFU0939F1ZV", location="Pune"), [])
    assert statuses(a)["gst"] == "partial" and not a.needs_human_review
    assert {statuses(a)[c] for c in ("licensing", "financial", "safety", "legal_records")} == {"unavailable"}
    assert a.reliability_score == 0.7


def test_state_mismatch_fails():
    a = assess_supplier(SupplierRecord(name="A", gstin="27AAPFU0939F1ZV", location="Chennai, Tamil Nadu"), [])
    gst = next(c for c in a.checks if c.check == "gst")
    assert gst.status == "failed" and "Maharashtra" in gst.note and a.reliability_score == 0.1 and a.needs_human_review


def test_gem_listing_verifies_registration_from_quote_evidence():
    s = SupplierRecord(name="Gov Seller", gem_seller_id="GEMS-1")
    q = SupplierQuotation(product_id="p", supplier_id=s.id, unit_price=100, evidence=GEM_EV)
    a = assess_supplier(s, [q])
    assert statuses(a)["registration"] == "verified" and not a.needs_human_review
    assert statuses(a)["experience"] == "partial"


def test_nothing_checkable_means_no_score_and_review():
    run = VendorVerificationAgent().run({"suppliers": [SupplierRecord(name="Mystery Co")]})
    a = run.output.results[0]
    assert a.reliability_score is None and a.needs_human_review
    assert run.output.unverified_supplier_ids == [a.supplier_id] and run.human_reviews


# ------------------------------------------------------------ delivery risk


def quote(days, product="p1", supplier="s1", observed_days_ago=1, **kw):
    return SupplierQuotation(product_id=product, supplier_id=supplier, unit_price=100, delivery_days=days,
                             observed_at=NOW - timedelta(days=observed_days_ago), evidence=EV, **kw)


def risk(quotes, deadline=date(2026, 12, 20), **kw):
    req = ProcurementRequest(product_name="fan", quantity=100, delivery_deadline=deadline)
    run = DeliveryRiskAgent().run({"request": req, "quotations": quotes, "as_of": NOW, **kw})
    return run, {(r.product_id, r.supplier_id): r for r in run.output.results}


def test_slack_levels():
    _, r = risk([quote(5, supplier="fast"), quote(17, supplier="tight"), quote(25, supplier="late"),
                 quote(None, supplier="silent")])
    assert (r[("p1", "fast")].risk_level, r[("p1", "fast")].slack_days) == ("low", 14)
    assert (r[("p1", "tight")].risk_level, r[("p1", "tight")].slack_days) == ("medium", 2)
    assert (r[("p1", "late")].risk_level, r[("p1", "late")].slack_days) == ("high", -6)
    silent = r[("p1", "silent")]
    assert silent.risk_level == "unknown" and silent.expected_delivery_date is None  # never invented


def test_no_deadline_is_low_but_said_so():
    _, r = risk([quote(30)], deadline=None)
    assert r[("p1", "s1")].risk_level == "low" and "no project deadline" in r[("p1", "s1")].reasons[-1]


def test_short_supply_and_stale_quote():
    _, r = risk([quote(5, supplier="short", available_quantity=40), quote(5, supplier="old", observed_days_ago=90)])
    assert r[("p1", "short")].risk_level == "high"
    old = r[("p1", "old")]
    assert old.risk_level == "medium" and any("stale" in x for x in old.reasons)


def test_delivery_update_overrides_quote():
    update = {"product_id": "p1", "supplier_id": "s1", "status": "delayed", "expected_date": "2026-12-28",
              "evidence": {"source_type": "user_input", "excerpt": "PO 4411: supplier email, delayed"}}
    run, r = risk([quote(5)], updates=[update])
    a = r[("p1", "s1")]
    assert a.risk_level == "high" and a.expected_delivery_date == date(2026, 12, 28) and len(a.evidence) == 2
    assert run.human_reviews


def test_order_date_shifts_expectation():
    _, r = risk([quote(10)], order_date=date(2026, 12, 15))
    assert r[("p1", "s1")].expected_delivery_date == date(2026, 12, 25) and r[("p1", "s1")].risk_level == "high"
