"""Rate limiting middleware."""
import pytest
from fastapi.testclient import TestClient

from backend.app.core.config import settings
from backend.app.main import app

AUTH = {"X-API-Key": settings.api_key}


@pytest.fixture
def limited(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_per_minute", 5)
    monkeypatch.setattr(settings, "rate_limit_heavy_per_minute", 2)
    # a fresh app instance stack so counters from other tests don't leak in
    app.middleware_stack = None
    with TestClient(app) as client:
        yield client
    app.middleware_stack = None


def test_general_limit_returns_429_with_retry_after(limited):
    codes = [limited.get("/api/v1/sources", headers=AUTH).status_code for _ in range(7)]
    assert codes[:5] == [200] * 5 and codes[5:] == [429, 429]
    r = limited.get("/api/v1/sources", headers=AUTH)
    assert r.json()["detail"]["code"] == "RATE_LIMITED" and int(r.headers["retry-after"]) >= 1


def test_heavy_endpoints_have_a_stricter_limit(limited):
    codes = [limited.post("/api/v1/requests/parse", json={"text": "100 industrial fans"}, headers=AUTH).status_code
             for _ in range(3)]
    assert codes == [200, 200, 429]


def test_clients_are_counted_separately_and_health_is_exempt(limited):
    for _ in range(5):
        limited.get("/api/v1/sources", headers=AUTH)
    assert limited.get("/api/v1/sources", headers=AUTH).status_code == 429
    assert limited.get("/api/v1/sources", headers={"X-API-Key": "another-client"}).status_code == 401  # not 429
    assert all(limited.get("/health").status_code == 200 for _ in range(10))


def test_can_be_disabled(limited, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    assert all(limited.get("/api/v1/sources", headers=AUTH).status_code == 200 for _ in range(8))
