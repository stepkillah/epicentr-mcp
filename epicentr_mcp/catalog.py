"""Category index built from the site's public sitemaps (listed in robots.txt).

We use it instead of the site's /search/ pages, which robots.txt disallows.
The index is cached on disk for a week.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

from .http import client
from .text import STOPWORDS, score, tokens

SITEMAPS = [
    "https://epicentrk.ua/upload/sitemap/new/section/section.xml",
    "https://epicentrk.ua/upload/sitemap/new/seofilters/seofilters_ru.xml",
]
CACHE_DIR = Path(os.environ.get("EPICENTR_CACHE_DIR", Path.home() / ".cache" / "epicentr-mcp"))
CACHE_FILE = CACHE_DIR / "categories.json"
CACHE_MAX_AGE = 7 * 24 * 3600

_LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")


def _canonical(url: str) -> str | None:
    p = urlparse(url)
    path = p.path
    if path.startswith("/ua/"):
        path = path[3:]
    if not path.startswith("/shop/") or path.endswith(".html"):
        return None
    if not path.endswith("/"):
        path += "/"
    return "https://epicentrk.ua" + path


def _label(url: str) -> str:
    path = urlparse(url).path.strip("/").split("/")[1:]  # drop "shop"
    parts = [p for p in path if p != "fs"]
    return " / ".join(p.replace("-", " ") for p in parts)


async def _collect(url: str, out: set[str], depth: int = 0) -> None:
    xml = await client.get(url, allow_any_path=True)
    locs = _LOC_RE.findall(xml)
    if "<sitemapindex" in xml[:2000] and depth < 3:
        for loc in locs:
            # Skip Ukrainian duplicates when a Russian one exists; regions too.
            if "region" in loc:
                continue
            await _collect(loc, out, depth + 1)
        return
    for loc in locs:
        c = _canonical(loc)
        if c:
            out.add(c)


async def load(force: bool = False) -> list[dict]:
    if not force and CACHE_FILE.exists() and time.time() - CACHE_FILE.stat().st_mtime < CACHE_MAX_AGE:
        return json.loads(CACHE_FILE.read_text("utf-8"))
    urls: set[str] = set()
    for sm in SITEMAPS:
        try:
            await _collect(sm, urls)
        except Exception as e:  # keep whatever we got from other sitemaps
            print(f"[epicentr-mcp] sitemap {sm} failed: {e}", flush=True)
    items = []
    for u in sorted(urls):
        label = _label(u)
        items.append({"url": u, "label": label, "tokens": tokens(label)})
    if items:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(json.dumps(items, ensure_ascii=False), "utf-8")
    return items


async def match(query: str, limit: int = 5) -> list[dict]:
    """Best category/filter pages for a free-text query."""
    q = tokens(query)
    if not q:
        return []
    ranked = []
    for item in await load():
        s = score(q, item["label"])
        if s <= 0:
            continue
        cat_tokens = [t for t in item["tokens"] if t not in STOPWORDS]
        # Prefer pages whose own words are mostly covered by the query
        # (shurupy/fs/tip-shurup-po-derevu beats a long unrelated filter page).
        coverage = score(cat_tokens, query) if cat_tokens else 0
        ranked.append((s + 0.4 * coverage, item))
    ranked.sort(key=lambda r: (-r[0], len(r[1]["url"])))
    return [{"url": it["url"], "label": it["label"], "score": round(sc, 2)} for sc, it in ranked[:limit]]
