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
from .text import CATEGORY_ALIASES, STOPWORDS, _stem, aliases_for, token_hit, tokens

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


def _split(url: str) -> tuple[list[str], list[str], list[str]]:
    """Tokens of the category itself, of its filters (after /fs/) and of brand filters."""
    path = urlparse(url).path.strip("/").split("/")[1:]  # drop "shop"
    base = path[0] if path else ""
    filt: list[str] = []
    brand: list[str] = []
    for seg in path[1:]:
        if seg == "fs":
            continue
        m = re.match(r"(?:brand|brend)-(.+)", seg)
        if m:
            brand += tokens(m.group(1).replace("-", " "))
        else:
            filt += tokens(seg.replace("-", " "))
    return tokens(base.replace("-", " ")), filt, brand


_ADJ_ENDINGS = ("yy", "iy", "oy", "aya", "yaya", "oe", "ee", "ye", "ie", "uyu", "ogo", "ym", "na", "ne", "ni")

_split_cache: dict[str, tuple[list[str], list[str], list[str]]] = {}


def _hit(q: str, cand: list[str]) -> bool:
    if token_hit(q, cand):
        return True
    return any(token_hit(a, cand) for a in aliases_for(q))


def covered_by(url: str, q: list[str]) -> set[str]:
    """Query words the category page itself already guarantees (its name and filters)."""
    base, filt, brand = _split(absolute_path(url))
    return {t for t in q if _hit(t, base + filt) or t in brand}


def absolute_path(url: str) -> str:
    return url.split("?")[0]


def rank(query: str, items: list[dict], limit: int = 5) -> list[dict]:
    q = tokens(query)
    if not q:
        return []
    # "4x20" can't match a filter like diametr-4, so offer its first number too.
    extra = [t.split("x")[0] for t in q if "x" in t and t[0].isdigit()]
    words = [t for t in q if not t[0].isdigit()]
    # "черный провод": the thing is the noun, not the adjective before it.
    nouns = [t for t in words if not t.endswith(_ADJ_ENDINGS)] or words
    stems = {_stem(a) for t in nouns for a in (t, *aliases_for(t))}
    ranked = []
    for item in items:
        url = item["url"]
        if stems and not any(st in url for st in stems):
            continue  # cheap pre-filter before tokenising 120k URLs
        sp = _split_cache.get(url)
        if sp is None:
            sp = _split_cache[url] = _split(url)
        base, filt, brand = sp
        if "bez" in filt and "bez" not in q:
            continue  # "розетка с заземлением" must not pick the "без заземления" filter
        base_hit = [t for t in q if _hit(t, base)]
        # The category itself must be about one of the query's words. Without
        # this, "винт с потайной головкой" lands in anchors because a *filter*
        # there is called "потайная головка".
        if nouns and not any(t in base_hit for t in nouns):
            continue
        if not base_hit:
            continue
        filt_hit = [t for t in q if t not in base_hit and _hit(t, filt)]
        # Brands match exactly: "по металлу" is not the brand Metalvis.
        filt_hit += [t for t in q if t not in base_hit and t not in filt_hit and t in brand]
        if "diametr" in filt:
            filt_hit += [t for t in extra if t in filt]
        s = (len(base_hit) + len(filt_hit)) / len(q) + 0.5 * len(base_hit) / len(q)
        # A direct hit or the same word in a Ukrainian slug ("hvynty"), but not
        # a looser synonym ("винт" -> "болт").
        n0 = nouns[0] if nouns else None
        if n0 and (
            token_hit(n0, base)
            or any(token_hit(a, base) for a in aliases_for(n0) if a not in CATEGORY_ALIASES.get(n0, ()))
        ):
            s += 0.3  # the first word is usually the thing itself
        cat = [t for t in base + filt + brand if t not in STOPWORDS]
        if cat:
            # Prefer pages whose own words are mostly covered by the query
            # (shurupy/fs/tip-shurup-po-derevu beats a long unrelated filter page).
            qx = q + (extra if "diametr" in filt else []) + ["diametr"]
            covered = sum(1 for c in cat if token_hit(c, qx) or any(_hit(t, [c]) for t in qx))
            s += 0.4 * covered / len(cat)
        ranked.append((s, item))
    ranked.sort(key=lambda r: (-r[0], len(r[1]["url"])))
    return [{"url": it["url"], "label": it["label"], "score": round(sc, 2)} for sc, it in ranked[:limit]]


async def match(query: str, limit: int = 5) -> list[dict]:
    """Best category/filter pages for a free-text query."""
    return rank(query, await load(), limit)
