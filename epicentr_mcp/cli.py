"""Command line for quick checks without Claude.

    epicentr find "клей пва 1 кг"
    epicentr categories "малярная лента"
    epicentr product https://epicentrk.ua/shop/....html
    epicentr stock https://epicentrk.ua/shop/....html --store Бальзака
    epicentr list "шуруп по дереву 4х50" "клей пва"
"""

from __future__ import annotations

import argparse
import asyncio
import json

from . import server


def main() -> None:
    ap = argparse.ArgumentParser(prog="epicentr")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find")
    f.add_argument("query")
    f.add_argument("--category")
    f.add_argument("--limit", type=int, default=8)
    f.add_argument("--page", type=int, default=1)
    c = sub.add_parser("categories")
    c.add_argument("query")
    p = sub.add_parser("product")
    p.add_argument("url")
    s = sub.add_parser("stock")
    s.add_argument("url")
    s.add_argument("--store", default=server.DEFAULT_STORE)
    li = sub.add_parser("list")
    li.add_argument("items", nargs="+")
    sub.add_parser("refresh-categories")
    a = ap.parse_args()

    async def run():
        if a.cmd == "find":
            return await server.find(a.query, a.category, a.limit, a.page)
        if a.cmd == "categories":
            return await server.categories(a.query)
        if a.cmd == "product":
            return await server.product(a.url)
        if a.cmd == "stock":
            return await server.stock(a.url, a.store)
        if a.cmd == "list":
            return await server.shopping_list(a.items)
        if a.cmd == "refresh-categories":
            items = await server.catalog.load(force=True)
            return {"categories": len(items), "products": await server.products.refresh()}

    print(json.dumps(asyncio.run(run()), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
