"""Optional web search through official search APIs (Tavily or Brave).

Search results are LEADS (URLs + snippets), not facts. A lead becomes a product
only after its page is fetched and parsed by a website adapter.
"""
from __future__ import annotations

import httpx

from agents.shared.schemas import AgentError, SourceEvidence, SourceType

from ..base import SourceAdapter, SourceLead, SourceQuery, SourceResult


class _SearchApiAdapter(SourceAdapter):
    source_type = SourceType.WEB_SEARCH

    def __init__(self, api_key: str | None, client: httpx.Client | None = None):
        self.api_key = api_key
        self.client = client or httpx.Client(timeout=15.0)

    def is_available(self) -> bool:
        return bool(self.api_key)

    def build_query(self, query: SourceQuery) -> str:
        parts = [query.text, query.manufacturer, query.model_number, "specifications datasheet"]
        return " ".join(p for p in parts if p)

    def _lead(self, url: str, title: str | None, snippet: str | None) -> SourceLead | None:
        if not url.startswith(("http://", "https://")):
            return None
        return SourceLead(
            url=url, title=(title or "")[:300] or None, snippet=(snippet or "")[:500] or None,
            evidence=SourceEvidence(source_type=SourceType.WEB_SEARCH, url=url, excerpt=(snippet or "")[:300] or None),
        )

    def _search(self, query: SourceQuery) -> SourceResult:
        result = SourceResult(adapter=self.name)
        if not self.is_available():
            result.errors.append(AgentError(code="NOT_CONFIGURED", message=f"{self.name}: no API key set"))
            return result
        try:
            for url, title, snippet in self.call_api(self.build_query(query), query.max_results):
                lead = self._lead(url, title, snippet)
                if lead:
                    result.leads.append(lead)
        except httpx.HTTPStatusError as exc:
            result.errors.append(AgentError(code="SEARCH_API_ERROR", message=f"status {exc.response.status_code}",
                                            retryable=exc.response.status_code >= 500))
        except httpx.HTTPError as exc:
            result.errors.append(AgentError(code="SEARCH_API_ERROR", message=type(exc).__name__, retryable=True))
        return result

    def call_api(self, q: str, n: int) -> list[tuple[str, str | None, str | None]]:  # pragma: no cover
        raise NotImplementedError


class TavilySearchAdapter(_SearchApiAdapter):
    name = "web_search_tavily"

    def call_api(self, q, n):
        resp = self.client.post(
            "https://api.tavily.com/search",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"query": q, "max_results": min(n, 20), "search_depth": "basic"},
        )
        resp.raise_for_status()
        return [(r.get("url", ""), r.get("title"), r.get("content")) for r in resp.json().get("results", [])]


class BraveSearchAdapter(_SearchApiAdapter):
    name = "web_search_brave"

    def call_api(self, q, n):
        resp = self.client.get(
            "https://api.search.brave.com/res/v1/web/search",
            headers={"X-Subscription-Token": self.api_key or "", "Accept": "application/json"},
            params={"q": q, "count": min(n, 20)},
        )
        resp.raise_for_status()
        results = resp.json().get("web", {}).get("results", [])
        return [(r.get("url", ""), r.get("title"), r.get("description")) for r in results]
