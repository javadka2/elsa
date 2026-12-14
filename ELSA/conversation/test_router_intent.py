"""Semantic router contract tests.

These tests validate the routing contract and information boundaries, not a
memorized list of user utterances. Actual language understanding is evaluated
with a configured Groq API key and internet access.
"""
import asyncio
import json
import sys
import types
import tempfile
from pathlib import Path
from unittest.mock import patch


# Keep this suite offline and independent from optional desktop integrations.
for name in ("httpx", "dotenv"):
    try:
        __import__(name)
    except ImportError:
        module = types.ModuleType(name)
        module.AsyncClient = object
        module.Timeout = lambda *a, **k: None
        module.load_dotenv = lambda *a, **k: None
        sys.modules[name] = module

from conversation.router import Router


class FakeLLM:
    def __init__(self, response):
        self.response = response
        self.calls = []

    async def chat(self, **kwargs):
        self.calls.append(kwargs)
        return json.dumps(self.response, ensure_ascii=False)


def run_route(response, text, messages, activity=None, active_directory=None):
    llm = FakeLLM(response)
    router = Router(llm)
    result = asyncio.run(router.route(
        text, messages, tool_activity=activity,
        active_directory=str(active_directory) if active_directory else None,
    ))
    return result, llm.calls




def test_explicit_hybrid_search_routes_before_local_and_web_parsers():
    samples = (
        "Search my files and the web for Docker migration",
        "فایل‌های من و اینترنت رو برای Docker migration جست‌وجو کن",
    )
    for text in samples:
        result, calls = run_route(
            {}, text, [{"role":"user","content":text}],
        )
        assert result["type"] == "tool"
        assert result["tool"] == "hybrid_search"
        assert result["arguments"]["query"] == text
        assert calls == []

def test_conceptual_search_question_is_not_an_operation():
    text = "تفاوت جست‌وجوی معمولی فایل‌ها با جست‌وجوی معنایی چیه؟"
    messages = [
        {"role": "user", "content": "می‌تونی توضیح بدی Deep Search چطور کار می‌کنه؟"},
        {"role": "assistant", "content": "SECRET_CSV_ROW: unrelated personal data"},
        {"role": "user", "content": text},
    ]
    response = {
        "type": "message",
        "intent": "explanation",
        "confidence": 0.99,
    }
    result, calls = run_route(response, text, messages)
    assert result == {"type": "message"}
    assert len(calls) == 1
    sent = calls[0]["messages"]
    assert any(m["role"] == "user" and m["content"] == text for m in sent)
    assert not any("SECRET_CSV_ROW" in m["content"] for m in sent)


def test_folder_enumeration_uses_directory_listing_tool():
    text = "فایل‌های داخل Telegram رو فهرست کن."
    messages = [
        {"role": "user", "content": "برو داخل Downloads و پوشه Telegram رو پیدا کن."},
        {"role": "assistant", "content": "Unrelated search snippets should not be routing evidence."},
        {"role": "user", "content": text},
    ]
    response = {
        "type": "tool",
        "intent": "execute",
        "confidence": 0.96,
        "tool": "list_directory",
        "arguments": {
            "path": "Downloads/Telegram",
            "root": "computer|home|desktop|documents|downloads",
            "limit": 100,
        },
    }
    registry = types.ModuleType("tools.registry")
    def list_directory(path="", root="home", limit=100, language="fa"):
        return ""
    registry.TOOLS = {"list_directory": list_directory}
    old = sys.modules.get("tools.registry")
    sys.modules["tools.registry"] = registry
    try:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            target = home / "Downloads" / "Telegram"
            target.mkdir(parents=True)
            with patch.object(Path, "home", return_value=home):
                result, calls = run_route(response, text, messages)
    finally:
        if old is None:
            sys.modules.pop("tools.registry", None)
        else:
            sys.modules["tools.registry"] = old

    assert result["type"] == "tool"
    assert result["tool"] == "list_directory"
    assert result["arguments"]["path"] == str(target.resolve())
    assert "root" not in result["arguments"]
    assert len(calls) == 1
    sent = calls[0]["messages"]
    assert not any("Unrelated search snippets" in m["content"] for m in sent)


def test_navigation_is_a_distinct_non_listing_action():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        downloads = home / "Downloads"
        downloads.mkdir()
        text = "برو Downloads"
        messages = [{"role": "user", "content": text}]
        response = {
            "type": "navigate", "intent": "execute", "confidence": 0.98,
            "target": "Downloads",
        }
        with patch.object(Path, "home", return_value=home):
            result, calls = run_route(response, text, messages)
        assert result == {"type": "navigate", "path": str(downloads.resolve())}
        assert len(calls) == 1


def test_ambiguous_navigation_target_asks_for_context():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        text = "برو یه پوشه به اسم Archive"
        messages = [{"role": "user", "content": text}]
        response = {
            "type": "navigate", "intent": "execute", "confidence": 0.97,
            "target": "Archive",
        }
        with patch.object(Path, "home", return_value=home):
            result, _ = run_route(response, text, messages)
        assert result["type"] == "clarify", result


def test_low_confidence_or_missing_intent_fails_closed():
    base = {
        "type": "tool",
        "intent": "execute",
        "tool": "list_directory",
        "arguments": {"root": "downloads"},
    }
    registry = types.ModuleType("tools.registry")
    def list_directory(path="", root="home", limit=100, language="fa"):
        return ""
    registry.TOOLS = {"list_directory": list_directory}
    old = sys.modules.get("tools.registry")
    sys.modules["tools.registry"] = registry
    try:
        low = dict(base, confidence=0.79)
        result, _ = run_route(low, "show my Downloads", [{"role": "user", "content": "show my Downloads"}])
        assert result == {"type": "message"}

        missing = dict(base)
        result, _ = run_route(missing, "show my Downloads", [{"role": "user", "content": "show my Downloads"}])
        assert result == {"type": "message"}

        wrong_intent = dict(base, confidence=0.99, intent="capability")
        result, _ = run_route(wrong_intent, "can you list folders?", [{"role": "user", "content": "can you list folders?"}])
        assert result == {"type": "message"}
    finally:
        if old is None:
            sys.modules.pop("tools.registry", None)
        else:
            sys.modules["tools.registry"] = old


def test_unregistered_tool_fails_closed():
    response = {
        "type": "tool",
        "intent": "execute",
        "confidence": 0.99,
        "tool": "run_arbitrary_shell",
        "arguments": {"command": "echo unsafe"},
    }
    registry = types.ModuleType("tools.registry")
    def list_directory(path="", root="home", limit=100, language="fa"):
        return ""
    registry.TOOLS = {"list_directory": list_directory}
    old = sys.modules.get("tools.registry")
    sys.modules["tools.registry"] = registry
    try:
        result, _ = run_route(
            response,
            "run a command",
            [{"role": "user", "content": "run a command"}],
        )
        assert result == {"type": "message"}
    finally:
        if old is None:
            sys.modules.pop("tools.registry", None)
        else:
            sys.modules["tools.registry"] = old


def test_verified_tool_history_is_supplied_without_tool_result_content():
    text = "الان واقعاً فایل‌های Downloads رو جست‌وجو کردی؟"
    activity = [{
        "tool": "semantic_search",
        "status": "completed",
        "arguments": {"root": "computer"},
    }]
    response = {"type": "message", "intent": "status", "confidence": 0.98}
    assert Router._matches_any(text.casefold(), Router.TOOL_PATTERNS)
    result, calls = run_route(
        response,
        text,
        [
            {"role": "user", "content": "یک عبارت را در فایل‌ها پیدا کن"},
            {"role": "assistant", "content": "PRIVATE_DOCUMENT_CONTENT"},
            {"role": "user", "content": text},
        ],
        activity,
    )
    assert result == {"type": "message"}
    sent = calls[0]["messages"]
    assert any("tool=semantic_search" in m["content"] for m in sent)
    assert not any("PRIVATE_DOCUMENT_CONTENT" in m["content"] for m in sent)


def test_invalid_tool_arguments_fail_closed():
    registry = types.ModuleType("tools.registry")
    def search_contents(query, root="computer", limit=20, case_sensitive=False, language="fa"):
        return ""
    registry.TOOLS = {"search_contents": search_contents}
    old = sys.modules.get("tools.registry")
    sys.modules["tools.registry"] = registry
    try:
        missing = {
            "type": "tool",
            "intent": "execute",
            "confidence": 0.99,
            "tool": "search_contents",
            "arguments": {"root": "downloads"},
        }
        result, _ = run_route(
            missing,
            "find this exact phrase in my files",
            [{"role": "user", "content": "find this exact phrase in my files"}],
        )
        assert result == {"type": "message"}

        invented = {
            "type": "tool",
            "intent": "execute",
            "confidence": 0.99,
            "tool": "search_contents",
            "arguments": {"query": "phrase", "unexpected": True},
        }
        result, _ = run_route(
            invented,
            "find this exact phrase in my files",
            [{"role": "user", "content": "find this exact phrase in my files"}],
        )
        assert result == {"type": "message"}
    finally:
        if old is None:
            sys.modules.pop("tools.registry", None)
        else:
            sys.modules["tools.registry"] = old




def test_hybrid_search_count_followup_uses_local_result_count():
    text = "How many of them?"
    result, calls = run_route(
        {"type":"message","intent":"status","confidence":0.99},
        text,
        [{"role":"user","content":text}],
        activity=[{"tool":"hybrid_search","status":"completed","result_count":3}],
    )
    assert result["type"] == "answer"
    assert result["response"] == "3 مورد."
    assert calls == []

def test_status_question_with_no_verified_history_is_routed_as_status():
    text = "الان واقعا فایل های درون downloads رو جستجو کردی؟"
    assert Router._matches_any(text.casefold(), Router.TOOL_PATTERNS)
    response = {"type": "message", "intent": "status", "confidence": 0.99}
    result, calls = run_route(
        response,
        text,
        [{"role": "user", "content": text}],
        activity=[],
    )
    assert result == {"type": "message"}
    assert len(calls) == 1
    sent = calls[0]["messages"]
    assert any(
        "No verified tool operation is recorded in this session" in m["content"]
        for m in sent
    )


def test_pipe_joined_root_without_path_fails_closed():
    registry = types.ModuleType("tools.registry")
    def list_directory(path="", root="home", limit=100, language="fa"):
        return ""
    registry.TOOLS = {"list_directory": list_directory}
    old = sys.modules.get("tools.registry")
    sys.modules["tools.registry"] = registry
    try:
        response = {
            "type": "tool",
            "intent": "execute",
            "confidence": 0.99,
            "tool": "list_directory",
            "arguments": {
                "root": "computer|home|desktop|documents|downloads",
                "limit": 100,
            },
        }
        result, _ = run_route(
            response,
            "list the files in a folder",
            [{"role": "user", "content": "list the files in a folder"}],
        )
        assert result == {"type": "message"}, f"unexpected route result: {result!r}"
    finally:
        if old is None:
            sys.modules.pop("tools.registry", None)
        else:
            sys.modules["tools.registry"] = old


def test_present_progressive_status_question_routes_without_execution():
    samples = [
        "الان واقعا فایل های درون downloads رو داری جستجو میکنی؟",
        "الان داری فایل‌های Downloads رو جست‌وجو می‌کنی؟",
        "الان داری فایل‌های Downloads رو جستجو می‌کنی؟",
        "Are you searching Downloads right now?",
    ]
    for text in samples:
        assert Router._matches_any(text.casefold(), Router.TOOL_PATTERNS), text
        response = {"type": "message", "intent": "status", "confidence": 0.99}
        result, calls = run_route(
            response,
            text,
            [{"role": "user", "content": text}],
            activity=[],
        )
        assert result == {"type": "message"}
        assert len(calls) == 1
        assert any(
            "No verified tool operation is recorded in this session" in m["content"]
            for m in calls[0]["messages"]
        )


if __name__ == "__main__":
    tests = [
        test_explicit_hybrid_search_routes_before_local_and_web_parsers,
        test_conceptual_search_question_is_not_an_operation,
        test_folder_enumeration_uses_directory_listing_tool,
        test_low_confidence_or_missing_intent_fails_closed,
        test_unregistered_tool_fails_closed,
        test_verified_tool_history_is_supplied_without_tool_result_content,
        test_invalid_tool_arguments_fail_closed,
        test_hybrid_search_count_followup_uses_local_result_count,
        test_status_question_with_no_verified_history_is_routed_as_status,
        test_pipe_joined_root_without_path_fails_closed,
        test_present_progressive_status_question_routes_without_execution,
    ]
    for test in tests:
        test()
    print(f"Semantic router contract tests passed ({len(tests)}/{len(tests)}) ✅")
