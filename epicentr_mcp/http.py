"""Polite HTTP client for epicentrk.ua.

- One request at a time, at least MIN_INTERVAL seconds apart.
- Small in-memory cache so repeated lookups don't hit the site again.
- Refuses URLs that robots.txt disallows for everyone: /search/ pages and any
  URL with a query string (except the PAGEN_1 pagination robots.txt allows).
"""

from __future__ import annotations

import asyncio
import os
import time
from urllib.parse import parse_qs, urljoin, urlparse

import httpx

BASE = "https://epicentrk.ua"
MIN_INTERVAL = float(os.environ.get("EPICENTR_MIN_INTERVAL", "2.0"))
CACHE_TTL = float(os.environ.get("EPICENTR_CACHE_TTL", "900"))
USER_AGENT = os.environ.get(
    "EPICENTR_USER_AGENT",
    "Mozilla/5.0 (personal shopping helper; low volume) epicentr-mcp/0.1",
)

_ALLOWED_QUERY_KEYS = {"PAGEN_1"}
_DISALLOWED_PREFIXES = (
    "/search", "/ua/search", "/personal", "/ua/personal", "/basket",
    "/ua/basket", "/order", "/ua/order", "/api", "/b2b", "/bot",
)


class Blocked(ValueError):
    """Raised for URLs we deliberately don't fetch."""


def absolute(url: str) -> str:
    return urljoin(BASE + "/", url)


def check_allowed(url: str) -> str:
    url = absolute(url)
    p = urlparse(url)
    if p.netloc not in ("epicentrk.ua", "www.epicentrk.ua"):
        raise Blocked(f"only epicentrk.ua is supported, got {p.netloc}")
    if p.path.startswith(_DISALLOWED_PREFIXES):
        raise Blocked(f"robots.txt disallows {p.path}; use a category or product URL")
    if p.query:
        keys = set(parse_qs(p.query).keys())
        if not keys <= _ALLOWED_QUERY_KEYS:
            raise Blocked("robots.txt disallows URLs with query strings (except PAGEN_1)")
    return url


class Client:
    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        self._lock = asyncio.Lock()
        self._last = 0.0
        self._cache: dict[str, tuple[float, str]] = {}

    async def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept-Language": "ru-UA,ru;q=0.9,uk;q=0.8",
                },
                follow_redirects=True,
                timeout=30,
            )
        return self._client

    async def get(self, url: str, *, allow_any_path: bool = False, cache: bool = True) -> str:
        url = absolute(url) if allow_any_path else check_allowed(url)
        now = time.monotonic()
        hit = self._cache.get(url) if cache else None
        if hit and now - hit[0] < CACHE_TTL:
            return hit[1]
        async with self._lock:
            wait = MIN_INTERVAL - (time.monotonic() - self._last)
            if wait > 0:
                await asyncio.sleep(wait)
            client = await self._http()
            try:
                resp = await client.get(url)
            finally:
                self._last = time.monotonic()
        if resp.status_code == 429:
            raise RuntimeError("the site asked us to slow down (HTTP 429); try later")
        resp.raise_for_status()
        # A redirect may land on a disallowed URL (e.g. search); don't use it.
        if not allow_any_path:
            check_allowed(str(resp.url))
        if cache:  # big sitemap files are parsed once and not kept in memory
            self._cache[url] = (time.monotonic(), resp.text)
        return resp.text


client = Client()
