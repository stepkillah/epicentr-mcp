"""HTML parsing for category pages and product pages.

The site marks products up with schema.org microdata (itemprop=name, url,
price, availability, sku). We read that first and fall back to plain text
patterns ("КОД 40116601", "67.90 ₴/уп.") where microdata is missing.
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup, Tag

from .http import absolute

_UNIT_RE = re.compile(r"₴\s*/\s*([^\s\d,;)]{1,6})")
_PRICE_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:[ \xa0\u202f]\d{3})*(?:[.,]\d+)?|\d+(?:[.,]\d+)?)\s*₴")
_CODE_RE = re.compile(r"\bКОД\s*:?\s*([A-ZА-Я]*\d{4,})", re.IGNORECASE)
_STATUS_WORDS = (
    "Готов к отправке", "Готовий до відправки", "Нет в наличии", "Немає в наявності",
    "Закончился", "Закінчився", "Под заказ", "Під замовлення", "Ожидается", "Очікується",
    "Доставка недоступна",
)


def _prop(scope: Tag, name: str) -> Tag | None:
    return scope.find(attrs={"itemprop": name})


def _prop_value(tag: Tag | None) -> str | None:
    if tag is None:
        return None
    for attr in ("content", "href", "src"):
        v = tag.get(attr)
        if v:
            return str(v).strip()
    text = tag.get_text(" ", strip=True)
    return text or None


def _price(value: str | None) -> float | None:
    if not value:
        return None
    m = re.search(r"\d{1,3}(?:[ \xa0\u202f]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?", value)
    if not m:
        return None
    try:
        return float(m.group(0).replace(" ", "").replace("\xa0", "").replace("\u202f", "").replace(",", "."))
    except ValueError:
        return None


def _availability(value: str | None) -> str | None:
    if not value:
        return None
    tail = value.rstrip("/").rsplit("/", 1)[-1]
    return {
        "InStock": "in_stock",
        "OutOfStock": "out_of_stock",
        "PreOrder": "preorder",
        "BackOrder": "backorder",
        "LimitedAvailability": "limited",
        "Discontinued": "discontinued",
    }.get(tail, tail)


def _unit(text: str) -> str | None:
    m = _UNIT_RE.search(text)
    return m.group(1).rstrip(".") if m else None


def _status(text: str) -> str | None:
    """First stock status phrase in the text (the product's own comes first)."""
    best: tuple[int, str] | None = None
    for w in _STATUS_WORDS:
        i = text.find(w)
        if i >= 0 and (best is None or i < best[0]):
            best = (i, w)
    return best[1] if best else None


def _clean(d: dict) -> dict:
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def _is_product_scope(tag: Tag) -> bool:
    t = tag.get("itemtype") or ""
    return "schema.org/Product" in t


def parse_listing(html: str) -> list[dict]:
    """Product tiles from a category / filter page."""
    soup = BeautifulSoup(html, "html.parser")
    items: list[dict] = []
    seen: set[str] = set()

    scopes = [t for t in soup.find_all(attrs={"itemscope": True}) if _is_product_scope(t)]
    for sc in scopes:
        name = _prop_value(_prop(sc, "name"))
        url_tag = _prop(sc, "url")
        url = _prop_value(url_tag)
        if not url:
            a = sc.find("a", href=re.compile(r"/shop/.+\.html"))
            url = a["href"] if a else None
        if not url or not name:
            continue
        url = absolute(url)
        if url in seen:
            continue
        seen.add(url)
        price_tag = _prop(sc, "price")
        offer_text = sc.get_text(" ", strip=True)
        items.append(_clean({
            "name": name,
            "price": _price(_prop_value(price_tag)) or _price(_first_price(offer_text)),
            "unit": _unit(offer_text),
            "avail": _availability(_prop_value(_prop(sc, "availability"))) or _status(offer_text),
            "sku": _prop_value(_prop(sc, "sku")),
            "url": url,
        }))

    if items:
        return items

    # Fallback without microdata: product links with a price nearby.
    for a in soup.find_all("a", href=re.compile(r"/shop/[^\"']+\.html")):
        url = absolute(a["href"])
        name = a.get_text(" ", strip=True) or a.get("title")
        if not name or url in seen:
            continue
        box = a
        for _ in range(6):
            if box.parent is None:
                break
            box = box.parent
            if "₴" in box.get_text():
                break
        text = box.get_text(" ", strip=True)
        seen.add(url)
        items.append(_clean({
            "name": name,
            "price": _price(_first_price(text)),
            "unit": _unit(text),
            "avail": _status(text),
            "url": url,
        }))
    return items


def _first_price(text: str) -> str | None:
    m = _PRICE_RE.search(text)
    return m.group(1) if m else None


def parse_product(html: str, url: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ", strip=True)

    scope = next((t for t in soup.find_all(attrs={"itemscope": True}) if _is_product_scope(t)), soup)
    h1 = soup.find("h1")
    name = (h1.get_text(" ", strip=True) if h1 else None) or _prop_value(_prop(scope, "name"))

    code = None
    m = _CODE_RE.search(text)
    if m:
        code = m.group(1)

    price = _price(_prop_value(_prop(scope, "price")))
    main = soup.find("main") or soup
    main_text = main.get_text(" ", strip=True)
    if price is None:
        price = _price(_first_price(main_text))

    seller = None
    m = re.search(r"Продав(?:ец|ець) товар[ау]\s*:?\s*(.{2,60})", main_text)
    if m:
        seller = re.split(r"\s(?:Основн|Характер|Бренд|Условия|Умови)", m.group(1))[0].strip()

    specs: dict[str, str] = {}
    for dt in main.find_all("dt"):
        dd = dt.find_next_sibling("dd")
        if not dd:
            continue
        k = dt.get_text(" ", strip=True).rstrip(":")
        v = dd.get_text(" ", strip=True)
        if k and v and k not in specs and k not in ("Цена", "Ціна", "Участвует в акции", "Бере участь в акції"):
            specs[k] = v[:80]
        if len(specs) >= 15:
            break

    return _clean({
        "name": name,
        "code": code,
        "sku": _prop_value(_prop(scope, "sku")),
        "price": price,
        "unit": _unit(main_text),
        "avail": _status(main_text) or _availability(_prop_value(_prop(scope, "availability"))),
        "brand": _prop_value(_prop(scope, "brand")) or specs.get("Бренд"),
        "seller": seller,
        "specs": specs,
        "url": url,
    })
