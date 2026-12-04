import tempfile
import sys
import types
from pathlib import Path
from unittest.mock import patch

from search import service
from tools import system_tools
from conversation.router import Router


def test_image_count_uses_real_file_extensions():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "Telegram"
        folder.mkdir()
        for name in (
            "one.png", "two.jpg", "three.jpeg", "four.webp",
            "five.gif", "six.heic", "seven.svg",
        ):
            (folder / name).write_bytes(b"image")
        (folder / "not-image.pdf").write_text("document", encoding="utf-8")
        (folder / "not-image.xlsx").write_text("spreadsheet", encoding="utf-8")
        (folder / "subfolder").mkdir()

        with patch.object(service, "resolve_read_path", return_value=folder):
            result = service.count_directory_items(str(folder), kind="image")
        assert "7" in result, result
        assert "not-image.pdf" not in result
        assert "not-image.xlsx" not in result


def test_file_count_does_not_count_directories():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "a.txt").write_text("a", encoding="utf-8")
        (folder / "b.pdf").write_text("b", encoding="utf-8")
        (folder / "child").mkdir()
        with patch.object(service, "resolve_read_path", return_value=folder):
            result = service.count_directory_items(str(folder), kind="file")
        assert "2" in result, result
        assert "child" not in result


def test_write_file_reads_back_exact_content():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        with patch.dict(system_tools.LOCATIONS, {"desktop": base}):
            result = system_tools.write_file(
                name="script.py",
                content='print("Hello, World!")\n',
                location="desktop",
            )
        target = base / "script.py"
        assert target.is_file()
        assert target.read_text(encoding="utf-8") == 'print("Hello, World!")\n'
        assert "تأیید شد" in result


def test_write_file_does_not_overwrite_nonempty_file_without_permission():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        target = base / "script.py"
        target.write_text("old content", encoding="utf-8")
        with patch.dict(system_tools.LOCATIONS, {"desktop": base}):
            result = system_tools.write_file(
                name="script.py",
                content='print("Hello, World!")\n',
                location="desktop",
                overwrite=False,
            )
        assert target.read_text(encoding="utf-8") == "old content"
        assert "overwrite" in result.lower() or "جایگزین" in result


def test_directory_followups_are_not_decided_by_deterministic_phrase_rules():
    # Folder navigation/listing/counting must go through the semantic router.
    # The deterministic follow-up helper is reserved for narrow file actions.
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        telegram = home / "Downloads" / "Telegram"
        telegram.mkdir(parents=True)
        activity = [{
            "tool": "list_directory",
            "status": "completed",
            "arguments": {"path": str(telegram)},
        }]
        messages = [
            {"role": "user", "content": "فولدر Telegram در Downloads رو باز کن"},
            {"role": "assistant", "content": "مسیر فعلی شد Telegram"},
            {"role": "user", "content": "درونش فایلی وجود داره؟"},
        ]
        with patch.object(Path, "home", return_value=home):
            action = Router(None)._deterministic_file_followup(
                messages[-1]["content"], messages, activity
            )
        assert action is None


def test_directory_image_counts_are_delegated_to_semantic_router():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        downloads = home / "Downloads"
        downloads.mkdir()
        activity = [{
            "tool": "list_directory",
            "status": "completed",
            "arguments": {"path": str(downloads)},
        }]
        messages = [
            {"role": "user", "content": "محتویات Downloads رو فهرست کن"},
            {"role": "assistant", "content": "محتویات Downloads"},
            {"role": "user", "content": "چندتا عکس بین این فایل ها وجود داره؟"},
        ]
        with patch.object(Path, "home", return_value=home):
            action = Router(None)._deterministic_file_followup(
                messages[-1]["content"], messages, activity
            )
        assert action is None


def test_write_code_followup_is_a_router_candidate():
    samples = [
        "درونش میتونی یه کدی بنویسی که hello world چاپ کنه",
        "write Hello World code inside it",
    ]
    for text in samples:
        assert Router._matches_any(text.casefold(), Router.TOOL_PATTERNS), text


def test_router_semantically_routes_write_to_recently_created_file():
    import json

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def chat(self, **kwargs):
            self.messages = kwargs["messages"]
            return json.dumps({
                "type": "tool",
                "intent": "execute",
                "confidence": 0.99,
                "tool": "write_file",
                "arguments": {
                    "name": "script.py",
                    "content": 'print("Hello, World!")\n',
                    "location": "desktop",
                    "overwrite": False,
                },
            })

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        desktop = home / "Desktop"
        desktop.mkdir()
        activity = [{
            "tool": "create_file",
            "status": "completed",
            "arguments": {"name": "script.py", "location": "desktop"},
        }]
        llm = FakeLLM()
        messages = [
            {"role": "user", "content": "روی دسکتاپ یه فایل پایتونی بساز"},
            {"role": "assistant", "content": "فایل ساخته شد."},
            {"role": "user", "content": "درونش کدی بنویس که Hello World چاپ کنه"},
        ]
        registry_stub = types.ModuleType("tools.registry")
        registry_stub.TOOLS = {"write_file": system_tools.write_file}
        with patch.object(Path, "home", return_value=home):
            with patch.dict(sys.modules, {"tools.registry": registry_stub}):
                action = __import__("asyncio").run(
                    Router(llm).route(messages[-1]["content"], messages, activity)
                )
        assert action["type"] == "tool", action
        assert action["tool"] == "write_file", action
        router_context = "\n".join(item["content"] for item in llm.messages)
        assert "script.py" in router_context
        assert "desktop" in router_context


def test_write_file_verification_failure_is_not_reported_as_success():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        with patch.dict(system_tools.LOCATIONS, {"desktop": base}):
            with patch.object(Path, "read_text", return_value="wrong content"):
                try:
                    system_tools.write_file(
                        name="script.py",
                        content='print("Hello, World!")\n',
                        location="desktop",
                    )
                except OSError as exc:
                    assert "verification failed" in str(exc).lower()
                else:
                    raise AssertionError("write_file must fail if read-back differs")


def test_created_file_is_not_misidentified_as_a_directory():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        desktop = home / "Desktop"
        desktop.mkdir()
        target = desktop / "script.py"
        target.write_text("print('hi')", encoding="utf-8")
        activity = [{
            "tool": "create_file",
            "status": "completed",
            "arguments": {"name": "script.py", "location": "desktop"},
        }]
        with patch.object(Path, "home", return_value=home):
            assert Router._path_from_recent_tool_activity(activity) == str(target.resolve())
            assert Router._path_from_recent_tool_activity(
                activity, require_directory=True
            ) is None


if __name__ == "__main__":
    tests = [
        test_image_count_uses_real_file_extensions,
        test_file_count_does_not_count_directories,
        test_write_file_reads_back_exact_content,
        test_write_file_does_not_overwrite_nonempty_file_without_permission,
        test_directory_followups_are_not_decided_by_deterministic_phrase_rules,
        test_directory_image_counts_are_delegated_to_semantic_router,
        test_write_code_followup_is_a_router_candidate,
        test_router_semantically_routes_write_to_recently_created_file,
        test_write_file_verification_failure_is_not_reported_as_success,
        test_created_file_is_not_misidentified_as_a_directory,
    ]
    for test in tests:
        test()
    print(f"Stage 2.7.1 file intelligence tests passed ({len(tests)}/{len(tests)}) ✅")
