"""Pick the memories that matter for THIS message instead of always injecting
the newest 30 (smaller prompt, less RAM, more relevant answers)."""
from __future__ import annotations

import asyncio
import re

import numpy as np

from config import MEMORY_EMBEDDING_MODEL
from memory.service import (
    get_memory_embeddings,
    get_memory_records,
    save_memory_embeddings,
)

POOL_LIMIT = 200       # how many memories are considered
SMALL_ENOUGH = 12      # up to this many, just include everything
TOP_K = 8              # relevant memories to include
ALWAYS_NEWEST = 3      # the latest facts are often what the user means
MIN_SCORE = 0.30
EMBED_TIMEOUT = 5.0


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[\w\u0600-\u06FF]{3,}", text.lower())}


def keyword_rank(query: str, records: list[dict], k: int) -> list[dict]:
    """Fallback when embeddings are unavailable: word overlap."""
    wanted = _tokens(query)
    scored = []
    for record in records:
        overlap = len(wanted & _tokens(record["content"]))
        if overlap:
            scored.append((overlap, record))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [record for _, record in scored[:k]]


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    denom = (float(np.linalg.norm(a)) or 1.0) * (float(np.linalg.norm(b)) or 1.0)
    return float(np.dot(a, b) / denom)


async def _embed(texts: list[str]) -> list[list[float]]:
    from search.semantic import OllamaEmbedder

    embedder = OllamaEmbedder(MEMORY_EMBEDDING_MODEL)
    try:
        return [vector.tolist() for vector in await embedder.embed(texts)]
    finally:
        await embedder.close()


def _merge(records: list[dict], picked: list[dict]) -> list[str]:
    """Newest-first records -> chosen contents in chronological order."""
    chosen_ids = {r["id"] for r in picked}
    chosen_ids.update(r["id"] for r in records[:ALWAYS_NEWEST])
    return [r["content"] for r in reversed(records) if r["id"] in chosen_ids]


async def relevant_memories(query: str, *, embed=_embed) -> list[str]:
    records = await get_memory_records(POOL_LIMIT)
    if len(records) <= SMALL_ENOUGH:
        return [r["content"] for r in reversed(records)]
    if not query.strip():
        return [r["content"] for r in reversed(records[:SMALL_ENOUGH])]

    try:
        async def work() -> list[dict]:
            stored = await get_memory_embeddings([r["id"] for r in records], MEMORY_EMBEDDING_MODEL)
            missing = [r for r in records if r["id"] not in stored]
            if missing:
                vectors = await embed([r["content"] for r in missing])
                fresh = {r["id"]: v for r, v in zip(missing, vectors)}
                await save_memory_embeddings(fresh, MEMORY_EMBEDDING_MODEL)
                stored.update(fresh)
            query_vector = np.asarray((await embed([query]))[0], dtype=np.float32)
            scored = [
                (_cosine(query_vector, np.asarray(stored[r["id"]], dtype=np.float32)), r)
                for r in records
                if r["id"] in stored
            ]
            scored.sort(key=lambda item: item[0], reverse=True)
            return [r for score, r in scored[:TOP_K] if score >= MIN_SCORE]

        picked = await asyncio.wait_for(work(), timeout=EMBED_TIMEOUT)
    except Exception:
        picked = keyword_rank(query, records, TOP_K)

    return _merge(records, picked)
