"""End-to-end through the HTTP API: parse -> create -> discover -> stored in the database."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from backend.app.api import deps
from backend.app.core.config import settings
from backend.app.database.session import make_engine
from backend.app.main import app
from backend.app.models import AgentRun, Base, Product, ProductSpecificationRow, SupplierQuotationRow
from data_sources.gem.export_adapter import GeMExportAdapter
from data_sources.registry import SourceRegistry
from data_sources.sample_catalog import SampleCatalogAdapter

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"
AUTH = {"X-API-Key": settings.api_key}
BRIEF = ("I need 100 industrial fans with a minimum 5-star energy rating, at least 3 years of warranty "
         "and a budget of ₹2,000 per unit.")


@pytest.fixture
def api():
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    def db():
        with Session() as s:
            yield s

    registry = SourceRegistry([SampleCatalogAdapter(),
                               GeMExportAdapter([(SAMPLE / "gem_export_SYNTHETIC.csv", "doc_sample_gem")], synthetic=True)])
    app.dependency_overrides.update({
        deps.get_db: db, deps.get_session_factory: lambda: Session,
        deps.get_registry: lambda: registry, deps.get_llm_client: lambda: None,
    })
    yield TestClient(app), Session
    app.dependency_overrides.clear()
    engine.dispose()


def test_api_requires_key(api):
    client, _ = api
    assert client.post("/api/v1/requests/parse", json={"text": BRIEF}).status_code == 401
    assert client.post("/api/v1/requests/parse", json={"text": BRIEF}, headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/health").status_code == 200  # health stays public


def test_parse_create_discover_and_persist(api):
    client, Session = api
    parsed = client.post("/api/v1/requests/parse", json={"text": BRIEF}, headers=AUTH).json()
    assert parsed["request"]["quantity"] == 100

    created = client.post("/api/v1/requests", json=parsed["request"], headers=AUTH)
    assert created.status_code == 201
    req_id = created.json()["id"]
    assert client.get(f"/api/v1/requests/{req_id}", headers=AUTH).json()["product_name"] == "industrial fans"

    r = client.post(f"/api/v1/requests/{req_id}/discover", json={}, headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body["run"]["status"] == "success" and len(body["run"]["output"]["products"]) == 5
    assert body["saved"]["products_created"] == 5 and body["saved"]["quotations_added"] == 8

    with Session() as db:
        assert db.scalar(select(func.count()).select_from(Product)) == 5
        fan = db.scalar(select(Product).where(Product.normalized_model == "FAN500"))
        powers = db.scalars(select(ProductSpecificationRow.value_numeric).where(
            ProductSpecificationRow.product_id == fan.id, ProductSpecificationRow.name == "power")).all()
        assert sorted(powers) == [75, 90, 90]
        run = db.scalar(select(AgentRun))
        assert run.agent_name == "product_discovery" and run.request_id == req_id and run.status == "success"

    # Running discovery again must not duplicate products or the same price observations.
    again = client.post(f"/api/v1/requests/{req_id}/discover", json={}, headers=AUTH).json()
    assert again["saved"]["products_created"] == 0 and again["saved"]["products_matched"] == 5
    assert again["saved"]["quotations_added"] == 0 and again["saved"]["quotations_skipped_duplicate"] == 8
    with Session() as db:
        assert db.scalar(select(func.count()).select_from(SupplierQuotationRow)) == 8
        assert db.scalar(select(func.count()).select_from(AgentRun)) == 2


def test_discover_unknown_request_404(api):
    client, _ = api
    assert client.post("/api/v1/requests/req_missing/discover", json={}, headers=AUTH).status_code == 404


def test_sources_status(api):
    client, _ = api
    names = {s["name"] for s in client.get("/api/v1/sources", headers=AUTH).json()}
    assert names == {"sample_catalog", "gem_export"}
