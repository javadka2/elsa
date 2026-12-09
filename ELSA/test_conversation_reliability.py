"""Semantic directory navigation regressions.

Offline and isolated: temporary filesystem only, no Groq/Ollama/VPN/keychain,
no user folders, and no writes outside TemporaryDirectory fixtures.
"""
from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

# Install the same lightweight memory/reminder stubs used by the offline suite.
from test_live_routing_regressions import FailLLM  # noqa: F401
from conversation.router import Router
from conversation.engine import ConversationEngine
from conversation.directory_context import (
    DirectoryResolutionError,
    resolve_directory_target,
)
from search.service import list_directory, count_directory_items


class JsonLLM:
    def __init__(self, *responses: dict):
        self.responses = list(responses)
        self.calls: list[dict] = []

    async def chat(self, **kwargs):
        self.calls.append(kwargs)
        if not self.responses:
            raise AssertionError("Unexpected semantic-router call")
        return json.dumps(self.responses.pop(0), ensure_ascii=False)


def make_tree(home: Path) -> tuple[Path, Path, Path, Path]:
    downloads = home / "Downloads"
    wallpaper = downloads / "Wallpaper"
    telegram = downloads / "Telegram"
    desktop = home / "Desktop"
    wallpaper.mkdir(parents=True)
    telegram.mkdir()
    desktop.mkdir()
    (downloads / "Music").mkdir()
    for index in range(4):
        (wallpaper / f"image_{index:03}.jpg").write_bytes(b"x")
    (wallpaper / "notes.pdf").write_text("notes", encoding="utf-8")
    (wallpaper / "script.py").write_text("print('hi')", encoding="utf-8")
    (telegram / "chat.txt").write_text("hi", encoding="utf-8")
    return downloads, wallpaper, telegram, desktop


def route_with_response(
    text: str,
    response: dict,
    *,
    home: Path,
    active_directory: Path | None = None,
    activity: list[dict] | None = None,
):
    llm = JsonLLM(response)
    messages = [{"role": "user", "content": text}]
    with patch.object(Path, "home", return_value=home):
        result = asyncio.run(Router(llm).route(
            text,
            messages,
            tool_activity=activity or [],
            active_directory=str(active_directory) if active_directory else None,
        ))
    return result, llm.calls


def test_navigation_is_not_listing_and_uses_real_directory_names():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        downloads, wallpaper, _, desktop = make_tree(home)

        result, calls = route_with_response(
            "برو Downloads",
            {"type": "navigate", "intent": "execute", "confidence": 0.97, "target": "Downloads"},
            home=home,
        )
        assert result == {"type": "navigate", "path": str(downloads.resolve())}, result
        assert len(calls) == 1
        assert "list_directory" not in str(result)

        result, calls = route_with_response(
            "برو wallpaper",
            {"type": "navigate", "intent": "execute", "confidence": 0.96,
             "target": "wallpaper", "reply": "باشه، رفتم توی Wallpaper."},
            home=home,
            active_directory=downloads,
        )
        assert result == {
            "type": "navigate", "path": str(wallpaper.resolve()),
            "reply": "باشه، رفتم توی Wallpaper.",
        }, result
        assert len(calls) == 1
        sent = calls[0]["messages"]
        assert any("active_directory_matching_child=Wallpaper" in m["content"] for m in sent)

        result, _ = route_with_response(
            "حالا برو دسکتاپ",
            {"type": "navigate", "intent": "execute", "confidence": 0.96, "target": "~/Desktop"},
            home=home,
            active_directory=wallpaper,
        )
        assert result == {"type": "navigate", "path": str(desktop.resolve())}, result


def test_dynamic_names_work_without_a_hardcoded_folder_catalog():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        unusual_name = "project_archive_7f31"
        target = home / unusual_name
        target.mkdir()
        result, calls = route_with_response(
            unusual_name,
            {"type": "navigate", "intent": "execute", "confidence": 0.95, "target": unusual_name},
            home=home,
        )
        assert result == {"type": "navigate", "path": str(target.resolve())}, result
        assert len(calls) == 1


def test_listing_and_counting_are_separate_semantic_operations():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        downloads, wallpaper, _, _ = make_tree(home)

        listed, _ = route_with_response(
            "محتویات Wallpaper رو فهرست کن",
            {
                "type": "tool", "intent": "execute", "confidence": 0.98,
                "tool": "list_directory",
                "arguments": {"path": "Downloads/Wallpaper", "limit": 100},
            },
            home=home,
            active_directory=downloads,
        )
        assert listed["type"] == "tool" and listed["tool"] == "list_directory", listed
        assert listed["arguments"]["path"] == str(wallpaper.resolve()), listed

        counted, _ = route_with_response(
            "چند فایل داخل همین پوشه هست؟",
            {
                "type": "tool", "intent": "execute", "confidence": 0.97,
                "tool": "count_directory_items",
                "arguments": {"path": ".", "kind": "file"},
            },
            home=home,
            active_directory=wallpaper,
        )
        assert counted["type"] == "tool" and counted["tool"] == "count_directory_items", counted
        assert counted["arguments"]["path"] == str(wallpaper.resolve()), counted
        assert count_directory_items(**counted["arguments"]).startswith("6 فایل" )

        images, _ = route_with_response(
            "فقط عکس‌های همین‌جا رو نشون بده",
            {
                "type": "tool", "intent": "execute", "confidence": 0.97,
                "tool": "list_directory",
                "arguments": {"path": ".", "kind": "image", "limit": 100},
            },
            home=home,
            active_directory=wallpaper,
        )
        assert images["arguments"]["path"] == str(wallpaper.resolve()), images
        assert images["arguments"]["kind"] == "image", images
        output = list_directory(**images["arguments"])
        assert "image_000.jpg" in output and "notes.pdf" not in output


def test_relative_file_queries_never_expand_to_home_or_computer():
    from search.nlquery import parse_file_question, needs_file_scope

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        downloads, wallpaper, telegram, _ = make_tree(home)
        examples = (
            ("فقط عکس‌های همین‌جا رو نشون بده", wallpaper, "image"),
            ("فقط تصاویر داخل همین پوشه رو نشون بده", wallpaper, "image"),
            ("show me the photos in this folder", wallpaper, "image"),
            ("list the images here", wallpaper, "image"),
            ("show me the text files in the current folder", telegram, "file"),
        )
        for text, directory, kind in examples:
            assert needs_file_scope(text), text
            assert parse_file_question(text) is None, text
            result, calls = route_with_response(
                text, {"type":"tool","intent":"execute","confidence":0.98,
                       "tool":"list_directory","arguments":{"path":".","kind":kind,"limit":100}},
                home=home, active_directory=directory,
            )
            assert result["tool"] == "list_directory", result
            assert result["arguments"]["path"] == str(directory.resolve()), result
            assert len(calls) == 1, text
        for text in ("show me the photos in this folder", "فقط عکس‌های همین‌جا رو نشون بده"):
            result = asyncio.run(Router(FailLLM()).route(
                text, [{"role":"user","content":text}], tool_activity=[],
            ))
            assert result["type"] == "clarify", result
        with patch.object(Path, "home", return_value=home):
            for text in ("show me my photos on the desktop", "list all files in Downloads, including subfolders"):
                assert not needs_file_scope(text), text
                assert parse_file_question(text) is not None, text


def test_folder_mention_or_complaint_does_not_force_listing():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        downloads, _, _, _ = make_tree(home)
        result, calls = route_with_response(
            "Wallpaper",
            {"type": "message", "intent": "conversation", "confidence": 0.99},
            home=home,
            active_directory=downloads,
        )
        assert result == {"type": "message"}, result
        assert len(calls) == 1

        # This is a complaint about ELSA's behaviour, not a filesystem command.
        complaint = "چرا همه چی رو فهرست میکنی؟"
        assert not Router._directory_semantic_candidate(complaint, str(downloads))
        no_tool = asyncio.run(Router(FailLLM()).route(
            complaint, [{"role": "user", "content": complaint}],
            tool_activity=[], active_directory=str(downloads),
        ))
        assert no_tool == {"type": "message"}, no_tool
        assert Router._directory_semantic_candidate("برو Downloads", None)
        assert Router._directory_semantic_candidate("فقط تصاویر داخل همین پوشه", str(downloads))
        assert Router._directory_semantic_candidate("What is it?", str(downloads))


def test_ambiguous_and_unanchored_targets_fail_closed():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        (home / "Downloads" / "Telegram").mkdir(parents=True)
        with patch.object(Path, "home", return_value=home):
            try:
                resolve_directory_target("Telegram", None)
            except DirectoryResolutionError as error:
                assert error.code == "not_found"
            else:
                raise AssertionError("A recursive/global folder search must not be used")

            parent = home / "Collision"
            parent.mkdir()

            # macOS commonly uses a case-insensitive APFS volume, where real
            # directories named "Foo" and "foo" cannot coexist. Simulate the
            # directory entries at the Path.iterdir boundary so this safety
            # rule is tested consistently on macOS, Windows, and Linux. The
            # resolver must reject multiple case-fold matches even when the
            # underlying test filesystem cannot create such a pair.
            class _DirectoryEntry:
                def __init__(self, name: str):
                    self.name = name

                @staticmethod
                def is_dir() -> bool:
                    return True

            real_iterdir = Path.iterdir

            def iter_with_casefold_collision(path: Path):
                if path == parent:
                    return iter((_DirectoryEntry("Foo"), _DirectoryEntry("foo")))
                return real_iterdir(path)

            with patch.object(Path, "iterdir", new=iter_with_casefold_collision):
                try:
                    resolve_directory_target("FOO", parent)
                except DirectoryResolutionError as error:
                    assert error.code == "ambiguous"
                else:
                    raise AssertionError("Case-fold collisions must be ambiguous")


def test_case_insensitive_resolution_preserves_real_spelling_and_siblings():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        downloads, wallpaper, telegram, _ = make_tree(home)
        with patch.object(Path, "home", return_value=home):
            assert resolve_directory_target("wallpaper", downloads) == wallpaper.resolve()
            # Moving from Wallpaper to Telegram resolves a sibling, not a
            # recursive hit somewhere else on the computer.
            assert resolve_directory_target("telegram", wallpaper) == telegram.resolve()
            assert resolve_directory_target("Downloads", wallpaper) == downloads.resolve()


def test_navigation_only_engine_turn_never_executes_a_filesystem_listing_tool():
    async def scenario(home: Path, downloads: Path):
        engine = ConversationEngine()
        scripted = JsonLLM({
            "type": "navigate", "intent": "execute", "confidence": 0.98,
            "target": "Downloads", "reply": "باشه، رفتم توی Downloads.",
        })
        engine.router.llm = scripted
        engine.llm = scripted
        with patch("conversation.engine.execute_tool", side_effect=AssertionError("navigation must not list")):
            response = await engine.process("برو Downloads")
        assert response == "باشه، رفتم توی Downloads."
        assert "مسیر فعلی مکالمه شد" not in response
        assert "محتویات" not in response
        assert "فهرست" not in response
        assert engine.active_directory == str(downloads.resolve())
        assert engine.recent_tool_activity[-1]["tool"] == "navigate_directory"
        context = engine._append_active_directory_context([])
        assert "Downloads" in context[-1]["content"]
        assert "not a request to list" in context[-1]["content"]
        return engine

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        downloads, _, _, _ = make_tree(home)
        with patch.object(Path, "home", return_value=home):
            asyncio.run(scenario(home, downloads))


def test_multiturn_engine_navigation_listing_counting_and_context():
    async def scenario(home: Path, downloads: Path, wallpaper: Path, telegram: Path, desktop: Path):
        engine = ConversationEngine()
        scripted = JsonLLM(
            {"type": "tool", "intent": "execute", "confidence": 0.98,
             "tool": "list_directory", "arguments": {"path": "~/Downloads", "limit": 100}},
            {"type": "navigate", "intent": "execute", "confidence": 0.98,
             "target": "Wallpaper", "reply": "آره، وارد Wallpaper شدم."},
            {"type": "tool", "intent": "execute", "confidence": 0.98,
             "tool": "count_directory_items", "arguments": {"path": ".", "kind": "file"}},
            {"type": "tool", "intent": "execute", "confidence": 0.98,
             "tool": "list_directory", "arguments": {"path": ".", "kind": "image", "limit": 100}},
            {"type": "navigate", "intent": "execute", "confidence": 0.98,
             "target": "Telegram", "reply": "رفتم توی Telegram."},
            {"type": "tool", "intent": "execute", "confidence": 0.98,
             "tool": "count_directory_items", "arguments": {"path": ".", "kind": "file"}},
            {"type": "navigate", "intent": "execute", "confidence": 0.98,
             "target": "~/Desktop", "reply": "حالا داخل Desktop هستم."},
        )
        engine.router.llm = scripted
        engine.llm = scripted

        first = await engine.process("برو Downloads و محتویاتش رو فهرست کن")
        assert "Wallpaper" in first and "Telegram" in first, first
        assert engine.active_directory == str(downloads.resolve())

        second = await engine.process("حالا برو Wallpaper")
        assert "Wallpaper" in second and "image_000.jpg" not in second, second
        assert engine.active_directory == str(wallpaper.resolve())

        third = await engine.process("چند فایل داخل همین پوشه وجود دارد؟")
        assert third.startswith("6 فایل در پوشه «Wallpaper»"), third

        fourth = await engine.process("فقط تصاویر داخل همین پوشه رو نشون بده")
        assert "image_000.jpg" in fourth and "notes.pdf" not in fourth, fourth
        assert engine.active_directory == str(wallpaper.resolve())

        fifth = await engine.process("حالا برو Telegram")
        assert "Telegram" in fifth and "chat.txt" not in fifth, fifth
        assert engine.active_directory == str(telegram.resolve())

        sixth = await engine.process("چند فایل توش هست؟")
        assert sixth.startswith("1 فایل در پوشه «Telegram»"), sixth

        seventh = await engine.process("خب حالا در بیا و برو به دسکتاپ")
        assert seventh == "حالا داخل Desktop هستم."
        assert "projects" not in seventh
        assert "مسیر فعلی مکالمه شد" not in seventh
        assert engine.active_directory == str(desktop.resolve())
        assert len(scripted.calls) == 7

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        downloads, wallpaper, telegram, desktop = make_tree(home)
        with patch.object(Path, "home", return_value=home):
            asyncio.run(scenario(home, downloads, wallpaper, telegram, desktop))


def test_missing_context_prompts_instead_of_falling_back_to_home():
    result, _ = route_with_response(
        "چند فایل داخل همین پوشه هست؟",
        {"type": "clarify", "intent": "clarification", "confidence": 0.99,
         "response": "کدوم پوشه رو می‌گی؟"},
        home=Path(tempfile.gettempdir()),
    )
    assert result["type"] == "clarify", result


def test_existing_shared_listing_counting_contract_remains_consistent():
    with tempfile.TemporaryDirectory() as tmp:
        _, wallpaper, _, _ = make_tree(Path(tmp))
        images = list_directory(str(wallpaper), kind="image", limit=100)
        assert "4 مورد" in images and "image_003.jpg" in images
        assert "notes.pdf" not in images
        assert count_directory_items(str(wallpaper), kind="image").startswith("4 عکس")
        assert count_directory_items(str(wallpaper), kind="file").startswith("6 فایل")



def test_navigation_clarification_recovers_from_verified_active_child():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        downloads, wallpaper, _, _ = make_tree(home)
        result, calls = route_with_response(
            "برو Wallpaper",
            {
                "type": "clarify", "intent": "clarification", "confidence": 0.96,
                "requested_action": "navigate", "target": "Wallpaper",
                "response": "آیا Wallpaper داخل پوشه فعلی است؟",
                "reply": "باشه، رفتم توی Wallpaper.",
            },
            home=home,
            active_directory=downloads,
        )
        assert result == {
            "type": "navigate", "path": str(wallpaper.resolve()),
            "reply": "باشه، رفتم توی Wallpaper.",
        }, result
        assert len(calls) == 1


def test_navigation_reply_uses_model_generated_text_when_router_omits_reply():
    from config import CHAT_MODEL, ROUTER_MODEL

    async def scenario(home: Path, downloads: Path):
        engine = ConversationEngine()
        class RouteAndReplyLLM:
            def __init__(self):
                self.calls = []
            async def chat(self, **kwargs):
                self.calls.append(kwargs)
                if kwargs.get("model") == ROUTER_MODEL:
                    return json.dumps({
                        "type": "navigate", "intent": "execute", "confidence": 0.98,
                        "target": "Downloads",
                    }, ensure_ascii=False)
                if kwargs.get("model") == CHAT_MODEL:
                    return "باشه، رفتم توی Downloads."
                raise AssertionError(f"unexpected model: {kwargs.get('model')}")
        llm = RouteAndReplyLLM()
        engine.router.llm = llm
        engine.llm = llm
        response = await engine.process("برو Downloads")
        assert response == "باشه، رفتم توی Downloads."
        assert [call.get("model") for call in llm.calls] == [ROUTER_MODEL, CHAT_MODEL]
        assert "مسیر فعلی مکالمه شد" not in response

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        downloads, _, _, _ = make_tree(home)
        with patch.object(Path, "home", return_value=home):
            asyncio.run(scenario(home, downloads))


def test_groq_rate_limit_is_reported_naturally_without_losing_turn():
    from llm.groq_provider import GroqRateLimitError

    async def scenario():
        engine = ConversationEngine()
        class FailingRouter:
            async def chat(self, **kwargs):
                raise GroqRateLimitError(
                    "temporary throttle", retry_after_seconds=14, code="rate_limit_exceeded"
                )
        engine.router.llm = FailingRouter()
        engine.llm = FailingRouter()
        response = await engine.process("برو Downloads")
        assert "۱۴" in response or "14" in response, response
        assert "محدود" in response or "limit" in response.lower(), response
        assert engine.messages[-2]["role"] == "user"
        assert engine.messages[-1]["role"] == "assistant"
        assert engine.messages[-1]["source"] == "system"

    asyncio.run(scenario())


def main():
    tests = [
        test_navigation_is_not_listing_and_uses_real_directory_names,
        test_dynamic_names_work_without_a_hardcoded_folder_catalog,
        test_listing_and_counting_are_separate_semantic_operations,
        test_relative_file_queries_never_expand_to_home_or_computer,
        test_folder_mention_or_complaint_does_not_force_listing,
        test_ambiguous_and_unanchored_targets_fail_closed,
        test_case_insensitive_resolution_preserves_real_spelling_and_siblings,
        test_navigation_only_engine_turn_never_executes_a_filesystem_listing_tool,
        test_multiturn_engine_navigation_listing_counting_and_context,
        test_missing_context_prompts_instead_of_falling_back_to_home,
        test_existing_shared_listing_counting_contract_remains_consistent,
        test_navigation_clarification_recovers_from_verified_active_child,
        test_navigation_reply_uses_model_generated_text_when_router_omits_reply,
        test_groq_rate_limit_is_reported_naturally_without_losing_turn,
    ]
    for check in tests:
        check()
        print("ok", check.__name__)
    print(f"ELSA semantic directory routing tests passed ({len(tests)}/{len(tests)})")


if __name__ == "__main__":
    main()
