"""SourceRegistry: holds all adapters and queries them together.

New providers are added by writing an adapter and registering it here.
Nothing else in the system has to change.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from backend.app.core.config import Settings, settings as default_settings

from .base import SourceAdapter, SourceQuery, SourceResult
from .gem.export_adapter import GeMExportAdapter
from .http import SafeFetcher
from .manufacturers.website import ManufacturerWebsiteAdapter
from .sample_catalog import SampleCatalogAdapter
from .suppliers.website import SupplierWebsiteAdapter
from .web_search.search import BraveSearchAdapter, TavilySearchAdapter

SAMPLE_DIR = Path(__file__).resolve().parents[1] / "sample_data"


class SourceRegistry:
    def __init__(self, adapters: list[SourceAdapter] | None = None):
        self.adapters: list[SourceAdapter] = list(adapters or [])

    def register(self, adapter: SourceAdapter) -> None:
        self.adapters.append(adapter)

    def status(self) -> list[dict]:
        return [{"name": a.name, "source_type": a.source_type.value, "available": a.is_available()} for a in self.adapters]

    def search_all(self, query: SourceQuery, only: set[str] | None = None) -> list[SourceResult]:
        """Run every available adapter in parallel; each failure stays inside its own result."""
        chosen = [a for a in self.adapters if a.is_available() and (only is None or a.name in only)]
        if not chosen:
            return []
        with ThreadPoolExecutor(max_workers=min(8, len(chosen))) as pool:
            return list(pool.map(lambda a: a.search(query), chosen))


def build_default_registry(cfg: Settings = default_settings, fetcher: SafeFetcher | None = None) -> SourceRegistry:
    fetcher = fetcher or SafeFetcher()
    registry = SourceRegistry([ManufacturerWebsiteAdapter(fetcher), SupplierWebsiteAdapter(fetcher)])

    gem_dir = Path(cfg.gem_export_dir)
    real_exports = sorted([*gem_dir.glob("*.csv"), *gem_dir.glob("*.xlsx")]) if gem_dir.exists() else []
    if real_exports:
        registry.register(GeMExportAdapter([(p, f"gemfile_{p.stem}"[:32]) for p in real_exports]))

    if cfg.sample_data_enabled:
        registry.register(SampleCatalogAdapter())
        sample_gem = SAMPLE_DIR / "gem_export_SYNTHETIC.csv"
        adapter = GeMExportAdapter([(sample_gem, "doc_sample_gem")], synthetic=True)
        adapter.name = "gem_export_sample"
        registry.register(adapter)

    if cfg.search_provider == "tavily":
        registry.register(TavilySearchAdapter(cfg.tavily_api_key))
    elif cfg.search_provider == "brave":
        registry.register(BraveSearchAdapter(cfg.brave_api_key))
    return registry
