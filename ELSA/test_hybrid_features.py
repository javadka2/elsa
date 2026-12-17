"""Hybrid ELSA regression tests: EDITH intelligence + ELSA stability.

Offline by design: no Ollama, network, real Mac permissions or user files.
"""
import asyncio
import json
import os
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest.mock import patch


def stub(name, **attrs):
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module
    return module


class _Client:
    def __init__(self, *a, **k):
        pass


for missing in ("httpx", "dotenv"):
    try:
        __import__(missing)
    except ImportError:
        stub(
            missing,
            AsyncClient=_Client,
            Timeout=lambda *a, **k: None,
            ConnectError=Exception,
            load_dotenv=lambda *a, **k: None,
        )


async def _noop(*a, **k):
    return []


stub(
    "memory.service",
    get_memory_records=_noop,
    get_memory_embeddings=_noop,
    save_memory_embeddings=_noop,
    search_messages=_noop,
    get_memories=_noop,
    get_recent_messages=_noop,
    save_message=_noop,
    delete_message=_noop,
    get_recent_messages_timed=_noop,
    save_memory=_noop,
)
stub(
    "reminders.service",
    create_recurring=_noop,
    delete_recurring=_noop,
    list_recurring=_noop,
    upcoming_today=_noop,
    create_reminder=_noop,
    is_recurring_due=None,
)

from conversation.normalize import normalize_text, routing_text
from conversation.tone import TEMPERATURE, detect_mode, detect_tone, style_hint
from conversation.working_memory import WorkingMemory, working_memory
from conversation.router import Router
from conversation.prompts import build_router_prompt
from search import taxonomy
from search.fileindex import FileQuery, run_query
from search.nlquery import parse_file_question
from tools import registry
from tools.capabilities import list_capabilities
from tools.permissions import check_permissions
from tools.specs import SPECS, SPEC_BY_NAME
from tools.result import ToolResult


def _build_home(home: Path):
    now = time.time()
    layout = {
        "Desktop/a.jpg": (100, 0),
        "Desktop/b.png": (200, 3600),
        "Desktop/c.heic": (300, 86400 * 3),
        "Downloads/report.pdf": (4000, 86400 * 2),
        "Downloads/clip.mp4": (9000, 86400),
        "Downloads/notes.txt": (50, 5),
        "Projects/demo/package.json": (200, 10),
        "Projects/demo/main.py": (100, 10),
    }
    for relative, (size, age) in layout.items():
        path = home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        os.utime(path, (now - age, now - age))
    (home / "Projects/demo/package.json").write_text(
        json.dumps({
            "name": "demo",
            "scripts": {"dev": "vite", "test": "pytest"},
            "dependencies": {"react": "18", "vite": "5"},
        }),
        encoding="utf-8",
    )


def test_tool_catalog_and_normalization():
    assert set(registry.TOOLS) == set(SPEC_BY_NAME)
    assert len(SPECS) == len(SPEC_BY_NAME) >= 55  # no duplicate names; new tools may be added
    assert normalize_text("ميخوام ۱۰ تا عکسا رو ببينم") == "می خوام 10 تا عکس ها رو ببینم"
    assert routing_text("چندتا فابل روی دسکتاب دارم") == "چند تا فایل روی دسکتاپ دارم"
    assert "project_final.py" in routing_text("project_final.py")
    assert detect_mode("یه شعر درباره بهار بگو") == "creative"
    assert detect_mode("دقیق حساب کن 12*7") == "precise"
    assert TEMPERATURE["creative"] > TEMPERATURE["normal"] > TEMPERATURE["precise"]
    assert detect_tone("من خیلی خسته ام")["emotion"] == "tired"
    assert "همدردی" in style_hint("من خیلی خسته ام", "fa")


def test_file_query_count_sort_and_random_are_bounded():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "small.jpg").write_bytes(b"a" * 10)
        (root / "medium.png").write_bytes(b"b" * 100)
        (root / "large.webp").write_bytes(b"c" * 1000)
        (root / "notes.pdf").write_bytes(b"d" * 50)
        (root / "folder").mkdir()

        images = taxonomy.resolve("image")
        counted = run_query(FileQuery(roots=[root], types=images, count_only=True))
        assert counted.total == 3 and counted.items == []

        largest = run_query(FileQuery(roots=[root], types=images, sort="size", descending=True, limit=2))
        assert [item.name for item in largest.items] == ["large.webp", "medium.png"]

        smallest = run_query(FileQuery(roots=[root], types=images, sort="size", descending=False, limit=2))
        assert [item.name for item in smallest.items] == ["small.jpg", "medium.png"]

        random_items = run_query(FileQuery(roots=[root], types=images, sort="random", random_count=2))
        assert len(random_items.items) == 2
        assert len({item.path for item in random_items.items}) == 2


def test_natural_language_file_queries_and_project_intelligence():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        _build_home(home)
        with patch.object(Path, "home", return_value=home):
            parsed = parse_file_question("روی دسکتاپم چندتا عکس دارم؟")
            assert parsed is not None and parsed.intent == "count"
            assert str(parsed.query.roots[0]) == str(home / "Desktop")

            result = asyncio.run(registry.execute_tool(
                "query_files",
                {"types": "عکس", "location": "desktop", "sort": "size", "limit": 5},
                "fa",
                structured=True,
            ))
            assert isinstance(result, ToolResult) and result.ok
            assert result.data["count"] == 3
            assert len(result.items) == 3
            assert working_memory.fresh

            random_result = asyncio.run(registry.execute_tool(
                "pick_random", {"count": 1, "open": False}, "fa", structured=True
            ))
            assert random_result.ok and len(random_result.items) == 1

            folder = asyncio.run(registry.execute_tool(
                "describe_folder", {"path": str(home / "Downloads")}, "fa", structured=True
            ))
            assert folder.ok and folder.data["folder"]["files"] == 3

            project = asyncio.run(registry.execute_tool(
                "analyze_project", {"path": str(home / "Projects/demo")}, "en", structured=True
            ))
            assert project.ok
            assert "React" in project.text and "npm run dev" in project.text
            assert "main.py" in project.text


def test_working_memory_prompt_block_handles_items_without_a_name():
    memory = WorkingMemory()
    memory.remember_items([{"path": "/tmp/report.pdf"}, {"name": "photo.jpg", "path": "/tmp/photo.jpg"}], source="test")
    block = memory.prompt_block("en")
    assert "1) report.pdf" in block and "2) photo.jpg" in block, block


def test_working_memory_resolves_only_real_recent_paths():
    with tempfile.TemporaryDirectory() as tmp:
        first = Path(tmp) / "first.jpg"
        second = Path(tmp) / "second.pdf"
        first.write_bytes(b"image")
        second.write_text("document", encoding="utf-8")

        memory = WorkingMemory()
        memory.remember_items([
            {"path": str(first), "name": first.name, "kind": "image"},
            {"path": str(second), "name": second.name, "kind": "pdf"},
        ], source="test")

        action = memory.resolve("دومی رو باز کن").action
        assert action == {"type": "tool", "tool": "file_action", "arguments": {"action": "open", "path": str(second)}}
        assert memory.resolve("اولی رو توی فایندر نشون بده").action["arguments"]["action"] == "reveal"
        assert memory.resolve("آخرین عکس هام رو باز کن").item is None

        memory.updated -= 3600
        assert memory.resolve("اولی رو باز کن").action is None


def test_router_uses_fast_file_parser_and_capability_tools():
    class NoLLM:
        async def chat(self, **kwargs):
            raise AssertionError("This request should be handled without a router-model call")

    router = Router(NoLLM())
    async def route(text):
        return await router.route(text, [{"role": "user", "content": text}])

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        _build_home(home)
        with patch.object(Path, "home", return_value=home):
            count = asyncio.run(route("توی کل لپتاپم چندتا عکس دارم؟"))
            assert count["tool"] == "ask_computer"
            assert count["arguments"]["question"].startswith("توی کل لپتاپم")

    assert asyncio.run(route("چه کارهایی می‌تونی بکنی؟"))["tool"] == "list_capabilities"
    assert asyncio.run(route("اجازه‌های مک رو چک کن"))["tool"] == "check_permissions"
    assert asyncio.run(route("سلام حالت چطوره؟")) == {"type": "message"}

    file_prompt = build_router_prompt("چندتا عکس روی دسکتاپ دارم")
    # A bare greeting deliberately gets the broad cross-domain menu (it may be a
    # follow-up to a previous result), so the narrowing check uses a web-only query.
    web_prompt = build_router_prompt("latest football news today")
    assert "ask_computer ->" in file_prompt
    assert "ask_computer ->" not in web_prompt


def test_capability_and_permission_results_are_structured():
    caps = list_capabilities("fa")
    assert isinstance(caps, ToolResult) and "تحلیل پروژه" in caps.text
    perms = check_permissions("en")
    assert isinstance(perms, ToolResult) and "Permissions:" in perms.text


def test_read_only_path_recovery_never_retries_writes():
    from tools.result import ToolResult

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        docs = home / "Documents"
        docs.mkdir()
        actual = docs / "notes.txt"
        actual.write_text("verified", encoding="utf-8")
        missing = docs / "notez.txt"

        original = registry.TOOLS["preview_file"]
        def preview(path, language="fa"):
            if not Path(path).exists():
                raise FileNotFoundError(path)
            return ToolResult(text=Path(path).read_text(encoding="utf-8"))
        registry.TOOLS["preview_file"] = preview
        try:
            with patch.object(Path, "home", return_value=home):
                recovered = asyncio.run(registry.execute_tool(
                    "preview_file", {"path": str(missing)}, "en", structured=True
                ))
            assert recovered.ok and recovered.text.startswith("(I corrected the path")
            assert "verified" in recovered.text
        finally:
            registry.TOOLS["preview_file"] = original

        original_write = registry.TOOLS["write_file"]
        attempts = []
        def write(path, language="fa"):
            attempts.append(path)
            raise FileNotFoundError(path)
        registry.TOOLS["write_file"] = write
        try:
            with patch.object(Path, "home", return_value=home):
                failed = asyncio.run(registry.execute_tool(
                    "write_file", {"path": str(missing)}, "en", structured=True
                ))
            assert not failed.ok and failed.error == "path"
            assert attempts == [str(missing)]  # no automatic retry for a write tool
        finally:
            registry.TOOLS["write_file"] = original_write


def test_engine_keeps_elsa_context_and_emits_verified_file_cards():
    import conversation.engine as engine_module

    async def no_memories(*args, **kwargs):
        return []

    class FakeLLM:
        def __init__(self):
            self.calls = []
        async def chat(self, **kwargs):
            self.calls.append(kwargs)
            return "ok"
        async def chat_stream(self, **kwargs):
            self.calls.append(kwargs)
            yield "ok"

    async def scenario():
        engine = engine_module.ConversationEngine()
        engine.llm = FakeLLM()
        engine.router.llm = engine.llm
        engine.messages = [{"role": "user", "content": "یه شعر درباره بهار بگو"}]
        with patch.object(engine_module, "relevant_memories", no_memories):
            await engine._run_chat()
        call = engine.llm.calls[-1]
        assert call["temperature"] == TEMPERATURE["creative"]
        assert "خلاقه" in call["messages"][0]["content"]

        events = []
        engine.add_listener(events.append)
        fake_item = {
            "path": "/tmp/hybrid-result.jpg", "name": "hybrid-result.jpg",
            "folder": "/tmp", "size": 12, "kind": "image", "mtime": "2026-11-03T00:00:00",
        }
        original_execute = engine_module.execute_tool
        async def fake_execute(*args, **kwargs):
            return ToolResult(text="یک عکس پیدا کردم.", data={"items": [fake_item]})
        engine_module.execute_tool = fake_execute
        try:
            answer = await engine._run_tool({"tool": "query_files", "arguments": {"types": "image"}})
        finally:
            engine_module.execute_tool = original_execute
        assert answer == "یک عکس پیدا کردم."
        assert [event["type"] for event in events] == ["tool", "files", "tool"]
        assert events[1]["items"][0]["path"] == fake_item["path"]
        assert engine.recent_tool_activity[-1]["status"] == "completed"
        assert engine_module.ConversationEngine._requires_confirmation({
            "type": "tool", "tool": "write_file",
            "arguments": {"name": "existing.txt", "overwrite": True},
        })

    asyncio.run(scenario())


if __name__ == "__main__":
    tests = [
        test_tool_catalog_and_normalization,
        test_file_query_count_sort_and_random_are_bounded,
        test_natural_language_file_queries_and_project_intelligence,
        test_working_memory_resolves_only_real_recent_paths,
        test_working_memory_prompt_block_handles_items_without_a_name,
        test_router_uses_fast_file_parser_and_capability_tools,
        test_capability_and_permission_results_are_structured,
        test_read_only_path_recovery_never_retries_writes,
        test_engine_keeps_elsa_context_and_emits_verified_file_cards,
    ]
    for test in tests:
        test()
        print("ok", test.__name__)
    print(f"Hybrid ELSA tests passed ({len(tests)}/{len(tests)}) ✅")
