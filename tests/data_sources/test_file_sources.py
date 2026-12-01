"""GeM exports, supplier quotations, the sample catalogue and the registry."""
from pathlib import Path

from openpyxl import Workbook

from agents.shared.schemas import SupplierRecord
from data_sources.base import SourceAdapter, SourceQuery, SourceResult
from data_sources.gem.export_adapter import GeMExportAdapter
from data_sources.quotation_parser.parser import parse_quotation
from data_sources.registry import SourceRegistry
from data_sources.sample_catalog import SampleCatalogAdapter

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"
FAN = SourceQuery(text="industrial fan")


# ------------------------------------------------------------ GeM


def gem():
    return GeMExportAdapter([(SAMPLE / "gem_export_SYNTHETIC.csv", "doc_sample_gem")], synthetic=True)


def test_gem_export_rows_become_products_and_quotes_with_row_evidence():
    result = gem().search(FAN)
    models = {p.normalized_model for p in result.products}
    assert models == {"FAN500", "KX600"}  # lighting row filtered out; row without model skipped
    fan = next(p for p in result.products if p.normalized_model == "FAN500")
    assert {s.name: s.value_numeric for s in fan.specifications} == {
        "power": 90, "energy_star_rating": 5, "sweep_size": 500, "warranty_months": 36}
    quote = next(q for q in result.quotations if q.product_id == fan.id)
    assert quote.unit_price == 1820 and quote.delivery_days == 15
    assert quote.evidence.row == 2 and quote.evidence.document_id == "doc_sample_gem"
    assert quote.evidence.is_synthetic and fan.is_synthetic
    assert any("row 4" in w for w in result.warnings)
    assert len(result.suppliers) == 1  # same seller for both listings, deduplicated


def test_gem_search_filters_by_text_and_manufacturer():
    assert {p.normalized_model for p in gem().search(SourceQuery(text="flood light")).products} == {"LF100"}
    only_galeon = gem().search(SourceQuery(text="industrial fan", manufacturer="Galeon Demo Air Systems"))
    assert {p.normalized_model for p in only_galeon.products} == {"KX600"}


# ------------------------------------------------------------ quotations


def test_sample_quotation_xlsx():
    supplier = SupplierRecord(name="BuildMart Supplies (sample)")
    result = parse_quotation(SAMPLE / "quotation_buildmart_SYNTHETIC.xlsx", supplier=supplier,
                             document_id="doc_q1", synthetic=True)
    by_model = {p.normalized_model: p for p in result.products}
    assert set(by_model) == {"FAN500", "KX600"}  # "KX 600" normalised
    fan_q = next(q for q in result.quotations if q.product_id == by_model["FAN500"].id)
    kx_q = next(q for q in result.quotations if q.product_id == by_model["KX600"].id)
    assert fan_q.delivery_charge is None          # "Extra" = unknown, NOT zero
    assert kx_q.delivery_charge == 0              # "Free" = explicitly zero
    assert (fan_q.tax_rate_percent, kx_q.tax_rate_percent) == (18, 18)  # "18%" and Excel 0.18
    assert fan_q.discount_percent == 2 and kx_q.discount_percent is None
    assert kx_q.delivery_days == 14 and kx_q.warranty_months == 60
    assert fan_q.evidence.sheet == "Quotation" and fan_q.evidence.row == 5  # header found below letterhead
    assert all(q.supplier_id == supplier.id for q in result.quotations)
    assert any("no make/model" in w for w in result.warnings)


def test_quotation_csv_with_missing_columns(tmp_path):
    f = tmp_path / "q.csv"
    f.write_text("Make,Model,Rate\nVentrix,FAN-500,\"1,900\"\n", encoding="utf-8")
    result = parse_quotation(f, supplier=SupplierRecord(name="S"), document_id="doc_q2")
    q = result.quotations[0]
    assert q.unit_price == 1900
    assert q.tax_rate_percent is None and q.delivery_charge is None and q.delivery_days is None


def test_quotation_tax_included_flag(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Make", "Model", "Rate", "GST"])
    ws.append(["Ventrix", "FAN-500", 2100, "Included"])
    path = tmp_path / "q.xlsx"
    wb.save(path)
    q = parse_quotation(path, supplier=SupplierRecord(name="S"), document_id="d").quotations[0]
    assert q.price_includes_tax is True and q.tax_rate_percent is None


# ------------------------------------------------------------ sample catalogue


def test_sample_catalog_is_labelled_and_keeps_conflict():
    result = SampleCatalogAdapter().search(FAN)
    assert len(result.products) == 5
    assert all(p.is_synthetic for p in result.products)
    assert all(".invalid" in (q.evidence.url or "") for q in result.quotations)
    fan = next(p for p in result.products if p.normalized_model == "FAN500")
    powers = {(s.value_numeric, s.evidence.source_type.value) for s in fan.specs_named("power")}
    assert powers == {(75, "supplier_website"), (90, "manufacturer_datasheet")}
    q_ids = {q.supplier_id for q in result.quotations}
    assert q_ids <= {s.id for s in result.suppliers}


def test_sample_catalog_missing_rating_stays_missing():
    fan = next(p for p in SampleCatalogAdapter().search(FAN).products if p.normalized_model == "FAN450E")
    assert fan.specs_named("energy_star_rating") == []


# ------------------------------------------------------------ registry


class Broken(SourceAdapter):
    name = "broken"
    source_type = SampleCatalogAdapter.source_type

    def _search(self, query):
        raise RuntimeError("source exploded")


class Offline(Broken):
    name = "offline"

    def is_available(self):
        return False


def test_registry_isolates_failures_and_skips_unavailable():
    results = SourceRegistry([Broken(), Offline(), SampleCatalogAdapter()]).search_all(FAN)
    by_name = {r.adapter: r for r in results}
    assert set(by_name) == {"broken", "sample_catalog"}
    assert by_name["broken"].errors[0].code == "ADAPTER_FAILURE"
    assert len(by_name["sample_catalog"].products) == 5
    assert all(isinstance(r, SourceResult) and r.duration_ms is not None for r in results)
