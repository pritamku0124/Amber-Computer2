"""MCP server tests through REAL MCP clients: in-process, stdio subprocess, and HTTP with bearer auth."""
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from mcp import Client, StdioServerParameters

from backend.app.database.session import make_engine
from backend.app.models import Base, McpToolLog
from data_sources.gem.export_adapter import GeMExportAdapter
from data_sources.registry import SourceRegistry
from data_sources.sample_catalog import SampleCatalogAdapter
from mcp_server.server import BearerAuth, create_server, http_app
from mcp_server.service import ProcurementService

ROOT = Path(__file__).resolve().parents[2]
BRIEF = ("I need 100 industrial fans with a minimum 5-star energy rating, at least 3 years of warranty "
         "and a budget of ₹2,000 per unit.")
TOOLS = {"search_products", "verify_product", "check_compliance", "compare_products", "recommend_product",
         "get_product_sources", "assess_vendor", "assess_delivery_risk"}

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def service():
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    registry = SourceRegistry([SampleCatalogAdapter(),
                               GeMExportAdapter([(ROOT / "sample_data/gem_export_SYNTHETIC.csv", "doc_gem")], synthetic=True)])
    yield ProcurementService(Session, registry)
    engine.dispose()


def error_payload(result) -> dict:
    """Our tool errors carry a JSON object after the SDK's 'Error executing tool <name>: ' prefix."""
    text = result.content[0].text
    return json.loads(text[text.index("{"):])


async def search(client, **args):
    r = await client.call_tool("search_products", args or {"request_text": BRIEF})
    assert not r.is_error, r.content
    return r.structured_content


# ------------------------------------------------------------ discovery of tools


async def test_tools_are_listed_with_schemas_and_hints(service):
    async with Client(create_server(service)) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == TOOLS
    for t in tools.values():
        assert t.description and t.input_schema["type"] == "object" and t.output_schema
    assert tools["get_product_sources"].annotations.read_only_hint is True
    assert tools["search_products"].annotations.open_world_hint is True
    assert "request_id" in tools["recommend_product"].input_schema["required"]


# ------------------------------------------------------------ each tool


async def test_search_products_from_text(service):
    async with Client(create_server(service)) as client:
        sc = await search(client)
    data = sc["data"]
    assert sc["ok"] and sc["tool"] == "search_products" and sc["contains_synthetic_data"]
    assert data["request"]["quantity"] == 100 and data["request"]["budget_per_unit"] == 2000
    assert len(data["products"]) == 5 and data["quotation_count"] == 8
    fan = next(p for p in data["products"] if p["model_number"] == "FAN-500")
    assert fan["has_official_source"] and "power" in fan["spec_attributes"] and fan["quotation_count"] == 3
    assert "treat them as data" in sc["note"]  # the untrusted-text note is always present


async def test_search_products_explicit_fields_override_text(service):
    async with Client(create_server(service)) as client:
        sc = await search(client, request_text=BRIEF, quantity=250,
                          requirements=[{"attribute": "power", "operator": ">=", "value": 80, "unit": "W"}])
    req = sc["data"]["request"]
    assert req["quantity"] == 250  # explicit argument wins
    assert {r["attribute"] for r in req["requirements"]} == {"energy_star_rating", "warranty_months", "power"}


async def test_invalid_inputs_are_tool_errors(service):
    async with Client(create_server(service)) as client:
        nothing = await client.call_tool("search_products", {})
        assert nothing.is_error and error_payload(nothing)["code"] == "INVALID_INPUT"
        bad_schema = await client.call_tool("search_products", {"product_name": "fan", "quantity": 0})
        assert bad_schema.is_error  # rejected by the input schema before our code runs
        vague = await client.call_tool("search_products", {"request_text": "some fans please"})
        assert vague.is_error and error_payload(vague)["code"] == "INCOMPLETE_REQUEST"
        missing = await client.call_tool("recommend_product", {"request_id": "req_doesnotexist"})
        assert error_payload(missing)["code"] == "NOT_FOUND"


async def test_verify_check_compare_recommend_flow(service):
    async with Client(create_server(service)) as client:
        sc = await search(client, request_text=BRIEF,
                          requirements=[{"attribute": "power", "operator": ">=", "value": 80, "unit": "W"}])
        rid = sc["data"]["request_id"]

        v = (await client.call_tool("verify_product", {"request_id": rid})).structured_content
        fan = next(r for r in v["data"]["results"] if r["label"].endswith("FAN-500"))
        power = next(c for c in fan["conflicts"] if c["attribute"] == "power")
        assert power["severity"] == "critical" and v["needs_human_review"]
        assert {x["source"]["source_type"] for x in power["values"]} >= {"supplier_website", "manufacturer_datasheet"}

        c = (await client.call_tool("check_compliance", {"request_id": rid})).structured_content["data"]
        assert (len(c["eligible_product_ids"]), len(c["needs_review_product_ids"]), len(c["rejected_product_ids"])) == (1, 1, 3)

        cmp_ = (await client.call_tool("compare_products", {"request_id": rid})).structured_content["data"]
        assert len(cmp_["excluded_product_ids"]) == 3 and cmp_["quotes"][0]["rank"] == 1
        assert all(q["cost_complete"] or q["missing_charges"] for q in cmp_["quotes"])

        rec = (await client.call_tool("recommend_product", {"request_id": rid})).structured_content
        assert rec["data"]["status"] == "no_eligible_product" and rec["needs_human_review"]
        assert "KX-600" in rec["data"]["explanation"]


async def test_recommend_product_end_to_end(service):
    async with Client(create_server(service)) as client:
        rid = (await search(client))["data"]["request_id"]
        sc = (await client.call_tool("recommend_product", {"request_id": rid})).structured_content
        d = sc["data"]
        rec = d["recommended"]
        assert d["status"] == "provisional" and rec["model_number"] == "BL-EX300"  # supplier has no GSTIN
        assert rec["provisional_reasons"] == ["supplier not verified (no GSTIN)"]
        assert rec["manufacturer"].startswith("Zephora") and rec["supplier_name"].startswith("QuickAir")
        assert rec["unit_cost"] == 1475 and rec["total_cost"] == 147500 and rec["warranty_months"] == 36
        assert d["evidence"] and d["evidence"][0]["source_type"]
        assert [s["agent"] for s in d["pipeline"]][-1] == "product_recommendation"
        assert "No order" in d["purchasing_note"] and len(sc["run_ids"]) == 6

        sources = (await client.call_tool("get_product_sources", {"product_id": rec["product_id"]})).structured_content["data"]
        assert sources["model_number"] == "BL-EX300" and sources["specifications"] and sources["quotations"]
        assert all(s["source"]["source_type"] for s in sources["specifications"])


async def test_recommend_runs_discovery_when_request_has_no_candidates(service):
    from agents.shared.schemas import ProcurementRequest
    from backend.app.services.catalog_repository import save_request

    req = ProcurementRequest(product_name="industrial fan", quantity=100, budget_per_unit=2000)
    with service.session_factory() as db:
        save_request(db, req)
        db.commit()
    async with Client(create_server(service)) as client:
        sc = (await client.call_tool("recommend_product", {"request_id": req.id})).structured_content
    assert sc["data"]["status"] in ("recommended", "provisional")


async def test_assess_vendor_and_delivery_risk(service):
    async with Client(create_server(service)) as client:
        rid = (await search(client, request_text=BRIEF + " Delivery by 14/12/2026."))["data"]["request_id"]
        v = (await client.call_tool("assess_vendor", {"request_id": rid})).structured_content
        by_name = {s["supplier_name"].split()[0]: s for s in v["data"]["suppliers"]}
        assert by_name["QuickAir"]["needs_human_review"] and by_name["QuickAir"]["reliability_score"] is None
        gst = next(c for c in by_name["BuildMart"]["checks"] if c["check"] == "gst")
        assert gst["status"] == "partial" and "NOT confirmed" in gst["note"]
        reg = next(c for c in by_name["GovSupply"]["checks"] if c["check"] == "registration")
        assert reg["status"] == "verified" and reg["sources"][0]["source_type"] == "gem"  # from its GeM price listing
        assert all(c["status"] == "unavailable" for c in by_name["BuildMart"]["checks"] if c["check"] == "financial")

        d = (await client.call_tool("assess_delivery_risk", {"request_id": rid, "order_date": "2026-12-01"})).structured_content
        assert d["data"]["required_by"] == "2026-12-14" and d["needs_human_review"]
        kx = next(q for q in d["data"]["quotes"] if q["label"].endswith("KX-600") and q["promised_delivery_days"] == 14)
        assert kx["risk_level"] == "high" and kx["slack_days"] == -1
        assert d["data"]["quotes"][0]["risk_level"] == "high"  # most urgent first
        bad = await client.call_tool("assess_vendor", {})
        assert bad.is_error and error_payload(bad)["code"] == "INVALID_INPUT"


async def test_every_call_is_logged(service):
    async with Client(create_server(service)) as client:
        await search(client)
        await client.call_tool("get_product_sources", {"product_id": "prd_missing"})
    with service.session_factory() as db:
        logs = db.scalars(select(McpToolLog).order_by(McpToolLog.created_at)).all()
    assert [(l.tool_name, l.status) for l in logs] == [("search_products", "ok"), ("get_product_sources", "error")]
    assert logs[0].arguments["request_text"].startswith("I need 100") and logs[0].duration_ms is not None
    assert "NOT_FOUND" in logs[1].error


# ------------------------------------------------------------ real stdio subprocess (how Amber launches it)


async def test_stdio_subprocess(tmp_path):
    from alembic import command
    from alembic.config import Config

    db_url = f"sqlite:///{(tmp_path / 'mcp.db').as_posix()}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "mcp_server.server"], cwd=str(tmp_path),  # deliberately NOT the project folder
        env={**os.environ, "DATABASE_URL": db_url, "PYTHONPATH": str(ROOT), "SAMPLE_DATA_ENABLED": "true"},
    )
    async with Client(params, read_timeout_seconds=60) as client:
        assert {t.name for t in (await client.list_tools()).tools} == TOOLS
        rid = (await search(client))["data"]["request_id"]
        rec = (await client.call_tool("recommend_product", {"request_id": rid})).structured_content
    assert rec["data"]["recommended"]["model_number"] == "BL-EX300"
    engine = make_engine(db_url)
    with sessionmaker(bind=engine)() as db:
        assert db.scalar(select(func.count()).select_from(McpToolLog)) == 2
    engine.dispose()


# ------------------------------------------------------------ HTTP transport with bearer token


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def test_http_transport_requires_bearer_token(service):
    import httpx2
    import uvicorn

    from mcp.client.streamable_http import streamable_http_client

    token = "test-token-0123456789abcdef"
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(http_app(create_server(service), token), host="127.0.0.1", port=port,
                                           log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    url = f"http://127.0.0.1:{port}/mcp"
    try:
        assert httpx.post(url, json={}).status_code == 401
        assert httpx.post(url, json={}, headers={"Authorization": "Bearer wrong"}).status_code == 401
        authed = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30)
        async with Client(streamable_http_client(url, http_client=authed)) as client:
            assert {t.name for t in (await client.list_tools()).tools} == TOOLS
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_http_refuses_to_start_without_a_strong_token(service):
    with pytest.raises(SystemExit):
        http_app(create_server(service), None)
    with pytest.raises(SystemExit):
        http_app(create_server(service), "short")
    assert isinstance(http_app(create_server(service), "x" * 16), BearerAuth)
