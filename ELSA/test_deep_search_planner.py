"""Offline tests: per-request search planning, rank fusion and the deep_search tool."""
from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path

import search.deep as deep
import search.planner as planner
import search.semantic as semantic
import tools.file_query_tools as fq


def run(coro):
    return asyncio.run(coro)


GOOD = json.dumps({"keywords": ["resume", "cv", "رزومه", "curriculum"], "queries": ["work experience and education"],
                   "types": ["pdf", "not-a-real-type"]})


def test_plan_parsing_is_defensive():
    plan = planner.parse_plan(f"Sure! here you go:\n{GOOD}\nbye", "رزومه من")
    assert plan and plan.source == "llm" and "resume" in plan.keywords
    assert plan.types == "pdf"                                   # unknown types dropped
    assert "رزومه" in plan.keywords and plan.keywords.count("رزومه") == 1   # user's word kept once
    assert planner.parse_plan("not json at all", "x") is None
    assert planner.parse_plan('{"keywords": [], "queries": []}', "x") is None
    wild = planner.parse_plan(json.dumps({"keywords": ["a" * 200, "ok", "ok", 5], "queries": "no"}), "q")
    assert wild.keywords[:2] == ["ok", "5"]                      # overlong dropped, deduped


def test_plan_search_uses_model_caches_and_falls_back():
    planner._CACHE.clear()
    calls = {"n": 0}

    class LLM:
        async def chat(self, **kw):
            calls["n"] += 1
            return GOOD

    first = run(planner.plan_search("رزومه من رو پیدا کن", llm=LLM()))
    second = run(planner.plan_search("رزومه من رو پیدا کن", llm=LLM()))
    assert first.source == "llm" and second is first and calls["n"] == 1     # cached

    class Limited:
        async def chat(self, **kw):
            raise RuntimeError("Groq rate limited")

    planner._CACHE.clear()
    fallback = run(planner.plan_search("tax form 2023", llm=Limited()))
    assert fallback.source == "rules" and fallback.keywords        # still searches
    assert not planner._CACHE                                      # failures are not cached

    class Slow:
        async def chat(self, **kw):
            await asyncio.sleep(5)

    old = planner.PLANNER_TIMEOUT
    planner.PLANNER_TIMEOUT = 0.05
    try:
        assert run(planner.plan_search("slow one", llm=Slow())).source == "rules"
    finally:
        planner.PLANNER_TIMEOUT = old


def test_expanded_keywords_match_names_across_languages():
    assert deep.expanded_name_score("Resume_2024.pdf", ["resume", "cv"]) >= 0.7
    assert deep.expanded_name_score("notes.txt", ["resume", "cv"]) == 0.0
    assert deep.expanded_name_score("resume_cv.pdf", ["resume", "cv"]) > deep.expanded_name_score("resume.pdf", ["resume", "cv"])


def _hit(path, name=0.0, mtime=1_700_000_000.0):
    return deep.Hit(path, name_score=name, mtime=mtime)


def test_fusion_rewards_agreement_and_labels_confidence_without_cosine_thresholds():
    name_hits = {"/a/both.pdf": _hit("/a/both.pdf", 1.0), "/a/name_only.pdf": _hit("/a/name_only.pdf", 0.9)}
    # scores can be tiny for another embedding model; only ranks matter
    semantic_scores = {"/a/both.pdf": 0.02, "/a/meaning_only.pdf": 0.019, "/a/lex.pdf": 0.018}
    detail = {"/a/lex.pdf": {"lexical": True}, "/a/both.pdf": {"dense": 0.4}}
    ranked = deep.merge(name_hits, semantic_scores, now=1_700_000_100.0, limit=10, detail=detail)
    order = [h.path for h in ranked]
    assert order[0] == "/a/both.pdf", order
    by = {h.path: h for h in ranked}
    assert by["/a/both.pdf"].confidence == "strong"
    assert by["/a/name_only.pdf"].confidence == "likely" and by["/a/name_only.pdf"].reasons == ["name"]
    assert by["/a/lex.pdf"].reasons == ["content"] and by["/a/lex.pdf"].confidence == "likely"
    assert by["/a/meaning_only.pdf"].reasons == ["meaning"] and by["/a/meaning_only.pdf"].confidence == "possible"


def test_weak_meaning_only_hits_are_capped():
    weak = {f"/w/{i}.txt": 0.5 - i * 0.01 for i in range(12)}
    ranked = deep.merge({}, {k: v for k, v in weak.items()}, limit=20)
    assert 0 < len(ranked) <= 5 and all(h.confidence == "possible" for h in ranked)


class _FakeLLM:
    async def chat(self, **kw):
        return GOOD


def _setup_tool(tmp, retrieved):
    saved = (fq.resolve_roots, planner.plan_search, semantic.hybrid_retrieve, semantic.active_search_model, semantic.start_background_index)
    fq.resolve_roots = lambda names: [Path(tmp)]

    async def fake_plan(query, language="fa", *, llm=None):
        return planner.parse_plan(GOOD, query)
    planner.plan_search = fake_plan

    async def fake_retrieve(*a, **k):
        return dict(retrieved)
    semantic.hybrid_retrieve = fake_retrieve

    async def fake_model():
        return "bge-m3"
    semantic.active_search_model = fake_model
    started = []
    semantic.start_background_index = lambda root, **k: started.append(root) or True
    return saved, started


def _restore(saved):
    fq.resolve_roots, planner.plan_search, semantic.hybrid_retrieve, semantic.active_search_model, semantic.start_background_index = saved


def test_deep_search_finds_english_file_for_persian_request_and_starts_indexing():
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "Resume_2024.pdf").write_bytes(b"%PDF-1.4")
        (Path(tmp) / "holiday.jpg").write_bytes(b"x")
        saved, started = _setup_tool(tmp, {"mode": "none", "chunks": [], "files_indexed": 0})
        try:
            result = run(fq.deep_search("رزومه من رو پیدا کن", language="en"))
        finally:
            _restore(saved)
        assert result.ok and "Resume_2024.pdf" in result.text and "holiday.jpg" not in result.text, result.text
        assert "[name; likely]" in result.text
        assert started == ["home"] and "background" in result.text
        item = result.data["items"][0]
        assert item["reasons"] == ["name"] and result.data["plan"]["source"] == "llm"


def test_deep_search_reports_keyword_only_mode_and_content_hits():
    with tempfile.TemporaryDirectory() as tmp:
        doc = Path(tmp) / "contract.txt"
        doc.write_text("landlord rent agreement", encoding="utf-8")
        chunk = {"path": str(doc), "chunk_index": 0, "score": 0.9, "dense": None, "lexical": True, "text": "landlord rent agreement"}
        saved, started = _setup_tool(tmp, {"mode": "lexical", "chunks": [chunk], "files_indexed": 3})
        try:
            result = run(fq.deep_search("the rent agreement from my landlord", language="en"))
        finally:
            _restore(saved)
        assert "contract.txt" in result.text and "content" in result.text
        assert "keywords only" in result.text and not started


def test_deep_search_with_nothing_found_is_honest():
    with tempfile.TemporaryDirectory() as tmp:
        saved, _ = _setup_tool(tmp, {"mode": "hybrid", "chunks": [], "files_indexed": 5})
        try:
            result = run(fq.deep_search("zzqqxx nothing", language="en"))
        finally:
            _restore(saved)
        assert "nothing relevant" in result.text.lower()


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"Deep Search planner/fusion tests passed ({len(tests)}/{len(tests)})")
