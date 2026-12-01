"""Full flow through the API: discover -> upload documents -> verify -> results and reviews stored."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from agents.shared.schemas import ProcurementRequest, Requirement
from backend.app.api import deps
from backend.app.core.config import settings
from backend.app.database.session import make_engine
from backend.app.main import app
from backend.app.models import Base, HumanReview, Product, ProductVerificationRow, UploadedDocument
from data_sources.registry import SourceRegistry
from data_sources.sample_catalog import SampleCatalogAdapter

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"
AUTH = {"X-API-Key": settings.api_key}


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    def db():
        with Session() as s:
            yield s

    app.dependency_overrides.update({deps.get_db: db, deps.get_session_factory: lambda: Session,
                                     deps.get_registry: lambda: SourceRegistry([SampleCatalogAdapter()]),
                                     deps.get_llm_client: lambda: None})
    yield TestClient(app), Session
    app.dependency_overrides.clear()
    engine.dispose()


def new_request(client):
    req = ProcurementRequest(product_name="industrial fan", quantity=100, budget_per_unit=2000, min_warranty_months=36,
                             requirements=[Requirement(attribute="energy_star_rating", operator=">=", value=5),
                                           Requirement(attribute="power", operator=">=", value=80)])
    assert client.post("/api/v1/requests", json=req.model_dump(mode="json"), headers=AUTH).status_code == 201
    return req.id


def upload(client, name, kind, **form):
    with open(SAMPLE / name, "rb") as f:
        return client.post("/api/v1/documents", headers=AUTH, files={"file": (name, f)}, data={"kind": kind, **form})


def test_verify_needs_candidates(api):
    client, _ = api
    rid = new_request(client)
    assert client.post(f"/api/v1/requests/{rid}/verify", headers=AUTH).status_code == 409


def test_discover_upload_verify(api):
    client, Session = api
    rid = new_request(client)
    assert client.post(f"/api/v1/requests/{rid}/discover", json={}, headers=AUTH).json()["run"]["status"] == "success"

    ds = upload(client, "datasheet_ventrix_fan500_SYNTHETIC.pdf", "datasheet", request_id=rid)
    assert ds.status_code == 201, ds.text
    assert ds.json()["saved"]["products_matched"] == 1  # merged into the FAN-500 found by discovery
    q = upload(client, "quotation_quickair_SYNTHETIC.pdf", "quotation", request_id=rid,
               supplier_name="QuickAir Distributors (sample)")
    assert q.json()["saved"]["quotations_added"] == 1
    assert upload(client, "datasheet_ventrix_fan500_SYNTHETIC.pdf", "datasheet").json()["document"]["duplicate_upload"]

    r = client.post(f"/api/v1/requests/{rid}/verify", headers=AUTH)
    assert r.status_code == 200, r.text
    report = r.json()["run"]["output"]
    assert len(report["results"]) == 5 and r.json()["saved_results"] == 5

    with Session() as db:
        fan_id = db.scalar(select(Product.id).where(Product.normalized_model == "FAN500"))
        fan = next(x for x in report["results"] if x["product_id"] == fan_id)
        power = next(c for c in fan["conflicts"] if c["attribute"] == "power")
        assert power["severity"] == "critical"
        pages = {v["evidence"].get("page") for v in power["values"] if v["evidence"]["source_type"] == "manufacturer_datasheet"}
        assert 2 in pages  # the uploaded datasheet's page 2 is cited
        assert db.scalar(select(func.count()).select_from(ProductVerificationRow)) == 5
        reasons = set(db.scalars(select(HumanReview.reason)))
        assert {"conflicting_specifications", "stale_price", "missing_mandatory_info"} <= reasons
        assert db.scalar(select(func.count()).select_from(UploadedDocument)) == 2


def test_compliance_endpoint(api):
    client, Session = api
    rid = new_request(client)
    assert client.post(f"/api/v1/requests/{rid}/compliance", headers=AUTH).status_code == 409  # nothing found yet
    client.post(f"/api/v1/requests/{rid}/discover", json={}, headers=AUTH)
    r = client.post(f"/api/v1/requests/{rid}/compliance", headers=AUTH)
    assert r.status_code == 200, r.text
    out = r.json()["run"]["output"]
    assert len(out["eligible_product_ids"]) == 1 and len(out["needs_review_product_ids"]) == 1
    assert len(out["rejected_product_ids"]) == 3 and r.json()["saved_results"] == 5
    with Session() as db:
        from backend.app.models import ComplianceResultRow
        assert db.scalar(select(func.count()).select_from(ComplianceResultRow)) == 5
        assert "conflicting_specifications" in set(db.scalars(select(HumanReview.reason)))


def test_compare_endpoint_excludes_rejected_products(api):
    client, Session = api
    rid = new_request(client)
    client.post(f"/api/v1/requests/{rid}/discover", json={}, headers=AUTH)
    everything = client.post(f"/api/v1/requests/{rid}/compare", json={"exclude_rejected": False}, headers=AUTH)
    assert everything.status_code == 200, everything.text
    assert len(everything.json()["run"]["output"]["rows"]) == 6

    client.post(f"/api/v1/requests/{rid}/compliance", headers=AUTH)
    filtered = client.post(f"/api/v1/requests/{rid}/compare", headers=AUTH).json()  # default: exclude rejected
    assert len(filtered["excluded_product_ids"]) == 3
    assert len(filtered["run"]["output"]["rows"]) == 3  # FAN-500 (2 suppliers) + KX-600
    with Session() as db:
        from backend.app.models import ComparisonRow
        assert db.scalar(select(func.count()).select_from(ComparisonRow)) == 2


def test_run_whole_pipeline_in_one_call(api):
    client, Session = api
    req = ProcurementRequest(product_name="industrial fan", quantity=100, budget_per_unit=2000, min_warranty_months=36,
                             requirements=[Requirement(attribute="energy_star_rating", operator=">=", value=5)])
    client.post("/api/v1/requests", json=req.model_dump(mode="json"), headers=AUTH)
    r = client.post(f"/api/v1/requests/{req.id}/run", json={}, headers=AUTH)
    assert r.status_code == 200, r.text
    body = r.json()
    rec = body["analysis"]["recommendation"]
    assert body["discovery"]["status"] == "success"
    # provisional: the supplier (QuickAir, sample) has no GSTIN on record
    assert rec["status"] == "provisional" and rec["recommended"]["model_number"] == "BL-EX300"
    assert [s["agent"] for s in body["analysis"]["steps"]][-1] == "product_recommendation"
    with Session() as db:
        from backend.app.models import AgentRun, ProcurementRequestRow, RecommendationRow
        assert db.scalar(select(func.count()).select_from(RecommendationRow)) == 1
        assert db.scalar(select(func.count()).select_from(AgentRun)) == 7  # discovery + 6 analysis agents
        assert db.get(ProcurementRequestRow, req.id).status == "provisional"

    again = client.post(f"/api/v1/requests/{req.id}/recommend", json={"budget_is_hard_limit": False}, headers=AUTH)
    assert again.status_code == 200 and again.json()["recommendation"]["status"] in ("recommended", "provisional")


def test_vendor_and_delivery_endpoints(api):
    from datetime import date

    client, Session = api
    req = ProcurementRequest(product_name="industrial fan", quantity=100, delivery_deadline=date(2026, 12, 14))
    client.post("/api/v1/requests", json=req.model_dump(mode="json"), headers=AUTH)
    client.post(f"/api/v1/requests/{req.id}/discover", json={}, headers=AUTH)
    v = client.post(f"/api/v1/requests/{req.id}/vendors", headers=AUTH)
    assert v.status_code == 200, v.text
    assert len(v.json()["run"]["output"]["unverified_supplier_ids"]) == 1  # QuickAir: no GSTIN
    d = client.post(f"/api/v1/requests/{req.id}/delivery", json={"order_date": "2026-12-01"}, headers=AUTH)
    assert d.status_code == 200, d.text
    levels = sorted(r["risk_level"] for r in d.json()["run"]["output"]["results"])
    assert levels.count("high") == 2  # KX-600 (-1 day) and ProSite FAN-500 (-8 days)
    with Session() as db:
        from backend.app.models import DeliveryRiskAssessmentRow, VendorAssessmentRow
        assert db.scalar(select(func.count()).select_from(VendorAssessmentRow)) == 3
        assert db.scalar(select(func.count()).select_from(DeliveryRiskAssessmentRow)) == 6


def test_invalid_gstin_rejected_before_storing(api, tmp_path):
    client, _ = api
    r = upload(client, "quotation_quickair_SYNTHETIC.pdf", "quotation", supplier_name="X", supplier_gstin="BAD")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "INVALID_SUPPLIER"
    assert not (tmp_path / "uploads").exists()  # nothing written to disk


@pytest.mark.parametrize("name,content", [("evil.exe", b"MZ"), ("fake.pdf", b"MZ\x90 not a pdf")])
def test_bad_uploads_rejected(api, name, content):
    client, _ = api
    r = client.post("/api/v1/documents", headers=AUTH, files={"file": (name, content)}, data={"kind": "datasheet"})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] in {"FILE_TYPE_NOT_ALLOWED", "CONTENT_MISMATCH"}
