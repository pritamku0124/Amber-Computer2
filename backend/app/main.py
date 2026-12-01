"""FastAPI entry point.

Run (from the repo root):
    .\\.venv\\Scripts\\python.exe -m uvicorn backend.app.main:app --reload
Then open http://127.0.0.1:8000/docs for the interactive API docs.
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api import documents as documents_api
from backend.app.api import requests as requests_api
from backend.app.api import sources as sources_api
from backend.app.api import views as views_api
from backend.app.core.config import settings
from backend.app.middleware.rate_limit import RateLimiter

app = FastAPI(
    title="Procurement Intelligence API",
    version="0.1.0",
    description="Multi-agent procurement intelligence for construction companies. "
    "All /api/v1 endpoints need an `X-API-Key` header.",
)
app.include_router(requests_api.router)
app.include_router(sources_api.router)
app.include_router(documents_api.router)
app.include_router(views_api.router)

# Browsers block cross-origin calls unless the API allows them. In development the Vite proxy
# makes this unnecessary, but a separately hosted frontend needs it.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["X-API-Key", "Content-Type"],
)
# Added last = runs first: over-limit requests are refused before any other work.
app.add_middleware(RateLimiter)


@app.get("/health", tags=["system"])
def health() -> dict:
    """Liveness check: confirms the API is up and shows non-secret config."""
    return {
        "status": "ok",
        "environment": settings.app_env,
        "database": settings.database_url.split(":", 1)[0],  # scheme only, never credentials
        "llm_provider": settings.llm_provider,
        "search_provider": settings.search_provider,
    }
