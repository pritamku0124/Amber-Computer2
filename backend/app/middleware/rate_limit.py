"""Rate limiting: a sliding one-minute window per client, as pure-ASGI middleware.

Why: one client (or a leaked key) must not be able to flood the API, and the heavy
endpoints that run every agent or parse uploads cost far more than a read.

* Client identity = a hash of the X-API-Key (or the IP address when there is no key).
* Two buckets per client: all requests, and "heavy" requests (POST .../run, /discover,
  /recommend, /documents, /parse). Limits come from settings and are read on every
  call, so they can be changed (and tested) without restarting.
* Over the limit -> 429 with a Retry-After header. /health is never limited.

Limitation: counters live in this process's memory. With several worker processes or
servers, use a shared store (e.g. Redis) instead.
"""
from __future__ import annotations

import hashlib
import json
import time
from collections import defaultdict, deque

from backend.app.core.config import settings

HEAVY_SUFFIXES = ("/run", "/discover", "/recommend", "/documents", "/parse")
WINDOW_S = 60.0


class RateLimiter:
    def __init__(self, app):
        self.app = app
        self.hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    @staticmethod
    def _client(scope) -> str:
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        key = headers.get("x-api-key")
        if key:
            return "key:" + hashlib.sha256(key.encode()).hexdigest()[:16]  # never keep the raw key
        client = scope.get("client") or ("unknown", 0)
        return f"ip:{client[0]}"

    def _allow(self, bucket: tuple[str, str], limit: int, now: float) -> float | None:
        """None if allowed (and records the hit); otherwise seconds until a slot frees up."""
        q = self.hits[bucket]
        while q and now - q[0] >= WINDOW_S:
            q.popleft()
        if len(q) >= limit:
            return WINDOW_S - (now - q[0])
        q.append(now)
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not settings.rate_limit_enabled or scope.get("path") == "/health":
            await self.app(scope, receive, send)
            return
        client, now = self._client(scope), time.monotonic()
        path, method = scope.get("path", ""), scope.get("method", "GET")
        wait = self._allow((client, "all"), settings.rate_limit_per_minute, now)
        if wait is None and method == "POST" and path.endswith(HEAVY_SUFFIXES):
            wait = self._allow((client, "heavy"), settings.rate_limit_heavy_per_minute, now)
        if wait is not None:
            retry = max(1, int(wait) + 1)
            body = json.dumps({"detail": {"code": "RATE_LIMITED",
                                          "message": f"too many requests; retry in {retry} s"}}).encode()
            await send({"type": "http.response.start", "status": 429,
                        "headers": [(b"content-type", b"application/json"), (b"retry-after", str(retry).encode())]})
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)
