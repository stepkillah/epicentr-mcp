"""MCP server: compact product lookups on epicentrk.ua for building a cart with AI.

Tools return short JSON so the model reads ~10 lines per item instead of a
whole web page. Nothing here signs in, touches a cart or places orders.
"""

from __future__ import annotations

import os
from urllib.parse import urlparse

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP

from . import catalog, products
from .http import Blocked, absolute, client
from .parse import parse_listing, parse_product
from .stock import store_availability
from .text import score, tokens

DEFAULT_STORE = os.environ.get("EPICENTR_STORE", "Бальзака")

mcp = FastMCP(
    "epicentr",
    instructions=(
        "Look up products on epicentrk.ua (Epicentr K, Ukraine). Write every query in Russian. Typical flow: "
        "shopping_list([...]) or find(query) -> pick items -> product(url) for details -> "
        "stock(url) for a specific Kyiv store. Prices are in UAH; 'unit' is what the price is per "
        "(уп. = pack, шт = piece). These tools only read public pages; the user adds items "
        "to the cart and checks out themselves."
    ),
)


def _page_url(category_url: str, page: int) -> str:
    url = absolute(category_url).split("?")[0]
    return url if page <= 1 else f"{url}?PAGEN_1={page}"


def _base(url: str) -> str:
    parts = urlparse(url).path.strip("/").split("/")
    return parts[1] if len(parts) > 1 else ""


async def _ranked_page(q: list[str], url: str, page: int) -> list[dict]:
    html = await client.get(_page_url(url, page))
    items = parse_listing(html)
    # Words the page already guarantees (a "material: metal" filter, the
    # category name) don't have to be repeated in every product name.
    given = catalog.covered_by(url, q)
    rest = [t for t in q if t not in given]
    for it in items:
        it["_s"] = (len(given) + score(rest, it["name"], aliases=True) * len(rest)) / len(q) if q else 0.0
    items.sort(key=lambda it: -it["_s"])
    return items


GOOD = 0.75  # share of query words a product must match to stop looking further
MAX_FETCHES = 3  # per query, with the 2 s pause between requests


async def _from_index(q: list[str], hits: list[dict], have: set[str], n: int) -> list[dict]:
    """Open the best product-index hits and turn them into result items."""
    out = []
    for h in hits:
        if len(out) >= n:
            break
        if h["url"] in have:
            continue
        try:
            d = parse_product(await client.get(h["url"]), h["url"])
        except Exception:
            continue
        if not d.get("name"):
            continue
        it = {k: d[k] for k in ("name", "price", "unit", "avail") if k in d}
        it["url"] = h["url"]
        it["via"] = "product index"
        # The URL can carry a word the title lacks (and the other way round).
        it["_s"] = max(score(q, d["name"], aliases=True), h["score"])
        out.append(it)
    return out


async def _find(query: str, category_url: str | None, limit: int, page: int) -> dict:
    q = tokens(query)
    cats: list[dict] = []
    index_hits: list[dict] = []
    chosen: str | None = None
    items: list[dict] = []
    if category_url:
        chosen = absolute(category_url)
        items = await _ranked_page(q, chosen, page)
    else:
        cats = await catalog.match(query, limit=12)
        if page == 1 and await products.ready(wait=3.0):
            index_hits = await products.search(query, limit=6)
        idx_best = index_hits[0]["score"] if index_hits else 0.0
        if not cats and not index_hits:
            return {
                "query": query,
                "items": [],
                "note": "nothing found. Retry with the plain Russian name of the item, or pass category_url",
            }
        fetches = 0
        top = -1.0
        first = cats[0]["url"] if cats else None
        if first:
            items = await _ranked_page(q, first, page)
            chosen = first
            fetches += 1
            top = items[0]["_s"] if items else -1.0

        worded = [h for h in index_hits if h["words_share"] >= 0.66]
        if idx_best >= GOOD and idx_best > top + 0.01:
            # The catalogue has a product whose URL matches better than anything
            # on the shelf we looked at: a specific model, or another shelf.
            best_hits = [h for h in index_hits if h["score"] >= idx_best - 0.01]
            got = await _from_index(q, best_hits, {it["url"] for it in items}, min(2, MAX_FETCHES - fetches))
            fetches += len(got)
            items = sorted(got + items, key=lambda it: -it["_s"])
        elif top < GOOD:
            # Wrong shelf? Look at one other candidate category...
            if first:
                whole = f"https://epicentrk.ua/shop/{_base(first)}/"  # the category without filters
                alt = next((c["url"] for c in cats[1:] if _base(c["url"]) != _base(first)), None)
                if alt is None and whole != first:
                    alt = whole
                if alt:
                    try:
                        its = await _ranked_page(q, alt, page)
                        fetches += 1
                        if its and its[0]["_s"] > top:
                            top, chosen, items = its[0]["_s"], alt, its
                    except Blocked:
                        raise
                    except Exception:
                        pass
            if top < GOOD and worded and fetches < MAX_FETCHES:
                # ...then at a product that has the query's words in its URL but
                # sits on some other shelf (a damper tape under car goods)...
                got = await _from_index(q, worded, {it["url"] for it in items}, 1)
                fetches += len(got)
                items = sorted(got + items, key=lambda it: -it["_s"])
                top = items[0]["_s"] if items else top
            if 0 <= top < GOOD and fetches < MAX_FETCHES and page == 1 and chosen and len(items) >= 8:
                # ...then at the next page of the better shelf.
                try:
                    more = await _ranked_page(q, chosen, 2)
                except Exception:
                    more = []
                seen = {it["url"] for it in items}
                for it in more:
                    if it["url"] not in seen:
                        it["page"] = 2
                        items.append(it)
                items.sort(key=lambda it: -it["_s"])

    out = []
    for it in items[:limit]:
        s = it.pop("_s")
        it["match"] = round(s, 2)
        out.append(it)
    for it in items[limit:]:
        it.pop("_s", None)

    result = {"query": query, "page": page, "items": out, "total_on_page": len(items)}
    if chosen:
        result["category"] = chosen
    others = [c["url"] for c in cats if c["url"] != chosen][:4]
    if others:
        result["other_categories"] = others
    best = out[0]["match"] if out else 0.0
    if best < 1.0 and index_hits:
        shown = {it["url"] for it in out}
        extra = [{"url": h["url"], "words": h["words"]} for h in index_hits if h["url"] not in shown][:4]
        if extra:
            # Same words in the product URL, maybe on a shelf we did not open.
            result["also_in_catalog"] = extra
    if not items:
        result["note"] = "no products parsed from this page; try other_categories or product(url)"
    elif best < GOOD:
        result["note"] = (
            "weak matches: this page may be the wrong shelf or the item is on a later page; "
            "try product(url) on also_in_catalog, other_categories, page=2 or a simpler query"
        )
    return result


@mcp.tool()
async def find(query: str, category_url: str | None = None, limit: int = 8, page: int = 1) -> dict:
    """Find products for a free-text query (Russian/Ukrainian).

    Picks the best matching category or filter page from the site's sitemap
    (e.g. /shop/shurupy/fs/tip-shurup-po-derevu/), reads one page of products
    (up to ~40) and returns the best matches by name. Pass category_url to
    search a specific category page instead; page=2.. for more products.
    Each item: name, price (UAH), unit, avail, url, match (0..1).
    A specific model or article number ("угломер NEO 72-225") is also looked up
    in an index of all the shop's own products; 'also_in_catalog' lists more
    products whose URL matches the query (open one with product(url)).

    ALWAYS write the query in Russian, whatever language the user speaks: the
    site's category names are Russian and only a few Ukrainian words are
    translated. Put the item first, then size/type/brand: "винт M3x16 потай",
    "сверло по металлу 2,5", "розетка с заземлением". Colour is rarely in names.
    'avail' is site-wide (can be ordered at all), NOT stock in the user's store:
    use stock(url) for that.
    """
    try:
        return await _find(query, category_url, max(1, min(limit, 40)), max(1, page))
    except Blocked as e:
        return {"error": str(e)}


@mcp.tool()
async def categories(query: str, limit: int = 8) -> list[dict]:
    """Candidate category/filter page URLs for a query, best first. Use with find(category_url=...)."""
    return await catalog.match(query, limit=max(1, min(limit, 30)))


@mcp.tool()
async def shopping_list(items: list[str], per_item: int = 3) -> list[dict]:
    """Run find() for each line of a shopping list and keep the top matches per line.

    Write each line in Russian, item first.
    Example: ["шуруп по дереву 4х50", "клей ПВА 1 кг", "малярная лента 48 мм"].
    Requests go one by one with a pause between them, so a long list takes a while.
    """
    out = []
    for line in items[:30]:
        try:
            r = await _find(line, None, max(1, min(per_item, 10)), 1)
        except Exception as e:  # keep going with the rest of the list
            r = {"query": line, "error": str(e)}
        out.append(r)
    return out


@mcp.tool()
async def product(url: str) -> dict:
    """Details of one product page: name, code, price, unit, availability, brand, seller, key specs."""
    try:
        full = absolute(url)
        if not urlparse(full).path.endswith(".html"):
            return {"error": "expected a product URL ending in .html"}
        html = await client.get(full)
        return parse_product(html, full)
    except Blocked as e:
        return {"error": str(e)}


@mcp.tool()
async def stock(url: str, store: str = DEFAULT_STORE) -> dict:
    """Pickup availability of a product at a specific store (part of the address, e.g. 'Бальзака',
    'Братиславская'). Opens the page in a headless browser because the store list is loaded by
    JavaScript, so it is slower (~10-20 s). Returns matching pickup points with when it can be picked up
    and, for stores, how many are on the shelf (in_store).

    Calls run one at a time, so check several products one after another, not in parallel.
    The site lists only the points where this product can be picked up: an empty result means
    the product is not offered at that store (or the store's address is spelled differently).
    """
    try:
        return await store_availability(url, store)
    except Blocked as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"could not read store availability: {e}"}


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
