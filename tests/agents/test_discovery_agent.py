"""Identity matching, merging and the Product Discovery Agent."""
from pathlib import Path

import pytest

from agents.product_discovery.agent import ProductDiscoveryAgent
from agents.product_discovery.merge import identity_confidence, merge_catalog
from agents.shared.schemas import (
    DiscoveryResult,
    ProcurementRequest,
    ProductRecord,
    ProductSpecification,
    SourceEvidence,
    SupplierQuotation,
    SupplierRecord,
)
from data_sources.base import SourceAdapter, SourceResult
from data_sources.gem.export_adapter import GeMExportAdapter
from data_sources.registry import SourceRegistry
from data_sources.sample_catalog import SampleCatalogAdapter
from verification.identity_matching.matcher import companies_match, company_key, same_product

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"
FAN_REQUEST = ProcurementRequest(product_name="industrial fan", quantity=100, budget_per_unit=2000)


def sample_registry(*extra):
    return SourceRegistry([SampleCatalogAdapter(),
                           GeMExportAdapter([(SAMPLE / "gem_export_SYNTHETIC.csv", "doc_sample_gem")], synthetic=True),
                           *extra])


# ------------------------------------------------------------ identity matching


@pytest.mark.parametrize("a,b,expected", [
    ("Ventrix", "Ventrix Demo Industries (sample)", True),
    ("Ventrix Industries Pvt. Ltd.", "VENTRIX INDUSTRIES LIMITED", True),
    ("Galeon Demo Air Systems", "Galeon", True),
    ("Ventrix", "Zephora Motors", False),
])
def test_companies_match(a, b, expected):
    assert companies_match(a, b) is expected


def test_company_key_is_stable():
    # legal suffixes and "(sample)" labels don't change the key
    assert company_key("Ventrix Demo Industries (sample)") == company_key("ventrix demo pvt ltd")


def test_same_model_different_maker_is_not_same_product():
    assert same_product("Ventrix", "FAN-500", "Ventrix Industries", "fan 500")
    assert not same_product("Ventrix", "FAN-500", "Zephora", "FAN-500")
    assert not same_product("Ventrix", "FAN-500", "Ventrix", "FAN-500E")  # variants differ


# ------------------------------------------------------------ merging


def ev(t, url):
    return SourceEvidence(source_type=t, url=url)


def test_merge_keeps_every_value_with_its_evidence_and_repoints_quotes():
    a = ProductRecord(manufacturer_name="Ventrix", model_number="FAN 500", product_name="fan (shop)",
                      sources=[ev("supplier_website", "https://shop.example/a")],
                      specifications=[ProductSpecification(name="power", value_raw="75 W", value_numeric=75,
                                                           evidence=ev("supplier_website", "https://shop.example/a"))])
    b = ProductRecord(manufacturer_name="Ventrix Industries", model_number="FAN-500", product_name="FAN-500 (official)",
                      sources=[ev("manufacturer_datasheet", "https://maker.example/ds.pdf")],
                      specifications=[ProductSpecification(name="power", value_raw="90 W", value_numeric=90,
                                                           evidence=ev("manufacturer_datasheet", "https://maker.example/ds.pdf"))])
    s1, s2 = SupplierRecord(name="Shop One Pvt Ltd"), SupplierRecord(name="SHOP ONE")
    q = SupplierQuotation(product_id=b.id, supplier_id=s2.id, unit_price=1850, evidence=ev("supplier_website", "https://shop.example/a"))
    merged, suppliers, quotes = merge_catalog([a, b], [s1, s2], [q])
    assert len(merged) == 1 and merged[0][1] == 2
    product = merged[0][0]
    assert product.product_name == "FAN-500 (official)"  # identity from the most reliable source
    assert sorted(s.value_numeric for s in product.specs_named("power")) == [75, 90]
    assert len(suppliers) == 1
    assert quotes[0].product_id == product.id and quotes[0].supplier_id == suppliers[0].id


def test_identity_confidence_rewards_independent_official_sources():
    shop_only = ProductRecord(manufacturer_name="A", model_number="X1", product_name="x",
                              sources=[ev("supplier_website", "https://s1.example"), ev("supplier_website", "https://s2.example")])
    conf, _, official = identity_confidence(shop_only)
    assert conf == 0.65 and not official  # two shop pages = one kind of source
    both = shop_only.model_copy(update={"sources": [*shop_only.sources, ev("manufacturer_datasheet", "https://m.example/x1.pdf")]})
    conf2, _, official2 = identity_confidence(both)
    assert conf2 > 0.95 and official2


# ------------------------------------------------------------ the agent


def test_discovery_on_sample_data():
    run = ProductDiscoveryAgent(sample_registry()).run({"request": FAN_REQUEST.model_dump()})
    assert run.status == "success" and run.agent_name == "product_discovery"
    out: DiscoveryResult = run.output
    by_model = {d.product.normalized_model: d for d in out.products}
    assert set(by_model) == {"FAN500", "KX600", "BLEX300", "BLIF450", "FAN450E"}
    fan = by_model["FAN500"]
    assert fan.merged_from == 2  # sample catalogue + GeM export
    assert sorted(s.value_numeric for s in fan.product.specs_named("power")) == [75, 90, 90]  # conflict preserved
    assert len(fan.quotation_ids) == 3 and fan.lowest_unit_price == 1790
    assert all(q.product_id in {d.product.id for d in out.products} for q in out.quotations)
    assert all(q.supplier_id in {s.id for s in out.suppliers} for q in out.quotations)
    assert out.contains_synthetic_data and any("SYNTHETIC" in w for w in run.warnings)
    assert run.confidence > 0.9 and run.duration_ms is not None
    assert {s.adapter for s in out.sources} == {"sample_catalog", "gem_export"}


class Exploding(SourceAdapter):
    name = "exploding"
    source_type = SampleCatalogAdapter.source_type

    def _search(self, query):
        raise ConnectionError("source down")


class Empty(SourceAdapter):
    name = "empty"
    source_type = SampleCatalogAdapter.source_type

    def _search(self, query):
        return SourceResult(adapter=self.name)


def test_one_failing_source_gives_partial_not_failure():
    run = ProductDiscoveryAgent(sample_registry(Exploding())).run({"request": FAN_REQUEST})
    assert run.status == "partial"
    assert run.errors[0].code == "ADAPTER_FAILURE" and "exploding" in run.errors[0].message
    assert len(run.output.products) == 5
    assert run.confidence < 0.9  # one of three sources failed


def test_all_sources_failing_is_a_failed_run():
    run = ProductDiscoveryAgent(SourceRegistry([Exploding()])).run({"request": FAN_REQUEST})
    assert run.status == "failed" and run.output is None
    assert {e.code for e in run.errors} >= {"ADAPTER_FAILURE", "ALL_SOURCES_FAILED"}


def test_nothing_found_asks_for_human_review():
    run = ProductDiscoveryAgent(SourceRegistry([Empty()])).run({"request": FAN_REQUEST})
    assert run.status == "partial" and run.output.products == []
    assert run.human_reviews[0].reason.value == "low_confidence"
    assert run.confidence == 0


def test_invalid_input_is_reported():
    run = ProductDiscoveryAgent(sample_registry()).run({"request": {"product_name": "fan", "quantity": 0}})
    assert run.status == "failed" and run.errors[0].code == "INVALID_INPUT"


def test_run_logger_is_called_and_its_failure_is_harmless():
    calls = []
    run = ProductDiscoveryAgent(sample_registry(), run_logger=lambda r, i: calls.append((r.run_id, i))).run({"request": FAN_REQUEST})
    assert calls[0][0] == run.run_id
    broken = ProductDiscoveryAgent(sample_registry(), run_logger=lambda r, i: 1 / 0).run({"request": FAN_REQUEST})
    assert broken.status == "success" and any("run logging failed" in w for w in broken.warnings)
