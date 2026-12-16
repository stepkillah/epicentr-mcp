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

from . import catalog
from .http import Blocked, absolute, client
from .parse import parse_listing, parse_product
from .stock import store_availability
from .text import score, tokens

DEFAULT_STORE = os.environ.get("EPICENTR_STORE", "Бальзака")

mcp = FastMCP(
    "epicentr",
    instructions=(
        "Look up products on epicentrk.ua (Epicentr K, Ukraine). Typical flow: "
        "shopping_list([...]) or find(query) -> pick items -> product(url) for details -> "
        "stock(url) for a specific Kyiv store. Prices are in UAH; 'unit' is what the price is per "
        "(уп. = pack, шт = piece). These tools only read public pages; the user adds items "
        "to the cart and checks out themselves."
    ),
)


def _page_url(category_url: str, page: int) -> str:
    url = absolute(category_url).split("?")[0]
    return url if page <= 1 else f"{url}?PAGEN_1={page}"


async def _find(query: str, category_url: str | None, limit: int, page: int) -> dict:
    q = tokens(query)
    cats: list[dict] = []
    if category_url:
        chosen = absolute(category_url)
    else:
        cats = await catalog.match(query, limit=4)
        if not cats:
            return {"query": query, "items": [], "note": "no matching category; pass category_url"}
        chosen = cats[0]["url"]

    html = await client.get(_page_url(chosen, page))
    items = parse_listing(html)
    for it in items:
        it["_s"] = score(q, it["name"])
    items.sort(key=lambda it: -it["_s"])
    out = []
    for it in items[:limit]:
        s = it.pop("_s")
        it["match"] = round(s, 2)
        out.append(it)
    for it in items[limit:]:
        it.pop("_s", None)

    result = {
        "query": query,
        "category": chosen,
        "page": page,
        "items": out,
        "total_on_page": len(items),
    }
    if cats[1:]:
        result["other_categories"] = [c["url"] for c in cats[1:]]
    if not items:
        result["note"] = "no products parsed from this page; try other_categories or product(url)"
    return result


@mcp.tool()
async def find(query: str, category_url: str | None = None, limit: int = 8, page: int = 1) -> dict:
    """Find products for a free-text query (Russian/Ukrainian).

    Picks the best matching category or filter page from the site's sitemap
    (e.g. /shop/shurupy/fs/tip-shurup-po-derevu/), reads one page of products
    (up to ~40) and returns the best matches by name. Pass category_url to
    search a specific category page instead; page=2.. for more products.
    Each item: name, price (UAH), unit, avail, url, match (0..1).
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
    JavaScript, so it is slower (~10-20 s). Returns matching pickup points with when it can be picked up.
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
