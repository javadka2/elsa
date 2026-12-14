"""Read-only listing regression contracts (temporary synthetic tree, no API)."""
from pathlib import Path
import tempfile
import asyncio
from search.fileindex import FileQuery, run_query
from search import taxonomy
from search.service import list_directory_page, list_directory
from tools.file_query_tools import query_files
from conversation.router import Router
from conversation.engine import ConversationEngine
from search.nlquery import parse_file_question

class NoLLM:
    async def chat(self, *args, **kwargs):
        raise AssertionError("Page navigation must not call Groq")

def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for i in range(589):
            sub = root / ("one" if i % 2 else "two")
            sub.mkdir(exist_ok=True)
            (sub / f"file-{i // 2:03d}.unknown").write_text("x")
        paths = []
        for offset, size in [(0, 200), (200, 200), (400, 189)]:
            page = run_query(FileQuery(roots=[root], sort="name", descending=False, limit=200, offset=offset))
            assert page.scan_complete and page.total == 589 and len(page.items) == size
            assert page.has_more == (offset < 400)
            assert page.next_offset == (offset + size if offset < 400 else None)
            paths.extend(item.path for item in page.items)
        assert len(paths) == len(set(paths)) == 589
        assert set(paths) == {str(p) for p in root.rglob("*.unknown")}
        assert run_query(FileQuery(roots=[root, root / "one"], count_only=True)).total == 589
        assert run_query(FileQuery(roots=[root], kind="folder", count_only=True)).total == 2
        assert run_query(FileQuery(roots=[root], kind="all", count_only=True)).total == 591
        assert run_query(FileQuery(roots=[root], recursive=False)).total == 0
        assert run_query(FileQuery(roots=[root], types=taxonomy.resolve("pdf"))).total == 0
        (root / ".hidden").touch()
        assert run_query(FileQuery(roots=[root], count_only=True)).total == 589
        assert run_query(FileQuery(roots=[root], count_only=True, include_hidden=True)).total == 590
        (root / "node_modules").mkdir()
        (root / "node_modules" / "ignored.js").touch()
        assert run_query(FileQuery(roots=[root], count_only=True)).total == 589
        assert run_query(FileQuery(roots=[root], count_only=True, include_excluded=True)).total == 590
        result = asyncio.run(query_files(location=str(root), sort="name", descending=False, limit=200, language="en"))
        assert result.data["count"] == 589 and result.data["next_offset"] == 200
        assert result.data["scan_complete"] and result.data["has_more"]
        continued = asyncio.run(query_files(location=str(root), sort="name", descending=False, limit=200, offset=200, expected_snapshot=result.data["snapshot"], language="en"))
        assert continued.ok and continued.data["returned"] == 200
        (root / "new.unknown").touch()
        changed = asyncio.run(query_files(location=str(root), sort="name", descending=False, limit=200, offset=200, expected_snapshot=result.data["snapshot"], language="en"))
        assert not changed.ok
        (root / "new.unknown").unlink()
        direct = list_directory_page(path=str(root / "two"), limit=200, language="en")
        assert direct.data["count"] == 295 and direct.data["next_offset"] == 200
        last = list_directory_page(path=str(root / "two"), limit=200, offset=200, language="en")
        assert last.data["returned"] == 95 and last.data["next_offset"] is None
        assert not {p["path"] for p in direct.items} & {p["path"] for p in last.items}
        (root / "two" / "new.unknown").touch()
        assert not list_directory_page(path=str(root / "two"), limit=200, offset=200, expected_snapshot=direct.data["snapshot"]).ok
        (root / "two" / "new.unknown").unlink()
        assert isinstance(list_directory(path=str(root), language="en"), str)
        assert not list_directory_page(path=str(root / "missing")).ok
        # The local NL parser must recognize an unfiltered "all files" listing
        # and a recursive audio count; neither should require a Groq route.
        all_files = parse_file_question("List all files in Downloads, including subfolders")
        assert all_files is not None and all_files.intent == "list"
        assert all_files.query.limit == 200 and all_files.query.recursive
        audio_count = parse_file_question("Count all audio files in Downloads, including subfolders")
        assert audio_count is not None and audio_count.intent == "count"
        assert audio_count.query.count_only and audio_count.query.recursive
        assert {item.key for item in audio_count.query.types} == {"audio"}

        router = Router(NoLLM())
        all_route = asyncio.run(router.route(
            "List all files in Downloads, including subfolders",
            [{"role":"user","content":"List all files in Downloads, including subfolders"}],
        ))
        assert all_route == {"type":"tool","tool":"ask_computer","arguments":{"question":"List all files in Downloads, including subfolders"}}
        count_route = asyncio.run(router.route(
            "Count all audio files in Downloads, including subfolders",
            [{"role":"user","content":"Count all audio files in Downloads, including subfolders"}],
        ))
        assert count_route["type"] == "tool" and count_route["tool"] == "ask_computer"
        folder_route = asyncio.run(router.route(
            "List the contents of Downloads/extension",
            [{"role":"user","content":"List the contents of Downloads/extension"}],
        ))
        assert folder_route["tool"] == "list_directory"
        assert folder_route["arguments"]["path"] == "Downloads/extension"

        # Simulate the activity record produced by the engine after a completed
        # first page. The engine stores the verified continuation separately
        # from the original arguments, including its snapshot token.
        engine = object.__new__(ConversationEngine)
        engine.recent_tool_activity = []
        first_page_args = {
            "location": str(root), "sort": "name", "descending": False,
            "limit": 200, "offset": 0, "recursive": True, "kind": "file",
        }
        next_page_args = {
            **first_page_args, "offset": 200, "expected_snapshot": "589:fixture",
        }
        engine._record_tool_activity(
            "query_files", first_page_args, "completed", result_count=589,
        )
        engine.recent_tool_activity[-1]["file_page"] = {
            "tool": "query_files", "arguments": next_page_args,
        }
        activity = engine.recent_tool_activity

        # "next page" reuses only the verified continuation and must not wake Groq.
        next_route = asyncio.run(router.route(
            "next page", [{"role":"user","content":"next page"}], tool_activity=activity,
        ))
        assert next_route == {
            "type": "tool", "tool": "query_files", "arguments": next_page_args,
        }

        # "ok" after a page is an acknowledgement, never a request to invent
        # the next page. It must not wake the LLM.
        ack = asyncio.run(router.route(
            "ok", [{"role":"user","content":"ok"}], tool_activity=activity,
        ))
        assert ack["type"] == "answer" and "next page" in ack["response"].lower()
        stop = asyncio.run(router.route(
            "leave it, its ok", [{"role":"user","content":"leave it, its ok"}], tool_activity=activity,
        ))
        assert stop["type"] == "answer" and stop["response"].startswith("Okay")

        # Query parameters retain their original JSON types in the audit trail.
        complete_args = {
            "location": "downloads", "types": "audio", "recursive": True,
            "count_only": True, "descending": False, "limit": 200,
            "offset": 200, "expected_snapshot": "590:fixture",
        }
        engine._record_tool_activity("query_files", complete_args, "completed")
        assert engine.recent_tool_activity[-1]["arguments"] == complete_args
        print("File listing pagination regression tests passed (589 unique files, 3 pages).")

if __name__ == "__main__":
    main()
