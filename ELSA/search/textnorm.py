"""Text normalisation shared by the index, the lexical (BM25) search and the planner.

Persian text arrives in many spellings (Arabic ي/ك, ZWNJ half-spaces, Persian vs
ASCII digits, diacritics). Both the indexed text and the query go through the
same function, so they meet in the middle without any word lists."""
from __future__ import annotations

import re
from typing import Iterable

_TRANSLATE = str.maketrans({
    "ي": "ی", "ى": "ی", "ئ": "ی", "ك": "ک", "ة": "ه", "ۀ": "ه",
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ؤ": "و",
    "ـ": "", "\u200d": "", "\u200c": " ", "\u00a0": " ", "_": " ",
    **{chr(0x06F0 + i): str(i) for i in range(10)},   # ۰-۹
    **{chr(0x0660 + i): str(i) for i in range(10)},   # ٠-٩
})
_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u06D6-\u06ED]")
_TOKEN = re.compile(r"\w+", re.UNICODE)


def normalize(text: str) -> str:
    text = _DIACRITICS.sub("", (text or "").translate(_TRANSLATE))
    return " ".join(text.casefold().split())


def tokenize(text: str) -> list[str]:
    return _TOKEN.findall(normalize(text))


def fts_match_query(terms: Iterable[str], *, max_terms: int = 24) -> str:
    """Build a safe FTS5 MATCH expression: OR of quoted tokens, prefix for long ones."""
    seen: list[str] = []
    for term in terms:
        for token in tokenize(term):
            if (len(token) >= 2 or token.isdigit()) and token not in seen:
                seen.append(token)
    parts = []
    for token in seen[:max_terms]:
        safe = token.replace('"', "")
        parts.append(f'"{safe}"*' if len(safe) >= 4 else f'"{safe}"')
    return " OR ".join(parts)
