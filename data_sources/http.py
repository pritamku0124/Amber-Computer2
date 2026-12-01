"""SafeFetcher: the ONLY way source adapters download web pages.

Protections:
* http/https only.
* SSRF guard: refuses hosts that resolve to private/loopback/link-local addresses
  (so a malicious URL can't make our server read internal services).
* robots.txt is respected (RFC 9309: 4xx = allowed, 5xx/unreachable = disallowed).
* Redirects are followed manually (max 3) and every hop is re-checked.
* Size limit, timeout, content-type allow-list, per-host politeness delay.
* Generic User-Agent: no personal data is sent.
"""
from __future__ import annotations

import ipaddress
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "ProcurementIntelligenceBot/0.1 (research prototype; respects robots.txt)"
ALLOWED_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "text/plain", "application/pdf", "application/json")


class FetchError(Exception):
    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


@dataclass
class FetchedDocument:
    url: str  # what was requested
    final_url: str  # after redirects
    status: int
    content_type: str
    content: bytes
    fetched_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    @property
    def is_pdf(self) -> bool:
        return self.content_type == "application/pdf"


Resolver = Callable[[str], list[str]]


def system_resolver(host: str) -> list[str]:
    try:
        return list({info[4][0] for info in socket.getaddrinfo(host, None)})
    except socket.gaierror as exc:
        raise FetchError("DNS_FAILURE", f"cannot resolve {host}", retryable=True) from exc


class SafeFetcher:
    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        resolver: Resolver = system_resolver,
        max_bytes: int = 5 * 1024 * 1024,
        timeout: float = 15.0,
        min_interval_s: float = 1.0,
        respect_robots: bool = True,
        max_redirects: int = 3,
    ):
        self.client = client or httpx.Client(timeout=timeout)
        self.resolver = resolver
        self.max_bytes = max_bytes
        self.min_interval_s = min_interval_s
        self.respect_robots = respect_robots
        self.max_redirects = max_redirects
        self._robots: dict[str, RobotFileParser | None] = {}  # None = disallow all
        self._last_hit: dict[str, float] = {}

    # ------------------------------------------------------------- checks

    def _check_url(self, url: str) -> None:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            raise FetchError("BLOCKED_SCHEME", f"only http/https allowed, got {parts.scheme!r}")
        if not parts.hostname:
            raise FetchError("INVALID_URL", f"no host in {url!r}")
        for ip in self.resolver(parts.hostname):
            addr = ipaddress.ip_address(ip)
            if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved or addr.is_multicast:
                raise FetchError("BLOCKED_PRIVATE_ADDRESS", f"{parts.hostname} resolves to non-public address {ip}")

    def _robots_allows(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            parser: RobotFileParser | None = RobotFileParser()
            try:
                resp = self.client.get(origin + "/robots.txt", headers={"User-Agent": USER_AGENT})
                if resp.status_code >= 500:
                    parser = None
                elif resp.status_code >= 400:
                    parser.parse([])  # no robots.txt = everything allowed
                else:
                    parser.parse(resp.text.splitlines())
            except httpx.HTTPError:
                parser = None
            self._robots[origin] = parser
        parser = self._robots[origin]
        return parser is not None and parser.can_fetch(USER_AGENT, url)

    def _politeness_wait(self, host: str) -> None:
        last = self._last_hit.get(host)
        if last is not None:
            wait = self.min_interval_s - (time.monotonic() - last)
            if wait > 0:
                time.sleep(wait)
        self._last_hit[host] = time.monotonic()

    # ------------------------------------------------------------- fetch

    def fetch(self, url: str) -> FetchedDocument:
        current = url
        for _hop in range(self.max_redirects + 1):
            self._check_url(current)
            if not self._robots_allows(current):
                raise FetchError("ROBOTS_DISALLOWED", f"robots.txt disallows {current}")
            self._politeness_wait(urlsplit(current).hostname or "")
            try:
                with self.client.stream(
                    "GET", current, headers={"User-Agent": USER_AGENT}, follow_redirects=False
                ) as resp:
                    if resp.is_redirect:
                        current = urljoin(current, resp.headers.get("location", ""))
                        continue
                    if resp.status_code in (401, 403):
                        raise FetchError("ACCESS_DENIED", f"{current} returned {resp.status_code}; not bypassing")
                    if resp.status_code == 429 or resp.status_code >= 500:
                        raise FetchError("HTTP_ERROR", f"{current} returned {resp.status_code}", retryable=True)
                    if resp.status_code >= 400:
                        raise FetchError("HTTP_ERROR", f"{current} returned {resp.status_code}")
                    ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                    if ctype not in ALLOWED_CONTENT_TYPES:
                        raise FetchError("UNSUPPORTED_CONTENT", f"content-type {ctype!r} not allowed")
                    body = bytearray()
                    for chunk in resp.iter_bytes():
                        body.extend(chunk)
                        if len(body) > self.max_bytes:
                            raise FetchError("TOO_LARGE", f"{current} exceeds {self.max_bytes} bytes")
                    return FetchedDocument(url, current, resp.status_code, ctype, bytes(body))
            except httpx.TimeoutException as exc:
                raise FetchError("TIMEOUT", f"timed out fetching {current}", retryable=True) from exc
            except httpx.HTTPError as exc:
                raise FetchError("NETWORK_ERROR", f"{type(exc).__name__} fetching {current}", retryable=True) from exc
        raise FetchError("TOO_MANY_REDIRECTS", f"more than {self.max_redirects} redirects from {url}")
