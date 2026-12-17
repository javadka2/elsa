"""When the chat model PRINTS a tool call, a read-only lookup is run (not reported as a
routing error); anything that changes or opens something never is. Also: the router's
tool list must be separate lines, not one line with literal "\\n" text."""
from __future__ import annotations

import asyncio
import json
import sys
import types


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


def make_engine(confirm=False):
    engine = ConversationEngine.__new__(ConversationEngine)
    engine.ran = []

    async def run_tool(action):
        engine.ran.append(action)
        return "RESULT:" + action["tool"]
    engine._run_tool = run_tool
    engine._requires_confirmation = lambda action: confirm
    return engine


def recover(engine, payload):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return asyncio.run(engine._recover_printed_tool_call(text))


def test_read_only_lookup_printed_by_the_chat_model_is_run():
    engine = make_engine()
    out = recover(engine, {"tool": "deep_search", "arguments": {"query": "deployment guide"}})
    assert out == "RESULT:deep_search"
    assert engine.ran == [{"type": "tool", "tool": "deep_search", "arguments": {"query": "deployment guide"}}]
    assert recover(make_engine(), {"tool": "search_files", "input": {"query": "report"}}) == "RESULT:search_files"
    fenced = "```json\n" + json.dumps({"tool": "deep_search", "arguments": {"query": "x"}}) + "\n```"
    assert recover(make_engine(), fenced) == "RESULT:deep_search"


def test_anything_that_changes_or_opens_things_is_never_recovered():
    for tool in ("file_action", "organize_folder", "app_action", "create_folder", "write_file",
                 "pick_random", "ask_computer", "query_files", "set_volume", "unknown_tool"):
        engine = make_engine()
        assert recover(engine, {"tool": tool, "arguments": {"path": "~/x", "action": "trash"}}) is None, tool
        assert engine.ran == [], tool


def test_malformed_or_confirmation_requiring_calls_are_not_run():
    assert recover(make_engine(), "just a normal sentence") is None
    assert recover(make_engine(), {"tool": "deep_search"}) is None                      # no arguments
    assert recover(make_engine(), {"tool": "deep_search", "arguments": "query"}) is None
    needs = make_engine(confirm=True)
    assert recover(needs, {"tool": "deep_search", "arguments": {"query": "x"}}) is None and needs.ran == []

    failing = make_engine()

    async def boom(action):
        raise RuntimeError("tool failed")
    failing._run_tool = boom
    assert recover(failing, {"tool": "deep_search", "arguments": {"query": "x"}}) is None


def test_router_tool_list_uses_real_newlines():
    prompt = build_router_prompt("Where is the deployment guide for my project?")
    tail = prompt[prompt.index("Registered tool argument schemas:"):]
    assert "\\n" not in tail                                        # no literal backslash-n text
    lines = tail.split("\n")
    assert any(l.startswith("deep_search ->") for l in lines) and any(l.startswith("ask_computer ->") for l in lines)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"Printed-tool recovery tests passed ({len(tests)}/{len(tests)})")
