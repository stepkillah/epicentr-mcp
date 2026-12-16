"""Index of the shop's own product pages, built from its public product sitemap.

Category pages show one page of a shelf, so a specific model ("угломер NEO
72-225") or an item filed on an unexpected shelf (a damper tape under car
goods) is easy to miss there. Product URLs carry the product name, so the
sitemap lets us look the item up directly, still without the site's /search/
pages. Only URLs are stored; price and stock come from the product page.

The index is large (hundreds of thousands of URLs), so it is downloaded in the
background and cached on disk for a week.
"""

from __future__ import annotations

import asyncio
import re
import time

from .catalog import CACHE_DIR
from .http import client
from .text import _stem, aliases_for, token_hit, tokens

SITEMAP = "https://epicentrk.ua/upload/sitemap/new/products_ep/products_main_ru.xml"
CACHE_FILE = CACHE_DIR / "products.txt"
CACHE_MAX_AGE = 7 * 24 * 3600

_LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")
_SLUG_RE = re.compile(r"https://epicentrk\.ua/shop/([^/<\s]+)\.html")

_slugs: list[str] | None = None
_task: asyncio.Task | None = None


def _fresh() -> bool:
    return CACHE_FILE.exists() and time.time() - CACHE_FILE.stat().st_mtime < CACHE_MAX_AGE


async def refresh() -> int:
    """Download the product sitemap and rewrite the cache. Takes about a minute."""
    global _slugs
    index = await client.get(SITEMAP, allow_any_path=True, cache=False)
    found: set[str] = set()
    for part in _LOC_RE.findall(index):
        try:
            xml = await client.get(part, allow_any_path=True, cache=False)
        except Exception as e:  # keep what the other parts gave us
            print(f"[epicentr-mcp] product sitemap {part} failed: {e}", file=__import__("sys").stderr, flush=True)
            continue
        found.update(_SLUG_RE.findall(xml))
    if found:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text("\n".join(sorted(found)), "utf-8")
        _slugs = sorted(found)
    return len(found)


def ensure_loading() -> None:
    """Start loading the index in the background if it isn't in memory yet."""
    global _task
    if _slugs is not None or (_task is not None and not _task.done()):
        return

    async def _load() -> None:
        global _slugs
        if _fresh():
            _slugs = await asyncio.to_thread(lambda: CACHE_FILE.read_text("utf-8").split("\n"))
        else:
            await refresh()

    _task = asyncio.get_running_loop().create_task(_load())


async def ready(wait: float = 0.0) -> bool:
    ensure_loading()
    if _slugs is None and wait > 0 and _task is not None:
        try:
            await asyncio.wait_for(asyncio.shield(_task), wait)
        except Exception:
            pass
    return _slugs is not None


def _slug_forms(q: str) -> list[list[str]]:
    """Ways a query token can appear among a slug's dash-separated parts."""
    if not q[0].isdigit():
        return []
    forms = [[q]]
    if "x" in q:  # 4x50 -> "4x50", "4kh50", "4-50"
        forms += [[q.replace("x", "kh")], [q.replace("x", "h")], q.split("x")]
    if "." in q:  # 3.5 -> "3-5", 4.2x19 -> "4-2x19"
        forms += [[p for part in f for p in part.split(".")] for f in list(forms)]
    return forms


def _contains(parts: list[str], seq: list[str]) -> bool:
    n = len(seq)
    if n == 1:
        return seq[0] in parts
    return any(parts[i:i + n] == seq for i in range(len(parts) - n + 1))


def _score(q: list[str], slug: str) -> tuple[float, float]:
    """(share of all query tokens, share of its words) found in a product URL."""
    parts = slug.split("-")
    hits = word_hits = words = 0
    for t in q:
        if t[0].isdigit():
            if any(_contains(parts, f) for f in _slug_forms(t)):
                hits += 1
            continue
        words += 1
        if token_hit(t, parts) or any(token_hit(a, parts) for a in aliases_for(t)):
            hits += 1
            word_hits += 1
    return hits / len(q), (word_hits / words if words else 0.0)


def search_slugs(query: str, slugs: list[str], limit: int = 5) -> list[dict]:
    q = tokens(query)
    words = [t for t in q if not t[0].isdigit()]
    if not q or not words:
        return []
    stems = {_stem(a) for t in words for a in (t, *aliases_for(t))}
    need = 1.0 if len(q) == 1 else 0.5
    ranked = []
    for slug in slugs:
        if not any(st in slug for st in stems):
            continue  # cheap pre-filter over the whole index
        s, w = _score(q, slug)
        if s >= need:
            ranked.append((s, w, slug))
    # Same score: the one that has the words beats the one that has the numbers.
    ranked.sort(key=lambda r: (-r[0], -r[1], len(r[2])))
    return [
        {
            "url": f"https://epicentrk.ua/shop/{slug}.html",
            "words": slug.replace("-", " ").strip(),
            "score": round(s, 2),
            "words_share": round(w, 2),
        }
        for s, w, slug in ranked[:limit]
    ]


async def search(query: str, limit: int = 5) -> list[dict]:
    if not await ready():
        return []
    return await asyncio.to_thread(search_slugs, query, _slugs or [], limit)
