"""Offline regression tests for Deep Search v4 phase-1 index safety."""
from __future__ import annotations

import asyncio
import sqlite3
import tempfile
import time
from pathlib import Path

import numpy as np

import search.semantic as semantic


def _scan_meta(complete=True, truncated=False, denied=None, errors=None):
    return {
        "complete": complete,
        "truncated": truncated,
        "denied_directories": denied or [],
        "scan_errors": errors or [],
    }


class _GoodEmbedder:
    def __init__(self, model):
        self.model = model

    async def embed(self, texts):
        return [np.asarray([1.0, 0.0], dtype=np.float32) for _ in texts]

    async def close(self):
        pass


def test_incomplete_scan_indexes_what_it_saw_but_never_prunes():
    async def scenario():
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "root"
            root.mkdir()
            (root / "new.txt").write_text("new searchable text", encoding="utf-8")
            db = Path(temp) / "index.sqlite"
            old = (root / "old.txt").resolve()

            old_db, old_scan, old_embedder = semantic.DB_PATH, semantic._scan_searchable_files, semantic.OllamaEmbedder
            try:
                semantic.DB_PATH = db
                conn = semantic._connect()
                conn.execute(
                    "INSERT INTO semantic_files(path,root,mtime_ns,size,indexed_at) VALUES(?,?,?,?,?)",
                    (str(old), str(root), 1, 1, time.time()),
                )
                conn.execute(
                    "INSERT INTO semantic_chunks(path,chunk_index,text,embedding,dim) VALUES(?,?,?,?,?)",
                    (str(old), 0, "last good", np.asarray([1, 0], dtype=np.float32).tobytes(), 2),
                )
                conn.commit(); conn.close()
                new = (root / "new.txt").resolve()
                semantic._scan_searchable_files = lambda r, m: ([new], _scan_meta(False, True))
                semantic.OllamaEmbedder = _GoodEmbedder
                result = await semantic.build_index(root=str(root), model="fake", max_files=1)
                assert result["scan_complete"] is False and result["scan_truncated"] is True
                conn = sqlite3.connect(db)
                live = [r[0] for r in conn.execute("SELECT path FROM semantic_files")]
                staged = conn.execute("SELECT COUNT(*) FROM semantic_files_stage").fetchone()[0]
                conn.close()
                # New contract: an incomplete scan still indexes what it saw (so a big
                # Home folder is usable), but it NEVER prunes the existing index.
                assert result["partial"] is True and staged == 0
                assert set(live) == {str(old), str(new)}, live
                conn = sqlite3.connect(db)
                kept = conn.execute("SELECT text FROM semantic_chunks WHERE path = ?", (str(old),)).fetchone()
                conn.close()
                assert kept and kept[0] == "last good"
            finally:
                semantic.DB_PATH, semantic._scan_searchable_files, semantic.OllamaEmbedder = old_db, old_scan, old_embedder
    asyncio.run(scenario())


def test_complete_scan_prunes_deleted_files_under_root_even_if_owned_by_nested_root():
    async def scenario():
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "home"
            nested = root / "Desktop"
            nested.mkdir(parents=True)
            keep = nested / "keep.txt"
            keep.write_text("current", encoding="utf-8")
            gone = nested / "gone.txt"
            db = Path(temp) / "index.sqlite"
            old_db, old_scan, old_embedder, old_extract = semantic.DB_PATH, semantic._scan_searchable_files, semantic.OllamaEmbedder, semantic.extract_text
            try:
                semantic.DB_PATH = db
                conn = semantic._connect()
                for path, owner in ((keep, nested), (gone, nested)):
                    conn.execute(
                        "INSERT INTO semantic_files(path,root,mtime_ns,size,indexed_at) VALUES(?,?,?,?,?)",
                        (str(path.resolve()), str(owner.resolve()), 1, 1, time.time()),
                    )
                    conn.execute(
                        "INSERT INTO semantic_chunks(path,chunk_index,text,embedding,dim) VALUES(?,?,?,?,?)",
                        (str(path.resolve()), 0, "old", np.asarray([1, 0], dtype=np.float32).tobytes(), 2),
                    )
                conn.commit(); conn.close()
                semantic._scan_searchable_files = lambda r, m: ([keep.resolve()], _scan_meta())
                semantic.extract_text = lambda path, **kwargs: "fresh current content"
                semantic.OllamaEmbedder = _GoodEmbedder
                result = await semantic.build_index(root=str(root), model="fake", force=False)
                assert result["scan_complete"] is True
                conn = sqlite3.connect(db)
                live = {r[0] for r in conn.execute("SELECT path FROM semantic_files")}
                chunks = {r[0] for r in conn.execute("SELECT path FROM semantic_chunks")}
                conn.close()
                assert live == {str(keep.resolve())}
                assert chunks == {str(keep.resolve())}
            finally:
                semantic.DB_PATH, semantic._scan_searchable_files, semantic.OllamaEmbedder, semantic.extract_text = old_db, old_scan, old_embedder, old_extract
    asyncio.run(scenario())


def test_real_scanner_reports_truncation_instead_of_claiming_complete():
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "a.txt").write_text("a", encoding="utf-8")
        (root / "b.txt").write_text("b", encoding="utf-8")
        files, status = semantic._scan_searchable_files(root, 1)
        assert len(files) == 1
        assert status["truncated"] is True
        assert status["complete"] is False


def test_nested_root_search_membership_uses_path_not_single_owner():
    # This validates the same containment rule used by semantic/retrieval SQL.
    root = Path("/Users/test")
    nested_file = str(root / "Desktop" / "project.py")
    assert semantic._path_is_within(nested_file, root)
    assert semantic._path_is_within(nested_file, root / "Desktop")
    assert not semantic._path_is_within(str(root / "Documents" / "x.txt"), root / "Desktop")


def test_memory_embedding_model_is_independent_of_search_model():
    import config
    assert config.MEMORY_EMBEDDING_MODEL == "nomic-embed-text"


def test_overlapping_index_roots_are_detected():
    assert semantic._roots_overlap("/Users/test", "/Users/test/Desktop")
    assert semantic._roots_overlap("/Users/test/Desktop", "/Users/test")
    assert not semantic._roots_overlap("/Users/test/Desktop", "/Users/test/Documents")


if __name__ == "__main__":
    tests = [
        test_incomplete_scan_indexes_what_it_saw_but_never_prunes,
        test_complete_scan_prunes_deleted_files_under_root_even_if_owned_by_nested_root,
        test_real_scanner_reports_truncation_instead_of_claiming_complete,
        test_nested_root_search_membership_uses_path_not_single_owner,
        test_memory_embedding_model_is_independent_of_search_model,
        test_overlapping_index_roots_are_detected,
    ]
    for test in tests:
        test()
        print(f"ok {test.__name__}")
    print(f"Deep Search phase-1 tests passed ({len(tests)}/{len(tests)})")
