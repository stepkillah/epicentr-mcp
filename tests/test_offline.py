"""Offline tests on hand-made HTML shaped like the site's pages (no network)."""

import pytest

from epicentr_mcp.http import Blocked, check_allowed
from epicentr_mcp.parse import parse_listing, parse_product
from epicentr_mcp.stock import parse_points
from epicentr_mcp.catalog import rank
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


CATS = [{"url": "https://epicentrk.ua/shop/" + u, "label": u} for u in (
    "kley-montazhnyy/", "ugolki-krepezhnye/", "ugolki-krepezhnye/fs/material-metal/",
    "ankery/fs/tip-golovki-potaynaya/", "bolty/", "bolty/fs/diametr-4/",
    "bolty-hbts/fs/marka-bmw/model-4/", "kabel-i-provod/", "kabel-i-provod/fs/typ-kabeliu-pv-3/",
    "chernyy-prokat/", "kabeli/", "shurupy/", "shurupy/fs/tip-shurup-po-derevu/",
    "hvynty/", "hvynty/fs/typ-holovky-potaina/", "sverla-i-nabory-sverl/fs/brend-metalvis/",
    "sverla-i-nabory-sverl/fs/naznachenie-metall/", "rozetki/fs/s-zazemleniem/",
    "rozetki/fs/naiavnist-zazemlennia-bez-zazemlennia/typ-montazhu-nakladnyi/", "uglomery/",
)]


def _top(query):
    r = rank(query, CATS)
    return r[0]["url"].split("/shop/")[1] if r else None


def test_category_needs_the_item_word_not_just_an_adjective():
    # "монтажный" alone must not send a bracket to mounting glue,
    # and a filter named "потайная головка" must not send a screw to anchors.
    assert _top("уголок монтажный металлический") == "ugolki-krepezhnye/fs/material-metal/"
    assert _top("винт M3×16 с потайной головкой") == "hvynty/fs/typ-holovky-potaina/"
    assert _top("черный провод 1.5") == "kabel-i-provod/"


def test_category_ukrainian_query():
    assert _top("кутник монтажний металевий").startswith("ugolki-krepezhnye/")
    assert _top("провід ПВ-3 чорний") == "kabel-i-provod/fs/typ-kabeliu-pv-3/"
    assert _top("гвинт M4×20") == "bolty/fs/diametr-4/"


def test_category_still_prefers_specific_filter():
    assert _top("шуруп по дереву 4х50") == "shurupy/fs/tip-shurup-po-derevu/"


def test_score_alias_bolt_for_vint():
    q = tokens("винт M4×20")
    name = "Болт метрический 4х20 мм DIN 912 15 шт."
    assert score(q, name) == 0.5
    assert score(q, name, aliases=True) == 1.0


def test_parse_points_in_store_quantity():
    cards = parse_points(
        "Выберите точку выдачи\nКиев, ул. Оноре де Бальзака, 65/1\nТорговый центр\n"
        "завтра после 11:00\n10км\nв магазине 35\xa0шт.\n"
    )
    assert cards == [{
        "address": "Киев, ул. Оноре де Бальзака, 65/1", "type": "Торговый центр",
        "when": "завтра после 11:00", "distance": "10км", "in_store": "35 шт.",
    }]


def test_category_ukrainian_slugs_brands_and_negation():
    # Part of the site's slugs are Ukrainian ("hvynty" = винты).
    assert _top("гвинт M3×16 потай") == "hvynty/fs/typ-holovky-potaina/"
    # "по металлу" is not the brand Metalvis.
    assert _top("сверло по металлу 2,5 мм") == "sverla-i-nabory-sverl/fs/naznachenie-metall/"
    assert _top("свердло по металу 3,5 мм") == "sverla-i-nabory-sverl/fs/naznachenie-metall/"
    # "с заземлением" must not pick the "без заземления" filter.
    assert _top("розетка із заземленням") == "rozetki/fs/s-zazemleniem/"
    assert _top("кутомір NEO 72-225") == "uglomery/"


def test_words_given_by_the_category_page():
    from epicentr_mcp.catalog import covered_by
    q = tokens("уголок монтажный металлический")
    got = covered_by("https://epicentrk.ua/shop/ugolki-krepezhnye/fs/material-metal/", q)
    assert got == set(q)


SLUGS = [
    "kutomir-neo-tools-72-225", "uglomer-neo-tools-72-300", "sverdlo-po-metalu-sthor-3-5-mm-10-sht-20350",
    "sverlo-po-metallu-vulkan-hss-co5-2-5-mm-1-sht", "zashchitnyy-dempfernaya-lenta--263437",
    "strichka-lypka-irex-10-h", "shurup-po-derevu-4x50-mm-25-sht", "samorez-so-sverlom-po-metalu-3-5x25-mm-250-sht",
]


def _slug(query):
    from epicentr_mcp.products import search_slugs
    r = search_slugs(query, SLUGS)
    return r[0]["words"] if r else None


def test_product_index_finds_specific_models():
    assert _slug("угломер NEO 72-225") == "kutomir neo tools 72 225"
    assert _slug("кутомір NEO 72-225") == "kutomir neo tools 72 225"
    assert _slug("сверло по металлу 3,5 мм") == "sverdlo po metalu sthor 3 5 mm 10 sht 20350"
    assert _slug("шуруп по дереву 4х50") == "shurup po derevu 4x50 mm 25 sht"
    # words beat a stray number: the tape, not "стрічка липка 10"
    assert _slug("демпферная лента 10 мм") == "zashchitnyy dempfernaya lenta  263437"


def test_number_matches_one_side_of_a_size():
    assert score(tokens("демпферная лента 10 мм"), "Демпферная лента Normaizol 500x150x10 мм серая") == 1.0
    assert score(tokens("гайка M3"), "Гайка М 4 55 шт.") == 0.5
