"""Shared FastAPI dependencies. Tests swap these out with `app.dependency_overrides`."""
from __future__ import annotations

import hmac
from functools import lru_cache

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader

from agents.shared.llm import LLMClient, get_llm
from backend.app.core.config import settings
from backend.app.database.session import SessionLocal, get_db  # noqa: F401  (re-exported)
from data_sources.registry import SourceRegistry, build_default_registry

# Declared as a security scheme (not a plain header), so the /docs page shows ONE "Authorize" button
# instead of an X-API-Key field on every endpoint.
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False,
                              description="The API_KEY value from your .env file (development default: change-me-dev-key)")


def require_api_key(x_api_key: str | None = Security(api_key_header)) -> None:
    """Simple shared-key auth for a hackathon backend (constant-time comparison)."""
    if not x_api_key or not hmac.compare_digest(x_api_key, settings.api_key):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing or invalid X-API-Key header")


@lru_cache
def _registry() -> SourceRegistry:
    return build_default_registry()


def get_registry() -> SourceRegistry:
    return _registry()


def get_llm_client() -> LLMClient | None:
    return get_llm()


def get_session_factory():
    return SessionLocal


Authenticated = Depends(require_api_key)
