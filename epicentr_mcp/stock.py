"""Per-store availability.

The list of pickup points ("Наличие товара в магазинах") is loaded by the
page's JavaScript into a popup, so a plain HTTP request doesn't see it. This
module opens the product page in a headless browser (Playwright), opens that
popup, filters it by your store and reads the cards.

Experimental: the selectors are based on how the page looked on 2026-12-16.
If the site changes, it returns an error and the rest of the server still works.
"""

from __future__ import annotations

import asyncio
import re

from .http import check_allowed

# Collect visible text, including open shadow roots, line by line.
_DEEP_TEXT_JS = r"""
() => {
  const out = [];
  const walk = (root) => {
    const tw = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
    let n = tw.currentNode;
    while (n) {
      if (n.shadowRoot) walk(n.shadowRoot);
      n = tw.nextNode();
    }
    if (root.innerText !== undefined) out.push(root.innerText);
    else {
      for (const c of root.children) if (c.innerText) out.push(c.innerText);
    }
  };
  walk(document.body);
  return out.join('\n');
}
"""

_HEADER_RE = re.compile(r"(Выберите точку выдачи|Оберіть точку видачі)")
_ADDR_RE = re.compile(r"^[А-ЯЁІЇЄҐ][\w'’ʼ.\- ]{1,40},\s")
_WHEN_RE = re.compile(
    r"(сегодня|сьогодні|завтра|послезавтра|післязавтра|\d{1,2}\s+\w+\s+(после|після)\s+\d{1,2}:\d{2}"
    r"|сообщим дополнительно|повідомимо додатково|недоступн\w*)",
    re.IGNORECASE,
)
_DIST_RE = re.compile(r"^\d+(?:[.,]\d+)?\s*км$")
_EMPTY_RE = re.compile(r"ничего не найдено|нічого не знайдено", re.IGNORECASE)
_QTY_RE = re.compile(r"^в (?:магазине|магазині)\s+(.{1,30})$", re.IGNORECASE)


_lock = asyncio.Lock()


def parse_points(text: str) -> list[dict]:
    m = _HEADER_RE.search(text)
    if m:
        text = text[m.end():]
    lines = [l.strip(" •·\t") for l in text.splitlines()]
    lines = [l for l in lines if l]
    cards: list[dict] = []
    cur: dict | None = None
    for line in lines:
        if _ADDR_RE.match(line) and not _WHEN_RE.search(line):
            if cur:
                cards.append(cur)
            cur = {"address": line}
            continue
        if cur is None:
            continue
        if _DIST_RE.match(line):
            cur["distance"] = line
        elif _QTY_RE.match(line):
            cur["in_store"] = _QTY_RE.match(line).group(1).replace("\xa0", " ")
        elif "when" not in cur and _WHEN_RE.search(line):
            cur["when"] = line
        elif "type" not in cur and len(line) < 40:
            cur["type"] = line
        elif cur.get("address") and line.startswith("(") and len(line) < 60:
            cur["address"] += " " + line
    if cur:
        cards.append(cur)
    return cards


async def store_availability(url: str, store: str, limit: int = 5, headless: bool = True) -> dict:
    url = check_allowed(url)
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return {
            "error": "playwright is not installed",
            "fix": "pip install 'epicentr-mcp[stock]' && playwright install chromium",
        }

    # One headless browser at a time: several at once starve each other and
    # every call times out.
    async with _lock, async_playwright() as p:
        browser = await p.chromium.launch(headless=headless)
        try:
            page = await browser.new_page(locale="ru-UA")
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            tab = page.get_by_text(re.compile(r"Наличие товара в магазинах|Наявність товару в магазинах"))
            await tab.first.click(timeout=15000)
            await page.get_by_text(_HEADER_RE).first.wait_for(timeout=20000)
            # Cards load a moment after the popup opens; a filter typed before
            # that is silently dropped, so wait for the first distance label.
            try:
                await page.get_by_text(_DIST_RE).first.wait_for(timeout=15000)
            except Exception:
                pass
            # The popup has its own search box, rendered after the header one.
            box = page.get_by_placeholder(re.compile(r"^(Поиск|Пошук)$")).last
            needle = store.lower().strip()
            text = ""
            # The list re-renders once or twice while it loads and drops the
            # filter, so retype it until the list really shows the filtered state.
            for _ in range(5):
                try:
                    await box.fill("", timeout=5000)
                    await box.fill(store, timeout=5000)
                except Exception:
                    pass  # no filter box: we'll filter the cards ourselves
                await asyncio.sleep(2.0)
                text = await page.evaluate(_DEEP_TEXT_JS)
                shown = parse_points(text)
                if _EMPTY_RE.search(text) or (
                    shown and all(needle in c["address"].lower() for c in shown)
                ):
                    break
        finally:
            await browser.close()

    cards = parse_points(text)
    matched = [c for c in cards if needle in c.get("address", "").lower()]
    out = {"url": url, "store_query": store, "matches": matched[:limit]}
    if matched:
        return out
    if _EMPTY_RE.search(text):
        out["available"] = False
        out["note"] = (
            f"the site lists no pickup point matching '{store}' for this product. "
            "It lists only points where the product can be picked up, so it is not offered there "
            "(or the address is spelled differently: try another part of it)"
        )
    else:
        out["note"] = (
            f"could not apply the store filter ({len(cards)} cards read, none match '{store}'); "
            "the result is unreliable, try again"
        )
        out["error"] = "store list not read reliably"
    return out
