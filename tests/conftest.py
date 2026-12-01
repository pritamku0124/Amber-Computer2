"""Shared test setup."""
import pytest


@pytest.fixture(autouse=True)
def fresh_rate_limiter():
    """Each test gets new rate-limit counters, so tests can't make each other fail with 429."""
    from backend.app.main import app

    app.middleware_stack = None  # FastAPI rebuilds the middleware (and the limiter) on next use
    yield
    app.middleware_stack = None
