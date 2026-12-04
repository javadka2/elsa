"""Deep Search v3: fuzzy file names + meaning (semantic index) + metadata filters,
merged into one ranking with a reason for every hit."""
from __future__ import annotations

import difflib
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from conversation.normalize import routing_text
from search import taxonomy
from search.fileindex import MAX_SECONDS, iter_files

STOP = set("""فایل فایلی فایلا پوشه پیدا کن کنید بگرد برام برای من رو را یه یک که توی تو از با درباره مربوط به این اون
بده نشون دارم هست بود چی کجا کدوم file files folder find search show me my the a an of for about with where which is""".split())
RRF_K = 60            # Reciprocal Rank Fusion constant: ranks, not raw scores, are combined
RECENCY_WEIGHT = 0.25  # tie-breaker only (fraction of one rank-1 contribution)


def tokens(query: str) -> list[str]:
    folded = routing_text(query).casefold()
    return [t for t in re.findall(r"[\w\u0600-\u06FF]{2,}", folded) if t not in STOP]


def name_score(query_tokens: list[str], file_name: str) -> float:
    """0..1: share of query words found (exactly or approximately) in the file name."""
    if not query_tokens:
        return 0.0
    stem = file_name.rsplit(".", 1)[0].casefold()
    words = [w for w in re.split(r"[^\w\u0600-\u06FF]+|_", stem) if w]
    hits = 0.0
    for token in query_tokens:
        if token in stem:
            hits += 1.0
        elif words:
            best = max(difflib.SequenceMatcher(None, token, w).ratio() for w in words)
            hits += best if best >= 0.75 else 0.0
    return hits / len(query_tokens)


def expanded_name_score(file_name: str, keywords: list[str]) -> float:
    """0..1 from planner keywords (synonyms/translations). Substring match only, so
    it stays cheap over thousands of files; several matching keywords raise confidence."""
    if not keywords:
        return 0.0
    stem = file_name.rsplit(".", 1)[0].casefold()
    folded = routing_text(stem).casefold()
    matched = sum(1 for k in keywords if len(k) >= 2 and (k.casefold() in stem or k.casefold() in folded))
    if not matched:
        return 0.0
    return min(1.0, 0.7 + 0.15 * (matched - 1))


@dataclass
class Hit:
    path: str
    name_score: float = 0.0
    semantic: float = 0.0       # fused retrieval score 0..1 for the best matching chunk
    dense: float | None = None  # cosine of that chunk (None if only the keyword index found it)
    lexical: bool = False       # the keyword (BM25) index found it
    mtime: float = 0.0
    size: int = 0
    reasons: list[str] = field(default_factory=list)
    confidence: str = ""        # "strong" | "likely" | "possible"
    fused: float = 0.0


def merge(
    name_hits: dict[str, Hit],
    semantic: dict[str, float],
    now: float | None = None,
    limit: int = 10,
    *,
    detail: dict[str, dict] | None = None,
) -> list[Hit]:
    """Fuse filename and content evidence with Reciprocal Rank Fusion.

    Raw cosine scores differ between embedding models, so no absolute cut-offs are
    used: files are ranked by how well each signal ranks them. Every hit says why
    it was returned and how much evidence there is (confidence), so the answer can
    be honest about weak matches.
    """
    now = now or time.time()
    merged = dict(name_hits)
    for path, score in semantic.items():
        hit = merged.setdefault(path, Hit(path))
        hit.semantic = max(hit.semantic, float(score))
        info = (detail or {}).get(path) or {}
        hit.dense = info.get("dense", hit.dense)
        hit.lexical = bool(info.get("lexical", hit.lexical))

    name_rank = {p: r for r, p in enumerate(
        sorted((p for p, h in merged.items() if h.name_score > 0),
               key=lambda p: (-merged[p].name_score, -merged[p].mtime)), start=1)}
    sem_rank = {p: r for r, p in enumerate(
        sorted((p for p, h in merged.items() if h.semantic > 0), key=lambda p: -merged[p].semantic), start=1)}

    for path, hit in merged.items():
        age_days = max(0.0, (now - hit.mtime) / 86400) if hit.mtime else 365
        recency = RECENCY_WEIGHT / (1.0 + age_days / 30)
        total = recency
        if path in name_rank:
            total += hit.name_score / (RRF_K + name_rank[path])
        if path in sem_rank:
            total += 1.0 / (RRF_K + sem_rank[path])
        hit.fused = total / (2.0 / (RRF_K + 1))                    # ~0..1: both signals at rank 1

        # Evidence is judged by WHICH signals found the file, never by raw score
        # size (that differs between embedding models and between index sizes).
        has_name = hit.name_score >= 0.5
        has_lex = hit.lexical
        has_dense = hit.dense is not None or (hit.semantic > 0 and not hit.lexical)
        hit.reasons = []
        if has_name:
            hit.reasons.append("name")
        if has_lex:
            hit.reasons.append("content")
        elif has_dense:
            hit.reasons.append("meaning")
        hit.confidence = (
            "strong" if (has_name and (has_lex or has_dense)) or (has_lex and hit.dense is not None)
            else "likely" if has_name or has_lex
            else "possible"
        )

    ranked = sorted(merged.values(), key=lambda h: h.fused, reverse=True)
    # Evidence from the meaning index alone is the weakest kind: keep a handful.
    weak_budget, out = 5, []
    for hit in ranked:
        if hit.name_score <= 0 and hit.semantic <= 0:
            continue
        if hit.confidence == "possible":
            if weak_budget <= 0:
                continue
            weak_budget -= 1
        out.append(hit)
        if len(out) >= limit:
            break
    return out


def scan_names(query_tokens: list[str], roots: list[Path], types: list, *, min_score: float = 0.5,
               keywords: list[str] | None = None) -> tuple[dict[str, Hit], bool, list[str]]:
    counters = {"scanned": 0, "truncated": False}
    denied: list[str] = []
    hits: dict[str, Hit] = {}
    deadline = time.monotonic() + MAX_SECONDS
    for entry in iter_files(roots, recursive=True, include_hidden=False, deadline=deadline, counters=counters, denied=denied):
        if types and not taxonomy.matches(entry.name, types):
            continue
        score = max(name_score(query_tokens, entry.name), expanded_name_score(entry.name, keywords or []))
        if score >= min_score:
            try:
                stat = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            hits[entry.path] = Hit(entry.path, name_score=score, mtime=stat.st_mtime, size=stat.st_size)
    return hits, counters["truncated"], denied


def stat_hit(hit: Hit) -> Hit:
    if not hit.mtime:
        try:
            stat = Path(hit.path).stat()
            hit.mtime, hit.size = stat.st_mtime, stat.st_size
        except OSError:
            pass
    return hit
