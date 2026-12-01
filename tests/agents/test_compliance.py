"""Specification Compliance Agent: per-requirement findings with evidence, conservative verdicts."""
import pytest

from agents.compliance.agent import ComplianceAgent, effective_requirements
from agents.shared.schemas import (
    ProcurementRequest,
    ProductRecord,
    ProductSpecification,
    Requirement,
    SourceEvidence,
    SupplierQuotation,
)
from data_sources.base import SourceQuery
from data_sources.sample_catalog import SampleCatalogAdapter

DS = "https://ventrix.example/ds.pdf"
SHOP = "https://shop.example/p"


def spec(name, raw, num, unit, t="manufacturer_datasheet", url=DS, **kw):
    return ProductSpecification(name=name, value_raw=raw, value_numeric=num, unit=unit,
                                evidence=SourceEvidence(source_type=t, url=url, **kw))


def product(*specs, model="FAN-500"):
    return ProductRecord(manufacturer_name="Ventrix", model_number=model, product_name=model, specifications=list(specs))


def request(*reqs, warranty=None):
    return ProcurementRequest(product_name="fan", quantity=10, requirements=list(reqs), min_warranty_months=warranty)


POWER_80 = Requirement(attribute="power", operator=">=", value=80, unit="W")
STAR_5 = Requirement(attribute="energy_star_rating", operator=">=", value=5, unit="star")


def check(req, *products, quotes=()):
    run = ComplianceAgent().run({"request": req, "products": list(products), "quotations": list(quotes)})
    assert run.status == "success", run.errors
    return run


def finding(run, attribute, i=0):
    return next(f for f in run.output.results[i].findings if f.attribute == attribute)


# ------------------------------------------------------------ single requirement outcomes


def test_compliant_with_all_agreeing_evidence():
    p = product(spec("power", "90 W", 90, "W", page=2), spec("power", "90 W", 90, "W", "gem", "https://gem.example/x"))
    run = check(request(POWER_80), p)
    f = finding(run, "power")
    assert f.status.value == "compliant" and len(f.evidence) == 2
    assert f.evidence[0].page == 2 and "90 W (manufacturer_datasheet p.2)" in f.actual_value
    assert run.output.results[0].mandatory_passed is True
    assert run.output.eligible_product_ids == [p.id]


def test_non_compliant_rejects_product():
    p = product(spec("power", "70 W", 70, "W"))
    run = check(request(POWER_80), p)
    assert finding(run, "power").status.value == "non_compliant"
    assert run.output.rejected_product_ids == [p.id]


def test_disagreeing_sources_give_unknown_not_a_guess():
    p = product(spec("power", "75 W", 75, "W", "supplier_website", SHOP), spec("power", "90 W", 90, "W"))
    run = check(request(POWER_80), p)
    f = finding(run, "power")
    assert f.status.value == "unknown" and "disagree" in f.note
    r = run.output.results[0]
    assert r.mandatory_passed is None and r.needs_human_review
    assert [x.value for x in r.review_reasons] == ["conflicting_specifications"]
    assert run.output.needs_review_product_ids == [p.id]
    assert run.human_reviews[0].entity_type == "compliance"


def test_missing_attribute_is_unknown():
    run = check(request(STAR_5), product(spec("power", "90 W", 90, "W")))
    f = finding(run, "energy_star_rating")
    assert f.status.value == "unknown" and f.evidence == [] and "no source states" in f.note
    assert run.output.results[0].review_reasons[0].value == "missing_mandatory_info"


def test_unit_mismatch_is_not_compared():
    p = product(spec("power", "0.09 hp", 0.09, "hp"))  # a unit we don't normalise
    f = finding(check(request(POWER_80), p), "power")
    assert f.status.value == "unknown" and "not comparable" in f.note


def test_weak_source_only_triggers_low_confidence_review():
    p = product(spec("power", "90 W", 90, "W", "web_search", "https://blog.example/x"))
    run = check(request(POWER_80), p)
    assert finding(run, "power").status.value == "compliant"
    assert run.output.results[0].review_reasons[0].value == "low_confidence"


def test_optional_requirement_failure_does_not_reject():
    optional = Requirement(attribute="speed", operator="<=", value=1000, unit="rpm", mandatory=False)
    p = product(spec("power", "90 W", 90, "W"), spec("speed", "1400 rpm", 1400, "rpm"))
    run = check(request(POWER_80, optional), p)
    assert finding(run, "speed").status.value == "non_compliant"
    assert run.output.results[0].mandatory_passed is True


# ------------------------------------------------------------ warranty


def test_warranty_minimum_becomes_a_requirement_once():
    reqs = effective_requirements(request(warranty=36))
    assert [(r.attribute, r.value) for r in reqs] == [("warranty_months", 36)]
    dup = request(Requirement(attribute="warranty_months", operator=">=", value=36, unit="months"), warranty=36)
    assert len(effective_requirements(dup)) == 1


def test_supplier_quoted_warranty_counts_as_evidence():
    p = product()
    q = SupplierQuotation(product_id=p.id, supplier_id="sup_x", unit_price=1800, warranty_months=36,
                          evidence=SourceEvidence(source_type="supplier_quotation", document_id="doc_q", row=5))
    f = finding(check(request(warranty=36), p, quotes=[q]), "warranty_months")
    assert f.status.value == "compliant" and f.evidence[0].document_id == "doc_q"


# ------------------------------------------------------------ sample scenarios


def test_sample_catalog_verdicts():
    found = SampleCatalogAdapter().search(SourceQuery(text="industrial fan"))
    req = request(STAR_5, POWER_80, warranty=36)
    out = check(req, *found.products, quotes=found.quotations).output
    model = {p.id: p.normalized_model for p in found.products}
    assert {model[i] for i in out.eligible_product_ids} == {"KX600"}
    assert {model[i] for i in out.needs_review_product_ids} == {"FAN500"}  # 75 W vs 90 W unresolved
    assert {model[i] for i in out.rejected_product_ids} == {"BLIF450", "FAN450E", "BLEX300"}
    for r in out.results:  # every decided finding cites evidence (schema-enforced, double-checked here)
        assert all(f.evidence for f in r.findings if f.status.value != "unknown")


@pytest.mark.parametrize("bad", [{"request": {"product_name": "x", "quantity": 1}, "products": []}, {"products": []}])
def test_invalid_input(bad):
    assert ComplianceAgent().run(bad).errors[0].code == "INVALID_INPUT"
