"""Offline tests on hand-made HTML shaped like the site's pages (no network)."""

import pytest

from epicentr_mcp.http import Blocked, check_allowed
from epicentr_mcp.parse import parse_listing, parse_product
from epicentr_mcp.stock import parse_points
from epicentr_mcp.text import score, tokens

LISTING = """
<html><body><main>
<div itemscope itemtype="https://schema.org/Product">
  <a itemprop="url" href="/shop/shurup-po-derevu-4x50-mm-6-sht-expert-fix.html">
    <span itemprop="name">Шуруп по дереву потайная головка Expert Fix 4,0х50 мм 6 шт</span></a>
  <div itemprop="offers" itemscope itemtype="https://schema.org/Offer">
    <meta itemprop="price" content="44.1"><link itemprop="availability" href="https://schema.org/InStock">
    <span>44.10 ₴/уп.</span></div>
</div>
<div itemscope itemtype="https://schema.org/Product">
  <a itemprop="url" href="/shop/klej-pva-1kg.html"><span itemprop="name">Клей ПВА 1 кг</span></a>
  <div itemprop="offers" itemscope itemtype="https://schema.org/Offer">
    <meta itemprop="price" content="89"><link itemprop="availability" href="https://schema.org/OutOfStock">
    <span>89 ₴/шт.</span></div>
</div>
</main></body></html>
"""

PRODUCT = """
<html><body><main>
<h1>Шуруп по дереву потайная головка сталь 4x50 мм 25 шт желтый цинк</h1>
<div>Готов к отправке</div><div>КОД 40116601</div>
<div>67.90 ₴/уп.</div>
<div>Продавец товара: ООО «Эпицентр К»</div>
<dl><dt>Бренд:</dt><dd>Другое</dd><dt>Диаметр:</dt><dd>4 мм</dd>
<dt>Длина:</dt><dd>50 мм</dd><dt>Количество в упаковке:</dt><dd>25 шт.</dd></dl>
<section><div>Нет в наличии</div><div>120 ₴/шт.</div></section>
</main></body></html>
"""

POINTS = """Выберите точку выдачи
Поиск
Самовывоз: Сегодня
Киев, ул. Златоустовская, 22
Центр выдачи заказов •
22 декабря после 18:00
2км
Киев, пр-т Берестейский (Победы), 20
Центр выдачи заказов
завтра после 14:00
3км
Киев, ул. Оноре де Бальзака, 81
Торговый центр
сегодня
9км
"""


def test_tokens_normalise_dimensions():
    assert "4x50" in tokens("Шуруп 4,0х50 мм")
    assert "4x50" in tokens("шуруп 4 x 50")


def test_score_prefers_right_item():
    q = tokens("шуруп по дереву 4х50")
    assert score(q, "Шуруп по дереву потайная головка 4x50 мм 25 шт") == 1.0
    assert score(q, "Клей ПВА 1 кг") == 0.0


def test_category_slug_matches_cyrillic_query():
    q = tokens("шуруп по дереву")
    assert score(q, "shurupy / tip shurup po derevu") == 1.0
    assert score(tokens("клей пва"), "kley pva") == 1.0


def test_parse_listing():
    items = parse_listing(LISTING)
    assert len(items) == 2
    a = items[0]
    assert a["price"] == 44.1 and a["unit"] == "уп" and a["avail"] == "in_stock"
    assert a["url"].startswith("https://epicentrk.ua/shop/")
    assert items[1]["avail"] == "out_of_stock"


def test_parse_product():
    p = parse_product(PRODUCT, "https://epicentrk.ua/shop/x.html")
    assert p["code"] == "40116601"
    assert p["price"] == 67.9 and p["unit"] == "уп"
    assert p["avail"] == "Готов к отправке"
    assert p["specs"]["Количество в упаковке"] == "25 шт."
    assert "Эпицентр" in p["seller"]


def test_parse_points():
    cards = parse_points(POINTS)
    assert len(cards) == 3
    b = cards[2]
    assert "Бальзака" in b["address"] and b["when"] == "сегодня" and b["distance"] == "9км"
    assert cards[0]["when"] == "22 декабря после 18:00"


@pytest.mark.parametrize("url", [
    "https://epicentrk.ua/search/?q=x",
    "https://epicentrk.ua/shop/shurupy/?sort=price",
    "https://example.com/shop/x.html",
])
def test_blocked(url):
    with pytest.raises(Blocked):
        check_allowed(url)


def test_allowed():
    check_allowed("/shop/shurupy/fs/tip-shurup-po-derevu/")
    check_allowed("https://epicentrk.ua/shop/shurupy/?PAGEN_1=2")
