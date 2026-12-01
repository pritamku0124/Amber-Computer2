"""Database tables: structure, constraints, append-only prices, and the Alembic migration."""
import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from agents.shared.schemas import new_id
from backend.app.database.session import make_engine
from backend.app.models import (
    Base,
    Manufacturer,
    PriceHistoryError,
    Product,
    ProductSpecificationRow,
    SourceEvidenceRow,
    Supplier,
    SupplierQuotationRow,
)

EXPECTED_TABLES = {
    "users", "procurement_requests", "products", "manufacturers", "suppliers",
    "product_specifications", "product_sources", "source_evidence", "supplier_quotations",
    "product_verifications", "compliance_results", "comparisons", "recommendations",
    "vendor_assessments", "delivery_risk_assessments", "agent_runs", "mcp_tool_logs",
    "human_reviews", "uploaded_documents",
}


@pytest.fixture
def db():
    engine = make_engine("sqlite://")  # fresh in-memory database per test
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def seed_product(db, model="FAN-500"):
    mfr = Manufacturer(id=new_id("mfr"), name="Acme Fans", normalized_name=f"acme fans {model}")
    prod = Product(id=new_id("prd"), manufacturer=mfr, model_number=model,
                   normalized_model=model.replace("-", ""), product_name=f"Acme {model}")
    db.add(prod)
    db.commit()
    return mfr, prod


def evidence_row(**kw):
    return SourceEvidenceRow(id=new_id("ev"), source_type=kw.pop("source_type", "manufacturer_datasheet"),
                             url="https://maker.example/ds.pdf", **kw)


def test_all_19_tables_exist(db):
    assert set(inspect(db.get_bind()).get_table_names()) == EXPECTED_TABLES


def test_spec_values_keep_separate_evidence(db):
    _, prod = seed_product(db)
    for value, src in [(75, "supplier_website"), (90, "manufacturer_datasheet")]:
        db.add(ProductSpecificationRow(id=new_id("spec"), product_id=prod.id, name="power",
                                       value_raw=f"{value} W", value_numeric=value, unit="W",
                                       evidence=evidence_row(source_type=src)))
    db.commit()
    rows = db.scalars(select(ProductSpecificationRow).where(ProductSpecificationRow.name == "power")).all()
    assert sorted(r.value_numeric for r in rows) == [75, 90]
    assert {r.evidence.source_type for r in rows} == {"supplier_website", "manufacturer_datasheet"}


def test_same_manufacturer_model_variant_is_unique(db):
    mfr, _ = seed_product(db)
    db.add(Product(id=new_id("prd"), manufacturer_id=mfr.id, model_number="fan 500",
                   normalized_model="FAN500", product_name="dup"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_foreign_keys_are_enforced(db):
    db.add(Product(id=new_id("prd"), manufacturer_id="mfr_does_not_exist", model_number="X",
                   normalized_model="X", product_name="orphan"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_price_history_is_append_only(db):
    _, prod = seed_product(db)
    sup = Supplier(id=new_id("sup"), name="Shop", normalized_name="shop")
    quote = SupplierQuotationRow(id=new_id("quo"), product=prod, supplier=sup, unit_price=1850,
                                 evidence=evidence_row(source_type="supplier_quotation"))
    db.add(quote)
    db.commit()

    # A new price is a NEW row — allowed.
    db.add(SupplierQuotationRow(id=new_id("quo"), product=prod, supplier=sup, unit_price=1790,
                                evidence=evidence_row(source_type="supplier_quotation")))
    db.commit()
    assert len(db.scalars(select(SupplierQuotationRow)).all()) == 2

    # Editing an old price is forbidden.
    quote.unit_price = 1500
    with pytest.raises(PriceHistoryError):
        db.commit()


def test_missing_delivery_charge_is_stored_as_null(db):
    _, prod = seed_product(db)
    sup = Supplier(id=new_id("sup"), name="Shop", normalized_name="shop")
    db.add(SupplierQuotationRow(id=new_id("quo"), product=prod, supplier=sup, unit_price=1850,
                                evidence=evidence_row(source_type="supplier_quotation")))
    db.commit()
    assert db.scalars(select(SupplierQuotationRow)).one().delivery_charge is None


def test_alembic_migration_builds_same_schema(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config

    url = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")

    engine = make_engine(url)
    tables = set(inspect(engine).get_table_names()) - {"alembic_version"}
    engine.dispose()
    assert tables == EXPECTED_TABLES
