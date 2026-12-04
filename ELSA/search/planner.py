"""Search planner: lets the model think about each request before searching.

The user's words rarely match file names or contents literally ("رزومه" vs
resume_2024.pdf, "the contract from the landlord", "فاکتور خرید لپ‌تاپ"). Instead
of fixed word lists, the planner asks the router model for a small JSON plan:
keywords (synonyms / translations / spelling variants), rewritten queries for the
embedding search, and file types. If the model is unavailable, rate-limited or
answers badly, a rule-based plan is used, so searching never depends on it.
"""
from __future__ import annotations

import asyncio
import json
import re
from collections import OrderedDict
from dataclasses import dataclass, field

from search import deep, taxonomy
from search.textnorm import normalize

_CACHE: "OrderedDict[str, SearchPlan]" = OrderedDict()
_CACHE_SIZE = 64
PLANNER_TIMEOUT = 7.0


@dataclass
class SearchPlan:
    keywords: list[str] = field(default_factory=list)   # words likely in a file NAME or its text
    queries: list[str] = field(default_factory=list)    # rewrites for the embedding search
    types: str = ""                                     # comma separated taxonomy keys
    source: str = "rules"                               # "llm" or "rules"


def rule_plan(query: str) -> SearchPlan:
    return SearchPlan(keywords=deep.tokens(query), queries=[], types="", source="rules")


def _system_prompt() -> str:
    keys = ", ".join(t.key for t in taxonomy.TYPES)
    return (
        "You turn a request to find a file on the user's Mac into a search plan. "
        "The user writes Persian or English; files may be named or written in either, "
        "often with underscores, dates, abbreviations or transliterated words.\n"
        "Reply with ONE JSON object only, no prose:\n"
        '{"keywords": [...], "queries": [...], "types": [...]}\n'
        "- keywords: 4-14 short words likely to appear in the file NAME or its text. "
        "Include translations in BOTH languages, transliterations, common abbreviations and "
        "spelling variants of the important words. Never include generic words such as "
        "file, folder, document, find, show, فایل, پوشه, پیدا, نشون.\n"
        "- queries: 1-3 short rewrites that describe what the file's content would say, "
        "as if written by someone who owns such a file. Use the language(s) the file is most "
        "likely written in; add an English one if the topic is technical.\n"
        f"- types: only if the request names a kind of file, a subset of: {keys}; otherwise [].\n"
        "Do not invent file names, paths or facts."
    )


def _extract_json(raw: str) -> dict | None:
    if not isinstance(raw, str):
        return None
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(raw[start:end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _clean_list(value, *, limit: int, max_len: int) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        text = re.sub(r"\s+", " ", str(item or "")).strip()
        if text and len(text) <= max_len and text.casefold() not in {o.casefold() for o in out}:
            out.append(text)
        if len(out) >= limit:
            break
    return out


def parse_plan(raw: str, query: str) -> SearchPlan | None:
    data = _extract_json(raw)
    if data is None:
        return None
    keywords = _clean_list(data.get("keywords"), limit=16, max_len=40)
    queries = _clean_list(data.get("queries"), limit=3, max_len=200)
    wanted = data.get("types")
    type_keys = [str(t) for t in wanted] if isinstance(wanted, list) else []
    valid = {t.key for t in taxonomy.TYPES}
    types = ",".join(k for k in type_keys if k in valid)
    if not keywords and not queries:
        return None
    # Keep the user's own words in the mix: they are always a valid signal.
    for token in deep.tokens(query):
        if token.casefold() not in {k.casefold() for k in keywords}:
            keywords.append(token)
    return SearchPlan(keywords=keywords[:20], queries=queries, types=types, source="llm")


async def plan_search(query: str, language: str = "fa", *, llm=None) -> SearchPlan:
    key = normalize(query)
    if key in _CACHE:
        _CACHE.move_to_end(key)
        return _CACHE[key]
    if llm is None:
        try:
            from llm.runtime import get_llm
            llm = get_llm()
        except Exception:
            llm = None
    plan: SearchPlan | None = None
    if llm is not None:
        try:
            from config import ROUTER_KEEP_ALIVE, ROUTER_MODEL, ROUTER_NUM_CTX
            raw = await asyncio.wait_for(
                llm.chat(
                    model=ROUTER_MODEL,
                    messages=[
                        {"role": "system", "content": _system_prompt()},
                        {"role": "user", "content": query},
                    ],
                    json_mode=True,
                    temperature=0.0,
                    keep_alive=ROUTER_KEEP_ALIVE,
                    num_ctx=ROUTER_NUM_CTX,
                ),
                timeout=PLANNER_TIMEOUT,
            )
            plan = parse_plan(raw, query)
        except Exception:
            plan = None            # rate limit, timeout, bad JSON ...: fall back quietly
    if plan is None:
        return rule_plan(query)    # not cached: try the model again next time
    _CACHE[key] = plan
    while len(_CACHE) > _CACHE_SIZE:
        _CACHE.popitem(last=False)
    return plan
