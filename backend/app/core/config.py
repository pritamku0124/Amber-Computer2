"""Application settings, loaded from environment variables / the `.env` file.

Every other module imports `settings` from here instead of reading os.environ
directly, so configuration lives in one place and is validated by Pydantic.

Relative paths (".env", "./procurement.db", "./storage/...") are resolved against the
PROJECT ROOT, not the current working directory. That matters when another program
(e.g. Amber launching the MCP server) starts us from a different folder.
"""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _absolute(path: str) -> str:
    p = Path(path)
    return str(p if p.is_absolute() else (PROJECT_ROOT / p).resolve())


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    api_key: str = "change-me-dev-key"
    mcp_api_key: str | None = None  # bearer token for the MCP server's HTTP transport
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]  # frontend dev server

    database_url: str = "sqlite:///./procurement.db"

    upload_dir: str = "./storage/uploads"
    max_upload_mb: int = 15

    llm_provider: Literal["none", "openai", "gemini", "anthropic"] = "none"
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-opus-5-5"
    search_provider: Literal["none", "tavily", "brave"] = "none"
    tavily_api_key: str | None = None
    brave_api_key: str | None = None

    # Data sources
    sample_data_enabled: bool = True  # synthetic, clearly-labelled demo catalogue
    gem_export_dir: str = "./storage/gem_exports"  # real GeM listing exports (CSV/XLSX)

    price_stale_after_days: int = 30

    # Rate limiting (per client, per minute)
    rate_limit_enabled: bool = True
    rate_limit_per_minute: int = 120  # all API requests
    rate_limit_heavy_per_minute: int = 20  # running agents, uploads, parsing

    @model_validator(mode="after")
    def _resolve_paths(self):
        prefix = "sqlite:///"
        if self.database_url.startswith(prefix) and not self.database_url.startswith(prefix + "/"):
            file = self.database_url[len(prefix):]
            if file and file != ":memory:" and not Path(file).is_absolute():
                self.database_url = prefix + Path(_absolute(file)).as_posix()
        self.upload_dir = _absolute(self.upload_dir)
        self.gem_export_dir = _absolute(self.gem_export_dir)
        return self


@lru_cache
def get_settings() -> Settings:
    """Cached so `.env` is read once per process."""
    return Settings()


settings = get_settings()
