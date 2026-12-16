"""Text helpers: normalisation, transliteration and fuzzy token matching.

Category URLs on epicentrk.ua use Latin transliteration of Russian words
(e.g. /shop/kley-pva/, /shop/shurupy/fs/tip-shurup-po-derevu/), while product
names are in Cyrillic. Queries can be in Russian, Ukrainian or Latin, so we
compare everything through a lossy Latin "key".
"""

from __future__ import annotations

import re

_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "ґ": "g", "д": "d", "е": "e",
    "ё": "e", "є": "e", "ж": "zh", "з": "z", "и": "i", "і": "i", "ї": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p",
    "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e",
    "ю": "yu", "я": "ya", "'": "", "’": "", "ʼ": "",
}

# Words that carry no meaning for matching.
STOPWORDS = {
    "po", "dlya", "dlia", "na", "s", "z", "i", "v", "u", "iz", "ta", "and",
    "sht", "mm", "sm", "kg", "g", "l", "ml", "m", "upak", "up", "nabor",
    "fs", "shop", "ua", "tip",
}

_DIM_RE = re.compile(r"(\d)\s*[xх×*]\s*(\d)", re.IGNORECASE)
_DEC_ZERO_RE = re.compile(r"(\d+)[.,]0+(?!\d)")
_DEC_RE = re.compile(r"(\d+),(\d+)")


def translit(text: str) -> str:
    out = []
    for ch in text.lower():
        out.append(_TRANSLIT.get(ch, ch))
    return "".join(out)


def normalise(text: str) -> str:
    """Lower-case, unify dimensions (4,0х50 -> 4x50) and transliterate."""
    t = text.lower()
    t = _DEC_ZERO_RE.sub(r"\1", t)  # 4,0 -> 4
    t = _DEC_RE.sub(r"\1.\2", t)  # 3,5 -> 3.5
    t = _DIM_RE.sub(r"\1x\2", t)  # 4 х 50 -> 4x50
    t = _DIM_RE.sub(r"\1x\2", t)  # second pass for 4x50x10
    return translit(t)


def tokens(text: str) -> list[str]:
    """Meaningful tokens of a text, in transliterated form."""
    t = normalise(text)
    raw = re.findall(r"[a-z]+|\d+(?:\.\d+)?(?:x\d+(?:\.\d+)?)*", t)
    return [w for w in raw if w not in STOPWORDS and (len(w) > 1 or w.isdigit())]


def _stem(word: str) -> str:
    if word[0].isdigit():
        return word
    # Crude stemming: drop grammatical endings so shurup/shurupy/shurupov meet.
    if len(word) <= 4:
        return word
    return word[: max(4, len(word) - 2)]


def token_hit(q: str, candidates: list[str]) -> bool:
    if q[0].isdigit():
        return q in candidates
    s = _stem(q)
    return any(c.startswith(s) or (len(c) >= 4 and q.startswith(_stem(c))) for c in candidates)


def score(query_tokens: list[str], text: str) -> float:
    """Share of query tokens found in text (0..1)."""
    if not query_tokens:
        return 0.0
    cand = tokens(text)
    hits = sum(1 for q in query_tokens if token_hit(q, cand))
    return hits / len(query_tokens)
