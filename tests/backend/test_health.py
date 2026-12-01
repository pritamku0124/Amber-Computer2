from fastapi.testclient import TestClient

from backend.app.main import app

client = TestClient(app)


def test_health_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] in {"sqlite", "postgresql+psycopg"}


def test_health_never_leaks_database_credentials():
    body = client.get("/health").json()
    assert "@" not in body["database"]
