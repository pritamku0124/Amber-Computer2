"""Read endpoints used by the frontend, and human review decisions."""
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


def run_pipeline(client) -> str:
    req = ProcurementRequest(product_name="industrial fan", quantity=100, budget_per_unit=2000, min_warranty_months=36,
                             requirements=[Requirement(attribute="energy_star_rating", operator=">=", value=5)])
    client.post("/api/v1/requests", json=req.model_dump(mode="json"), headers=AUTH)
    assert client.post(f"/api/v1/requests/{req.id}/run", json={}, headers=AUTH).status_code == 200
    return req.id


def test_views_require_api_key(client):
    for path in ("/api/v1/dashboard", "/api/v1/requests", "/api/v1/reviews", "/api/v1/agent-runs", "/api/v1/mcp/status"):
        assert client.get(path).status_code == 401, path


def test_empty_dashboard_has_no_fake_numbers(client):
    d = client.get("/api/v1/dashboard", headers=AUTH).json()
    assert d["requests"]["total"] == 0 and d["reviews"]["open"] == 0 and d["catalog"]["products"] == 0


def test_workspace_has_every_agent_result(client):
    rid = run_pipeline(client)
    w = client.get(f"/api/v1/requests/{rid}/workspace", headers=AUTH).json()
    assert len(w["candidates"]) == 5 and w["status"] == "provisional"
    assert set(w["verification"]) == set(w["compliance"]) == {c["id"] for c in w["candidates"]}
    assert w["comparison"]["ranking"] and w["recommendation"]["recommended"]["model_number"] == "BL-EX300"
    assert len(w["vendors"]) == 3 and len(w["delivery"]) == 6 and w["open_reviews"]
    fan = next(c for c in w["candidates"] if c["model_number"] == "FAN-500")
    assert fan["has_official_source"] and fan["quotation_count"] == 2 and fan["is_synthetic"]

    listed = client.get("/api/v1/requests", headers=AUTH).json()
    assert listed[0]["id"] == rid and listed[0]["candidate_count"] == 5 and listed[0]["open_reviews"] > 0
    assert client.get("/api/v1/requests/req_missing/workspace", headers=AUTH).status_code == 404


def test_product_detail(client):
    rid = run_pipeline(client)
    pid = client.get(f"/api/v1/requests/{rid}/workspace", headers=AUTH).json()["candidates"][0]["id"]
    p = client.get(f"/api/v1/products/{pid}", headers=AUTH).json()
    assert p["product_id"] == pid and p["specifications"] and p["specifications"][0]["source"]["source_type"]
    assert client.get("/api/v1/products/prd_missing", headers=AUTH).status_code == 404


def test_review_decision_flow(client):
    rid = run_pipeline(client)
    reviews = client.get("/api/v1/reviews", params={"request_id": rid}, headers=AUTH).json()
    assert reviews and all(r["status"] == "open" for r in reviews)
    rv = reviews[0]
    bad = client.post(f"/api/v1/reviews/{rv['id']}/decision", json={"decision": "approved", "reviewer": "A", "note": "ok"}, headers=AUTH)
    assert bad.status_code == 422  # reviewer name and note too short
    ok = client.post(f"/api/v1/reviews/{rv['id']}/decision",
                     json={"decision": "resolved", "reviewer": "Priya", "note": "datasheet value confirmed by phone"}, headers=AUTH)
    assert ok.status_code == 200 and ok.json()["status"] == "resolved" and ok.json()["resolution_note"].startswith("Priya:")
    again = client.post(f"/api/v1/reviews/{rv['id']}/decision",
                        json={"decision": "rejected", "reviewer": "Priya", "note": "changed my mind"}, headers=AUTH)
    assert again.status_code == 409  # decisions are final, not silently overwritten
    still_open = client.get("/api/v1/reviews", params={"request_id": rid}, headers=AUTH).json()
    assert rv["id"] not in {r["id"] for r in still_open}


def test_rerunning_does_not_duplicate_open_reviews(client):
    rid = run_pipeline(client)
    first = client.get("/api/v1/reviews", params={"request_id": rid}, headers=AUTH).json()
    client.post(f"/api/v1/requests/{rid}/recommend", json={}, headers=AUTH)
    client.post(f"/api/v1/requests/{rid}/recommend", json={}, headers=AUTH)
    again = client.get("/api/v1/reviews", params={"request_id": rid}, headers=AUTH).json()
    assert len(again) == len(first)  # same open issues, not queued again
    # ...but once a person has decided an issue, a NEW occurrence is raised again
    client.post(f"/api/v1/reviews/{first[0]['id']}/decision",
                json={"decision": "resolved", "reviewer": "Tester", "note": "checked"}, headers=AUTH)
    client.post(f"/api/v1/requests/{rid}/recommend", json={}, headers=AUTH)
    after = client.get("/api/v1/reviews", params={"request_id": rid}, headers=AUTH).json()
    assert len(after) == len(first)


def test_agent_runs_and_dashboard_after_a_run(client):
    rid = run_pipeline(client)
    runs = client.get("/api/v1/agent-runs", params={"request_id": rid}, headers=AUTH).json()
    assert {r["agent_name"] for r in runs} >= {"product_discovery", "product_recommendation"}
    detail = client.get(f"/api/v1/agent-runs/{runs[0]['id']}", headers=AUTH).json()
    assert "output" in detail and "input" in detail
    d = client.get("/api/v1/dashboard", headers=AUTH).json()
    assert d["requests"]["total"] == 1 and d["agent_runs_24h"]["total"] == 7 and d["catalog"]["synthetic_products"] == 5
    assert d["recommendations"] == {"provisional": 1}


def test_mcp_status_lists_real_tools(client):
    s = client.get("/api/v1/mcp/status", headers=AUTH).json()
    assert len(s["tools"]) == 8 and {t["name"] for t in s["tools"]} >= {"search_products", "assess_vendor"}
    assert s["stdio_config"]["mcpServers"]["procurement-intelligence"]["args"] == ["-m", "mcp_server.server"]


def test_cors_allows_the_dev_frontend_only(client):
    ok = client.options("/api/v1/dashboard", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    evil = client.options("/api/v1/dashboard", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in evil.headers
