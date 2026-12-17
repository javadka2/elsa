"""'show it' / 'open it' must open the folder or file, not just step into it.

The decision "navigate vs open vs list" belongs to the router model (see the prompt);
these tests pin down the deterministic parts around it: relative paths are resolved
against the verified active folder, and opening a folder makes it the active one."""
from __future__ import annotations

import shutil
import sys
import tempfile
import types
import uuid
from pathlib import Path


async def _empty(*a, **k):
    return []


async def _noop(*a, **k):
    return None


mem = types.ModuleType("memory.service")
for name in ("get_memory_records", "get_memory_embeddings", "get_recent_messages",
             "get_recent_messages_timed", "get_memories", "search_messages"):
    setattr(mem, name, _empty)
for name in ("save_memory_embeddings", "save_message", "save_memory", "delete_message"):
    setattr(mem, name, _noop)
sys.modules["memory.service"] = mem
rem = types.ModuleType("reminders.service")
for name in ("create_recurring", "delete_recurring", "list_recurring", "upcoming_today",
             "get_due_recurring", "get_due_reminders", "mark_recurring_fired",
             "mark_reminder_done", "create_reminder"):
    setattr(rem, name, _empty)
sys.modules["reminders.service"] = rem

from conversation.engine import ConversationEngine
from conversation.prompts import build_router_prompt


def test_relative_open_is_anchored_to_the_active_folder():
    anchor = ConversationEngine._anchor_file_action_path
    with tempfile.TemporaryDirectory() as temp:
        desktop = Path(temp).resolve() / "Desktop"
        (desktop / "python").mkdir(parents=True)
        got = anchor("file_action", {"action": "open", "path": "python"}, str(desktop))
        assert got["path"] == str(desktop / "python") and got["action"] == "open"
        assert anchor("file_action", {"action": "reveal", "path": "python"}, str(desktop))["path"] == str(desktop / "python")
        # untouched cases
        absolute = {"action": "open", "path": str(desktop)}
        assert anchor("file_action", absolute, str(desktop)) == absolute
        home_rel = {"action": "open", "path": "~/Desktop/python"}
        assert anchor("file_action", home_rel, str(desktop)) == home_rel
        missing = {"action": "open", "path": "nope"}
        assert anchor("file_action", missing, str(desktop)) == missing           # never guessed
        mutating = {"action": "trash", "path": "python"}
        assert anchor("file_action", mutating, str(desktop)) == mutating         # destructive actions never anchored
        other_tool = {"action": "open", "path": "python"}
        assert anchor("list_directory", other_tool, str(desktop)) == other_tool
        assert anchor("file_action", {"action": "open", "path": "python"}, None)["path"] == "python"


def test_opening_a_folder_makes_it_the_active_folder():
    engine = ConversationEngine.__new__(ConversationEngine)
    engine.active_directory = None
    folder = Path.home() / f"elsa_test_{uuid.uuid4().hex[:8]}"
    (folder / "inner").mkdir(parents=True)
    (folder / "note.txt").write_text("x", encoding="utf-8")
    try:
        engine._update_active_directory_from_tool("file_action", {"action": "open", "path": str(folder)})
        assert engine.active_directory == str(folder.resolve())
        engine._update_active_directory_from_tool("file_action", {"action": "reveal", "path": str(folder / "inner")})
        assert engine.active_directory == str((folder / "inner").resolve())
        before = engine.active_directory
        engine._update_active_directory_from_tool("file_action", {"action": "open", "path": str(folder / "note.txt")})
        assert engine.active_directory == before                                   # a file does not change the folder
        engine._update_active_directory_from_tool("file_action", {"action": "trash", "path": str(folder)})
        assert engine.active_directory == before                                   # other actions never do
        with tempfile.TemporaryDirectory() as outside:
            engine._update_active_directory_from_tool("file_action", {"action": "open", "path": outside})
            assert engine.active_directory == before                               # outside Home: ignored
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_router_prompt_teaches_open_vs_navigate_vs_list():
    prompt = build_router_prompt("show it to me")
    # The compact router prompt states the rule as «Open/show … uses file_action open».
    assert "file_action open" in prompt and "Open/show" in prompt
    assert "reveal" in prompt                                           # reveal is distinct from open
    assert "list_directory" in prompt and "navigate" in prompt          # still distinguishes all three
    assert "active_directory_path" in prompt


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"Open/show behaviour tests passed ({len(tests)}/{len(tests)})")
