"""Human review decisions are used by the next analysis."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from agents.shared.schemas import ProcurementRequest, Requirement
from backend.app.api import deps
from backend.app.core.config import settings
from backend.app.database.session import make_engine
from backend.app.main import app
from backend.app.models import Base
from data_sources.registry import SourceRegistry
from data_sources.sample_catalog import SampleCatalogAdapter

AUTH = {"X-API-Key": settings.api_key}


@pytest.fixture
def client():
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    def db():
        with Session() as s:
            yield s

    app.dependency_overrides.update({deps.get_db: db, deps.get_session_factory: lambda: Session,
                                     deps.get_registry: lambda: SourceRegistry([SampleCatalogAdapter()]),
                                     deps.get_llm_client: lambda: None})
    yield TestClient(app)
    app.dependency_overrides.clear()
    engine.dispose()


def start(client, *reqs, budget=2000) -> str:
    req = ProcurementRequest(product_name="industrial fan", quantity=100, budget_per_unit=budget, min_warranty_months=36,
                             requirements=[Requirement(attribute="energy_star_rating", operator=">=", value=5), *reqs])
    client.post("/api/v1/requests", json=req.model_dump(mode="json"), headers=AUTH)
    assert client.post(f"/api/v1/requests/{req.id}/run", json={}, headers=AUTH).status_code == 200
    return req.id


def workspace(client, rid):
    return client.get(f"/api/v1/requests/{rid}/workspace", headers=AUTH).json()


def fan_id(ws):
    return next(c["id"] for c in ws["candidates"] if c["model_number"] == "FAN-500")


def power_conflict_review(client, rid, product_id):
    reviews = client.get("/api/v1/reviews", params={"request_id": rid}, headers=AUTH).json()
    return next(r for r in reviews if r["reason"] == "conflicting_specifications" and r["entity_id"] == product_id
                and r["details"].get("attribute") == "power")


def decide(client, review_id, **body):
    return client.post(f"/api/v1/reviews/{review_id}/decision",
                       json={"decision": "approved", "reviewer": "Priya", "note": "checked the datasheet", **body}, headers=AUTH)


def test_confirming_a_value_settles_the_conflict_and_compliance(client):
    rid = start(client, Requirement(attribute="power", operator=">=", value=80, unit="W"), budget=3000)
    ws = workspace(client, rid)
    fid = fan_id(ws)
    assert ws["compliance"][fid]["mandatory_passed"] is None  # 75 W vs 90 W: unknown

    review = power_conflict_review(client, rid, fid)
    assert decide(client, review["id"], confirmed_value="90 W").status_code == 200
    client.post(f"/api/v1/requests/{rid}/recommend", json={}, headers=AUTH)

    ws = workspace(client, rid)
    power = next(f for f in ws["compliance"][fid]["findings"] if f["attribute"] == "power")
    assert power["status"] == "compliant"
    assert any(e["source_type"] == "user_input" and "Priya" in e["excerpt"] for e in power["evidence"])
    assert not any(c["attribute"] == "power" for c in ws["verification"][fid]["conflicts"])
    # the 75 W value is still stored: product details show every source
    detail = client.get(f"/api/v1/products/{fid}", headers=AUTH).json()
    assert {s["value"] for s in detail["specifications"] if s["attribute"] == "power"} >= {"75 W", "90 W"}


def test_confirmed_value_must_be_one_of_the_conflicting_values(client):
    rid = start(client, Requirement(attribute="power", operator=">=", value=80, unit="W"))
    review = power_conflict_review(client, rid, fan_id(workspace(client, rid)))
    assert decide(client, review["id"], confirmed_value="120 W").status_code == 422
    assert decide(client, review["id"], decision="rejected", confirmed_value="90 W").status_code == 422
    other = next(r for r in client.get("/api/v1/reviews", params={"request_id": rid}, headers=AUTH).json()
                 if r["reason"] != "conflicting_specifications")
    assert decide(client, other["id"], confirmed_value="90 W").status_code == 422


def test_approving_an_unverified_supplier_removes_the_provisional_flag(client):
    rid = start(client)
    rec = workspace(client, rid)["recommendation"]
    assert rec["status"] == "provisional" and rec["recommended"]["provisional_reasons"] == ["supplier not verified (no GSTIN)"]

    reviews = client.get("/api/v1/reviews", params={"request_id": rid}, headers=AUTH).json()
    supplier_review = next(r for r in reviews if r["reason"] == "unverified_supplier")
    assert decide(client, supplier_review["id"], note="GST certificate seen; called the office").status_code == 200
    client.post(f"/api/v1/requests/{rid}/recommend", json={}, headers=AUTH)

    ws = workspace(client, rid)
    assert ws["recommendation"]["status"] == "recommended"
    quickair = next(v for v in ws["vendors"].values() if v["supplier_name"].startswith("QuickAir"))
    reg = next(c for c in quickair["checks"] if c["check"] == "registration")
    assert reg["status"] == "verified" and "Priya" in reg["note"]
    assert next(c for c in quickair["checks"] if c["check"] == "gst")["status"] == "unavailable"  # still no GSTIN, honestly


def test_rejected_decisions_change_nothing(client):
    rid = start(client)
    reviews = client.get("/api/v1/reviews", params={"request_id": rid}, headers=AUTH).json()
    supplier_review = next(r for r in reviews if r["reason"] == "unverified_supplier")
    client.post(f"/api/v1/reviews/{supplier_review['id']}/decision",
                json={"decision": "rejected", "reviewer": "Priya", "note": "could not confirm"}, headers=AUTH)
    client.post(f"/api/v1/requests/{rid}/recommend", json={}, headers=AUTH)
    assert workspace(client, rid)["recommendation"]["status"] == "provisional"
