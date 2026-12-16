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

# Category slugs and product names on the pages we read are Russian, so a
# Ukrainian query ("кутник монтажний") would match nothing but stray words.
# Map the most common hardware words by their stem (prefix match).
_UK_RU = {
    "кутник": "уголок", "кутов": "уголок", "гвинт": "винт", "провід": "провод",
    "дріт": "проволока", "стрічк": "лента", "цвях": "гвоздь", "фарб": "краска",
    "свердл": "сверло", "викрутк": "отвертка", "ключ": "ключ", "шайб": "шайба",
    "гайк": "гайка", "болт": "болт", "шуруп": "шуруп", "саморіз": "саморез",
    "дюбел": "дюбель", "клей": "клей", "плівк": "пленка", "труб": "труба",
    "дошк": "доска", "брус": "брус", "цегл": "кирпич", "плитк": "плитка",
    "шпаклівк": "шпаклевка", "штукатурк": "штукатурка", "ґрунтовк": "грунтовка",
    "грунтовк": "грунтовка", "пензл": "кисть", "пензел": "кисть", "валик": "валик",
    "щітк": "щетка", "ліхтар": "фонарь", "лампочк": "лампа", "вимикач": "выключатель",
    "розетк": "розетка", "подовжувач": "удлинитель", "дрил": "дрель", "молот": "молоток",
    "пилк": "пила", "ножиц": "ножницы", "рукавиц": "перчатки", "рукавичк": "перчатки",
    "мішк": "мешок", "мішок": "мешок", "відр": "ведро", "драбин": "лестница",
    "замок": "замок", "завіс": "петля", "петл": "петля", "ручк": "ручка",
    "герметик": "герметик", "піна": "пена", "піни": "пена", "ізоляц": "изоляция",
    "утеплювач": "утеплитель", "сітк": "сетка", "ланцюг": "цепь", "мотузк": "веревка",
    "хомут": "хомут", "кріплен": "крепление", "кріпильн": "крепежный",
    "монтажн": "монтажный", "металев": "металлический", "дерев'ян": "деревянный",
    "деревян": "деревянный", "пластиков": "пластиковый", "малярн": "малярный",
    "будівельн": "строительный", "меблев": "мебельный", "збільшен": "увеличенная",
    "потайн": "потайной", "головк": "головка", "чорн": "черный", "біл": "белый",
    "червон": "красный", "жовт": "желтый", "зелен": "зеленый", "синій": "синий",
    "сір": "серый", "дерев": "дерево", "демпферн": "демпферный",
}
_UK_KEYS = sorted(_UK_RU, key=len, reverse=True)
_WORD_RE = re.compile(r"[а-яёіїєґ'’ʼ]+", re.IGNORECASE)

# Words the site files under another name (used for picking a category only).
CATEGORY_ALIASES = {
    "vint": ["bolt"], "samorez": ["shurup"], "provod": ["kabel"], "kabel": ["provod"],
    "skotch": ["lenta"], "montazhnyy": ["krepezhnyy"],
}


def _uk_to_ru_word(m: re.Match) -> str:
    w = m.group(0)
    lw = w.lower().replace("’", "'").replace("ʼ", "'")
    if not any(ch in lw for ch in "іїєґ'") and lw not in _UK_RU:
        # Cheap guard: most Russian words pass through untouched.
        for k in _UK_KEYS:
            if lw.startswith(k) and _UK_RU[k][:3] != lw[:3]:
                return _UK_RU[k]
        return w
    for k in _UK_KEYS:
        if lw.startswith(k):
            return _UK_RU[k]
    return w


def uk_to_ru(text: str) -> str:
    return _WORD_RE.sub(_uk_to_ru_word, text)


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
    t = uk_to_ru(text.lower())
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
    if q[0].isdigit() or len(q) <= 3:
        # Numbers and short codes must match exactly: "пв" is not "пвс".
        return q in candidates
    s = _stem(q)
    return any(c.startswith(s) or (len(c) >= 4 and q.startswith(_stem(c))) for c in candidates)


def score(query_tokens: list[str], text: str, aliases: bool = False) -> float:
    """Share of query tokens found in text (0..1).

    With aliases=True a word also counts when the site's name for the same
    thing is there (the site sells machine screws, "винт", as "болт").
    """
    if not query_tokens:
        return 0.0
    cand = tokens(text)
    hits = sum(
        1 for q in query_tokens
        if token_hit(q, cand)
        or (aliases and any(token_hit(a, cand) for a in CATEGORY_ALIASES.get(q, ())))
    )
    return hits / len(query_tokens)
