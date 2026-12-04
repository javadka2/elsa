"""Regression tests for the Stage 2 ELSA stability fixes."""
import asyncio
import os
import sqlite3
import tempfile
import time
import zipfile
import sys
import types
from pathlib import Path

import numpy as np

import config
import search.common as search_common
import search.semantic as semantic
import tools.mac.files as file_tools


async def _empty(*args, **kwargs):
    return []


async def _noop(*args, **kwargs):
    return None


# The stability tests are offline: stub database-backed services before loading
# the registry/engine so they don't require a live database or aiosqlite.
memory_stub = types.ModuleType("memory.service")
for _name in (
    "get_memory_embeddings", "get_memory_records", "get_recent_messages",
    "get_recent_messages_timed", "get_memories", "search_messages",
):
    setattr(memory_stub, _name, _empty)
for _name in ("save_memory_embeddings", "save_message", "save_memory", "delete_message"):
    setattr(memory_stub, _name, _noop)
sys.modules["memory.service"] = memory_stub

reminders_stub = types.ModuleType("reminders.service")
for _name in (
    "create_recurring", "delete_recurring", "list_recurring",
    "upcoming_today", "get_due_recurring", "get_due_reminders",
    "mark_recurring_fired", "mark_reminder_done", "create_reminder",
):
    setattr(reminders_stub, _name, _empty)
sys.modules["reminders.service"] = reminders_stub

import tools.registry as registry
import conversation.engine as conversation_engine


def test_iter_files_skips_symlink_cycles():
    with tempfile.TemporaryDirectory() as temp:
        root = (Path(temp) / "root").resolve()
        root.mkdir()
        (root / "cycle").symlink_to(root, target_is_directory=True)
        assert list(search_common.iter_files(root, max_files=1)) == []


def test_zip_extract_rejects_existing_symlink_escape():
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        destination = base / "extract"
        outside_target = base / "extract_sibling"
        archive_path = base / "sample.zip"
        destination.mkdir()
        outside_target.mkdir()
        (destination / "link").symlink_to(outside_target, target_is_directory=True)
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("link/payload.txt", "must-not-escape")

        old_home = search_common.HOME
        try:
            search_common.HOME = base.resolve()
            try:
                file_tools.file_action(
                    "extract",
                    str(archive_path),
                    destination=str(destination),
                    overwrite=True,
                    language="en",
                )
                raise AssertionError("ZIP extraction should reject the symlink escape")
            except ValueError as error:
                assert "escapes the destination" in str(error)
            assert not (outside_target / "payload.txt").exists()
        finally:
            search_common.HOME = old_home


def test_invalid_numeric_config_falls_back():
    old_int = os.environ.get("ELSA_TEST_INVALID_INT")
    old_float = os.environ.get("ELSA_TEST_INVALID_FLOAT")
    try:
        os.environ["ELSA_TEST_INVALID_INT"] = "not-an-int"
        os.environ["ELSA_TEST_INVALID_FLOAT"] = "not-a-float"
        assert config.env_int("ELSA_TEST_INVALID_INT", 37) == 37
        assert config.env_float("ELSA_TEST_INVALID_FLOAT", 2.5) == 2.5
    finally:
        if old_int is None:
            os.environ.pop("ELSA_TEST_INVALID_INT", None)
        else:
            os.environ["ELSA_TEST_INVALID_INT"] = old_int
        if old_float is None:
            os.environ.pop("ELSA_TEST_INVALID_FLOAT", None)
        else:
            os.environ["ELSA_TEST_INVALID_FLOAT"] = old_float


def test_force_rebuild_keeps_previous_index_on_embedding_failure():
    async def scenario():
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = (base / "root").resolve()
            root.mkdir()
            first = root / "first.txt"
            second = root / "second.txt"
            first.write_text("new first", encoding="utf-8")
            second.write_text("new second", encoding="utf-8")
            db_path = base / "search_index.db"

            old_db = semantic.DB_PATH
            old_scan = semantic._scan_searchable_files
            old_extract = semantic.extract_text
            old_embedder = semantic.OllamaEmbedder
            try:
                semantic.DB_PATH = db_path
                conn = semantic._connect()
                old_path = str(root / "old.txt")
                conn.execute(
                    "INSERT INTO semantic_files(path, root, mtime_ns, size, indexed_at) VALUES(?,?,?,?,?)",
                    (old_path, str(root), 1, 10, time.time()),
                )
                conn.execute(
                    "INSERT INTO semantic_chunks(path, chunk_index, text, embedding, dim) VALUES(?,?,?,?,?)",
                    (old_path, 0, "last known good", np.asarray([1.0], dtype=np.float32).tobytes(), 1),
                )
                conn.commit()
                conn.close()

                semantic._scan_searchable_files = lambda root, max_files: ([first, second], {"complete": True, "truncated": False, "denied_directories": [], "scan_errors": []})
                semantic.extract_text = lambda path, **kwargs: Path(path).read_text(encoding="utf-8")

                class FailingEmbedder:
                    def __init__(self, model):
                        self.calls = 0
                    async def embed(self, texts):
                        self.calls += 1
                        if self.calls == 1:
                            return [np.asarray([1.0], dtype=np.float32) for _ in texts]
                        raise RuntimeError("simulated Ollama outage")
                    async def close(self):
                        pass

                semantic.OllamaEmbedder = FailingEmbedder
                result = await semantic.build_index(root=str(root), model="fake", force=True, max_files=10)
                assert result["scan_complete"] is False
                assert result["rebuild_committed"] is False
                assert result["errors"]

                conn = sqlite3.connect(db_path)
                live_files = [row[0] for row in conn.execute("SELECT path FROM semantic_files")]
                staged_files = conn.execute("SELECT COUNT(*) FROM semantic_files_stage").fetchone()[0]
                conn.close()
                assert live_files == [old_path]
                assert staged_files == 0
            finally:
                semantic.DB_PATH = old_db
                semantic._scan_searchable_files = old_scan
                semantic.extract_text = old_extract
                semantic.OllamaEmbedder = old_embedder

    asyncio.run(scenario())


def test_force_rebuild_commits_only_after_success():
    async def scenario():
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            actual_root = base / "actual_root"
            actual_root.mkdir()
            root_alias = base / "root_alias"
            root_alias.symlink_to(actual_root, target_is_directory=True)
            root = root_alias
            new_file = actual_root / "new.txt"
            new_file.write_text("new searchable content", encoding="utf-8")
            db_path = base / "search_index.db"

            old_db = semantic.DB_PATH
            old_scan = semantic._scan_searchable_files
            old_extract = semantic.extract_text
            old_embedder = semantic.OllamaEmbedder
            try:
                semantic.DB_PATH = db_path
                conn = semantic._connect()
                old_path = str(root / "old.txt")
                conn.execute(
                    "INSERT INTO semantic_files(path, root, mtime_ns, size, indexed_at) VALUES(?,?,?,?,?)",
                    (old_path, str(root), 1, 10, time.time()),
                )
                conn.execute(
                    "INSERT INTO semantic_chunks(path, chunk_index, text, embedding, dim) VALUES(?,?,?,?,?)",
                    (old_path, 0, "old content", np.asarray([1.0], dtype=np.float32).tobytes(), 1),
                )
                conn.commit()
                conn.close()

                semantic._scan_searchable_files = lambda root, max_files: ([new_file], {"complete": True, "truncated": False, "denied_directories": [], "scan_errors": []})
                semantic.extract_text = lambda path, **kwargs: "new searchable content"

                class GoodEmbedder:
                    def __init__(self, model): pass
                    async def embed(self, texts):
                        return [np.asarray([1.0], dtype=np.float32) for _ in texts]
                    async def close(self): pass

                semantic.OllamaEmbedder = GoodEmbedder
                result = await semantic.build_index(root=str(root_alias), model="fake", force=True, max_files=10)
                conn = sqlite3.connect(db_path)
                live_files = [row[0] for row in conn.execute("SELECT path FROM semantic_files")]
                conn.close()
                assert result["rebuild_committed"] is True
                assert len(live_files) == 1
                assert Path(live_files[0]).resolve() == new_file.resolve()
            finally:
                semantic.DB_PATH = old_db
                semantic._scan_searchable_files = old_scan
                semantic.extract_text = old_extract
                semantic.OllamaEmbedder = old_embedder

    asyncio.run(scenario())



def test_empty_changed_file_drops_stale_semantic_content():
    async def scenario():
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = (base / "root").resolve()
            root.mkdir()
            empty_file = root / "notes.txt"
            empty_file.write_text("", encoding="utf-8")
            db_path = base / "search_index.db"
            old_db = semantic.DB_PATH
            old_scan = semantic._scan_searchable_files
            old_extract = semantic.extract_text
            old_embedder = semantic.OllamaEmbedder
            try:
                semantic.DB_PATH = db_path
                conn = semantic._connect()
                conn.execute(
                    "INSERT INTO semantic_files(path, root, mtime_ns, size, indexed_at) VALUES(?,?,?,?,?)",
                    (str(empty_file), str(root), 1, 100, time.time()),
                )
                conn.execute(
                    "INSERT INTO semantic_chunks(path, chunk_index, text, embedding, dim) VALUES(?,?,?,?,?)",
                    (str(empty_file), 0, "old non-empty content", np.asarray([1.0], dtype=np.float32).tobytes(), 1),
                )
                conn.commit()
                conn.close()

                semantic._scan_searchable_files = lambda root, max_files: ([empty_file], {"complete": True, "truncated": False, "denied_directories": [], "scan_errors": []})
                semantic.extract_text = lambda *args, **kwargs: ""
                class NoopEmbedder:
                    def __init__(self, model): pass
                    async def embed(self, texts):
                        raise AssertionError("empty files must not be embedded")
                    async def close(self): pass
                semantic.OllamaEmbedder = NoopEmbedder

                result = await semantic.build_index(root=str(root), model="fake", force=False)
                conn = sqlite3.connect(db_path)
                file_count = conn.execute("SELECT COUNT(*) FROM semantic_files").fetchone()[0]
                chunk_count = conn.execute("SELECT COUNT(*) FROM semantic_chunks").fetchone()[0]
                conn.close()
                assert result["indexed_files"] == 0
                assert file_count == 0 and chunk_count == 0
            finally:
                semantic.DB_PATH = old_db
                semantic._scan_searchable_files = old_scan
                semantic.extract_text = old_extract
                semantic.OllamaEmbedder = old_embedder

    asyncio.run(scenario())

def test_index_age_uses_last_completed_scan():
    with tempfile.TemporaryDirectory() as temp:
        root = (Path(temp) / "root").resolve()
        root.mkdir()
        db_path = Path(temp) / "search_index.db"
        old_db = semantic.DB_PATH
        try:
            semantic.DB_PATH = db_path
            conn = semantic._connect()
            conn.execute(
                "INSERT INTO semantic_files(path, root, mtime_ns, size, indexed_at) VALUES(?,?,?,?,?)",
                (str(root / "new.txt"), str(root), 1, 1, time.time()),
            )
            conn.execute(
                "INSERT INTO semantic_roots(root, last_scanned_at) VALUES(?,?)",
                (str(root), time.time() - 20 * 3600),
            )
            conn.commit()
            conn.close()
            age = semantic.index_age_hours(str(root))
            assert age is not None and 19.9 <= age <= 20.1
        finally:
            semantic.DB_PATH = old_db


def test_tool_errors_are_reported_as_errors():
    events = []
    original = registry.TOOLS.get("stage2_failing_tool")
    async def failing_tool(language="en"):
        raise RuntimeError("simulated failure")

    registry.TOOLS["stage2_failing_tool"] = failing_tool
    engine = object.__new__(conversation_engine.ConversationEngine)
    engine.last_language = "en"
    engine.listeners = [events.append]
    engine.recent_tool_activity = []
    try:
        result = asyncio.run(engine._run_tool({"tool": "stage2_failing_tool", "arguments": {}}))
        assert result == "The tool failed: simulated failure"
        assert [event["status"] for event in events] == ["running", "error"]
        assert engine.recent_tool_activity[-1]["status"] == "failed"
        assert "query" not in engine.recent_tool_activity[-1]["arguments"]
    finally:
        if original is None:
            registry.TOOLS.pop("stage2_failing_tool", None)
        else:
            registry.TOOLS["stage2_failing_tool"] = original



def test_failed_turn_deletes_its_persisted_user_message():
    engine = object.__new__(conversation_engine.ConversationEngine)
    engine._turn_active = False
    engine.messages = [{"role": "user", "content": "please do this", "db_id": 42}]
    engine._schedule_summary = lambda: None
    deleted = []
    original_delete = conversation_engine.delete_message

    async def failing_process(text, on_chunk=None):
        raise RuntimeError("simulated provider failure")

    async def fake_delete(message_id):
        deleted.append(message_id)

    engine._process = failing_process
    conversation_engine.delete_message = fake_delete
    try:
        try:
            asyncio.run(engine.process("please do this"))
            raise AssertionError("the failed turn should propagate its error")
        except RuntimeError as error:
            assert "simulated provider failure" in str(error)
        assert deleted == [42]
        assert engine.messages == []
    finally:
        conversation_engine.delete_message = original_delete

def test_engine_close_cancels_background_summaries():
    class FakeLLM:
        def __init__(self):
            self.closed = False
        async def close(self):
            self.closed = True
        async def unload(self, model):
            pass

    async def scenario():
        engine = object.__new__(conversation_engine.ConversationEngine)
        engine._background = set()
        engine.llm = FakeLLM()
        task = asyncio.create_task(asyncio.sleep(60))
        engine._background.add(task)
        await engine.close(unload_models=False)
        assert task.cancelled()
        assert engine.llm.closed
        assert not engine._background

    asyncio.run(scenario())


if __name__ == "__main__":
    for test in (
        test_iter_files_skips_symlink_cycles,
        test_zip_extract_rejects_existing_symlink_escape,
        test_invalid_numeric_config_falls_back,
        test_force_rebuild_keeps_previous_index_on_embedding_failure,
        test_force_rebuild_commits_only_after_success,
        test_empty_changed_file_drops_stale_semantic_content,
        test_index_age_uses_last_completed_scan,
        test_tool_errors_are_reported_as_errors,
        test_failed_turn_deletes_its_persisted_user_message,
        test_engine_close_cancels_background_summaries,
    ):
        test()
    print("Stage 2 stability regression tests passed ✅")
