"""Offline tests for the hybrid index engine (dense + BM25 + RRF, model-aware, fault tolerant).

A deterministic fake embedder (hashed bag of words) replaces Ollama, so these run
anywhere and prove behaviour, not model quality."""
from __future__ import annotations

import asyncio
import os
import sqlite3
import shutil
import tempfile
import time
import uuid
import zlib
from pathlib import Path

import numpy as np

import search.semantic as semantic
from search.textnorm import tokenize


def _vector(text: str, dim: int) -> np.ndarray:
    v = np.zeros(dim, dtype=np.float32)
    for token in tokenize(text):
        v[zlib.crc32(token.encode()) % dim] += 1.0
    if not v.any():
        v[0] = 1.0
    return v


class FakeEmbedder:
    """dim depends on the model name, so a model switch is visible."""
    down = False
    poison: str | None = None
    calls = 0

    def __init__(self, model):
        self.model = model
        self.dim = 48 if "b" in model.split("-")[-1] else 32

    async def embed(self, texts):
        FakeEmbedder.calls += 1
        if FakeEmbedder.down:
            raise ConnectionError("embedding service is down")
        if FakeEmbedder.poison and any(FakeEmbedder.poison in t for t in texts):
            raise RuntimeError("cannot embed this file")
        return [_vector(t, self.dim) for t in texts]

    async def close(self):
        pass


class Env:
    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "docs"
        self.root.mkdir()
        self.saved = (semantic.DB_PATH, semantic.OllamaEmbedder)
        semantic.DB_PATH = Path(self.tmp.name) / "index.sqlite"
        semantic.OllamaEmbedder = FakeEmbedder
        semantic._FTS_OK.clear()
        semantic._FTS_CHECKED.clear()
        FakeEmbedder.down, FakeEmbedder.poison, FakeEmbedder.calls = False, None, 0
        return self

    def __exit__(self, *a):
        semantic.DB_PATH, semantic.OllamaEmbedder = self.saved
        self.tmp.cleanup()

    def write(self, name, text, mtime=None):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        if mtime:
            os.utime(path, (mtime, mtime))
        return path

    def rows(self, sql, args=()):
        conn = sqlite3.connect(semantic.DB_PATH)
        try:
            return conn.execute(sql, args).fetchall()
        finally:
            conn.close()

    async def build(self, model="model-a", **kw):
        return await semantic.build_index(root=str(self.root), model=model, **kw)

    async def search(self, query, model="model-a", **kw):
        return await semantic.hybrid_retrieve(query, root=str(self.root), model=model, auto_index=False, **kw)


def run(coro):
    return asyncio.run(coro)


def test_hybrid_finds_by_meaning_and_by_exact_words_in_both_languages():
    async def scenario():
        with Env() as e:
            e.write("march.txt", "invoice payment due amount total", mtime=1_700_000_000)
            e.write("recipe.txt", "flour sugar eggs bake oven")
            e.write("notes.txt", "meeting agenda attendees")
            e.write("book.txt", "کتاب‌های آموزشی پایتون برای مبتدیان")
            e.write("sales.txt", "گزارش فروش ماهانه شرکت")
            result = await e.build()
            assert result["scan_complete"] and result["mode"] == "hybrid", result
            top = (await e.search("invoice payment"))["chunks"][0]["path"]
            assert top.endswith("march.txt"), top
            # Arabic kaf/yeh spelling and ZWNJ in the query still hit the Persian text
            hit = (await e.search("كتاب هاي پايتون"))["chunks"]
            assert hit and hit[0]["path"].endswith("book.txt"), hit
            hit = (await e.search("فروش ماهانه"))["chunks"]
            assert hit[0]["path"].endswith("sales.txt")
    run(scenario())


def test_planner_keywords_find_files_the_user_phrasing_cannot():
    async def scenario():
        with Env() as e:
            e.write("resume_2024.txt", "work experience education skills")
            e.write("other.txt", "completely unrelated gardening tips")
            await e.build()
            # The user said "رزومه" (no shared word with the file name); the planner supplies the English synonym.
            boosted = (await e.search("رزومه من", keywords=["resume", "cv"]))["chunks"]
            assert boosted and boosted[0]["path"].endswith("resume_2024.txt"), boosted
    run(scenario())


def test_model_change_reembeds_instead_of_silently_matching_nothing():
    async def scenario():
        with Env() as e:
            e.write("a.txt", "alpha invoice payment")
            e.write("b.txt", "beta travel plan")
            first = await e.build("model-a")
            assert first["indexed_files"] == 2
            again = await e.build("model-a")
            assert again["indexed_files"] == 0 and again["unchanged_files"] == 2
            switched = await e.build("model-b")                     # different dim, different model
            assert switched["indexed_files"] == 2, switched
            models = {r[0] for r in e.rows("SELECT model FROM semantic_files")}
            assert models == {"model-b"}, models
            res = await e.search("invoice payment", model="model-b")
            assert res["mode"] == "hybrid" and res["chunks"][0]["path"].endswith("a.txt")
    run(scenario())


def test_without_embedding_service_keyword_search_still_works_then_upgrades():
    async def scenario():
        with Env() as e:
            e.write("tax.txt", "annual tax declaration form")
            e.write("misc.txt", "random other text")
            FakeEmbedder.down = True
            built = await e.build()
            assert built["mode"] == "lexical" and built["indexed_files"] == 2, built
            res = await e.search("tax declaration")
            assert res["mode"] == "lexical" and res["chunks"][0]["path"].endswith("tax.txt")
            FakeEmbedder.down = False                              # service comes back
            upgraded = await e.build()
            assert upgraded["indexed_files"] == 2 and upgraded["mode"] == "hybrid", upgraded
            assert (await e.search("tax declaration"))["mode"] == "hybrid"
    run(scenario())


def test_one_bad_file_does_not_discard_the_rest():
    async def scenario():
        with Env() as e:
            e.write("good1.txt", "first good document")
            e.write("poison.txt", "POISON content that cannot be embedded")
            e.write("good2.txt", "second good document")
            FakeEmbedder.poison = "POISON"
            result = await e.build()
            assert result["indexed_files"] == 2 and len(result["errors"]) == 1, result
            assert {Path(r[0]).name for r in e.rows("SELECT path FROM semantic_files")} == {"good1.txt", "good2.txt"}
    run(scenario())


def test_service_dying_mid_run_finishes_remaining_files_for_keywords():
    async def scenario():
        with Env() as e:
            for i in range(9):
                e.write(f"f{i}.txt", f"document number {i} common words")
            real = FakeEmbedder.embed
            state = {"n": 0}

            async def flaky(self, texts):
                state["n"] += 1
                if state["n"] > 1:                                 # probe works, then it dies
                    raise ConnectionError("gone")
                return await real(self, texts)
            FakeEmbedder.embed = flaky
            try:
                result = await e.build()
            finally:
                FakeEmbedder.embed = real
            assert result["indexed_files"] >= 3, result            # tail indexed lexically
            assert "lexical" in {r[0] for r in e.rows("SELECT model FROM semantic_files")}
    run(scenario())


def test_deleted_files_vanish_from_results_and_keyword_index():
    async def scenario():
        with Env() as e:
            keep = e.write("keep.txt", "shared topic keep file")
            gone = e.write("gone.txt", "shared topic gone file")
            await e.build()
            gone.unlink()
            res = await e.search("shared topic")                   # before any rescan
            assert all(not c["path"].endswith("gone.txt") for c in res["chunks"])
            await e.build()                                        # complete scan prunes
            total = e.rows("SELECT COUNT(*) FROM semantic_chunks")[0][0]
            indexed = e.rows("SELECT COUNT(*) FROM semantic_chunks_fts")[0][0]
            assert total == indexed and total >= 1, (total, indexed)
            assert not e.rows("SELECT 1 FROM semantic_files WHERE path LIKE '%gone.txt'")
            assert keep.exists()
    run(scenario())


def test_legacy_index_rows_are_upgraded():
    async def scenario():
        with Env() as e:
            path = e.write("old.txt", "legacy indexed document text")
            conn = semantic._connect()
            st = path.stat()
            conn.execute("INSERT INTO semantic_files(path,root,mtime_ns,size,indexed_at) VALUES(?,?,?,?,?)",
                         (str(path.resolve()), str(e.root), st.st_mtime_ns, st.st_size, time.time()))
            conn.execute("INSERT INTO semantic_chunks(path,chunk_index,text,embedding,dim) VALUES(?,?,?,?,?)",
                         (str(path.resolve()), 0, "legacy indexed document text", np.ones(32, np.float32).tobytes(), 32))
            conn.commit(); conn.close()
            result = await e.build("nomic-embed-text")
            assert result["indexed_files"] == 1, result            # schema changed -> re-embedded
            assert e.rows("SELECT schema_version FROM semantic_files")[0][0] == semantic.SCHEMA_VERSION
    run(scenario())


def test_scan_keeps_the_newest_files_when_it_has_to_choose():
    with Env() as e:
        e.write("old.txt", "old", mtime=1_000_000_000)
        e.write("mid.txt", "mid", mtime=1_500_000_000)
        e.write("new.txt", "new", mtime=1_700_000_000)
        files, meta = semantic._scan_searchable_files(e.root, 2)
        assert [p.name for p in files] == ["new.txt", "mid.txt"] and meta["truncated"] and not meta["complete"]


def test_model_specific_prefixes_and_automatic_model_choice():
    assert semantic._doc_prefix("nomic-embed-text") == "search_document: "
    assert semantic._query_prefix("nomic-embed-text:latest") == "search_query: "
    assert semantic._doc_prefix("bge-m3") == "" and semantic._query_prefix("bge-m3") == ""

    async def scenario():
        real = semantic.installed_models
        try:
            async def only_nomic(**k): return ["nomic-embed-text"]
            semantic.installed_models = only_nomic
            assert await semantic.resolve_embedding_model("bge-m3") == "nomic-embed-text"
            async def both(**k): return ["nomic-embed-text", "bge-m3"]
            semantic.installed_models = both
            assert await semantic.resolve_embedding_model("bge-m3") == "bge-m3"
            async def nothing(**k): return []                      # Ollama not running
            semantic.installed_models = nothing
            assert await semantic.resolve_embedding_model("bge-m3") == "bge-m3"
        finally:
            semantic.installed_models = real
    run(scenario())


class FakeHome:
    """A fake home folder INSIDE the real one (the scanner's exclusion rules look at the real Home)."""
    def __enter__(self):
        self.home = Path.home() / f"elsa_scan_{uuid.uuid4().hex[:8]}"
        self.home.mkdir()
        self.saved_home = semantic.HOME
        semantic.HOME = self.home
        return self

    def __exit__(self, *a):
        semantic.HOME = self.saved_home
        shutil.rmtree(self.home, ignore_errors=True)

    def write(self, relative, text="content", mtime=None):
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        if mtime:
            os.utime(path, (mtime, mtime))
        return path


def test_app_data_logs_and_caches_never_crowd_out_documents():
    with FakeHome() as h:
        h.write("Library/Application Support/Google/updater.log", mtime=1_800_000_000)
        h.write("Library/Caches/state.json", mtime=1_800_000_000)
        h.write("Library/Application Support/Windsurf/languagepacks.json", mtime=1_800_000_000)
        h.write("Documents/run.log", mtime=1_800_000_000)
        h.write("Documents/notes.txt", mtime=1_000_000_000)             # old document
        h.write("Desktop/summary.md", mtime=1_500_000_000)
        h.write("projects/app.py", mtime=1_700_000_000)                 # newer than both documents
        files, meta = semantic._scan_searchable_files(h.home, 10)
        names = [p.name for p in files]
        assert names == ["summary.md", "notes.txt", "app.py"], names    # documents first, then code
        files, meta = semantic._scan_searchable_files(h.home, 2)
        assert [p.name for p in files] == ["summary.md", "notes.txt"] and meta["truncated"]   # budget goes to documents


def test_policy_excluded_rows_from_older_versions_are_cleaned_up_even_after_a_partial_scan():
    async def scenario():
        with Env() as e, FakeHome() as h:
            keep = h.write("Documents/notes.txt", "my notes", mtime=1_000_000_000)
            h.write("Documents/summary.md", "my summary", mtime=1_500_000_000)
            junk_cache = h.home / "Library" / "Caches" / "state.txt"
            junk_log = h.home / "Documents" / "run.log"
            conn = semantic._connect()
            for path in (keep, junk_cache, junk_log):
                conn.execute("INSERT INTO semantic_files(path,root,mtime_ns,size,indexed_at) VALUES(?,?,?,?,?)",
                             (str(path.resolve()) if path.exists() else str(path), str(h.home), 1, 1, time.time()))
                conn.execute("INSERT INTO semantic_chunks(path,chunk_index,text,embedding,dim) VALUES(?,?,?,?,?)",
                             (str(path.resolve()) if path.exists() else str(path), 0, "old text", np.ones(32, np.float32).tobytes(), 32))
            conn.commit(); conn.close()
            result = await semantic.build_index(root=str(h.home), model="model-a", max_files=1)   # truncated scan
            assert result["partial"] is True
            left = {Path(r[0]).name for r in e.rows("SELECT path FROM semantic_files")}
            assert "state.txt" not in left and "run.log" not in left, left
            assert "notes.txt" in left and "summary.md" in left, left   # incomplete scan never prunes real files
            total = e.rows("SELECT COUNT(*) FROM semantic_chunks")[0][0]
            assert total == e.rows("SELECT COUNT(*) FROM semantic_chunks_fts")[0][0]
    run(scenario())



def test_dependency_folders_are_skipped_but_business_vendor_folders_are_not():
    with FakeHome() as h:
        h.write("proj/go.mod", "module x")
        h.write("proj/vendor/zap/README.md", "third party readme")
        h.write("proj/vendor/zap/LICENSE.txt", "license")
        h.write("proj/docs/ARCHITECTURE.md", "our architecture")
        h.write("proj/.venv-less/lib/site-packages/pkg/README.md", "a package")
        h.write("Documents/Vendor/invoices.txt", "vendor invoices")             # no project marker: keep
        files, _ = semantic._scan_searchable_files(h.home, 50)
        names = sorted(p.name for p in files)
        assert {"ARCHITECTURE.md", "invoices.txt"} <= set(names), names
        assert "LICENSE.txt" not in names and not any("zap" in str(p) for p in files), files
        assert not any("site-packages" in str(p) for p in files)
        from search.common import path_in_dependency_dir
        assert path_in_dependency_dir(h.home / "proj/vendor/zap/README.md")
        assert not path_in_dependency_dir(h.home / "Documents/Vendor/invoices.txt")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"Hybrid index engine tests passed ({len(tests)}/{len(tests)})")
