"""File tools for the whole computer: structured queries, natural questions,
random pick, deep search, folder and project understanding. All read-only."""
from __future__ import annotations

import asyncio
import random
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from conversation.working_memory import working_memory
from search import deep, taxonomy
from search.common import resolve_read_path
from search.fileindex import FileQuery, QueryResult, human_size, run_query
from search.nlquery import Parsed, parse_file_question, query_from_arguments, resolve_roots
from search.understand import analyze_project_data, describe_folder_data, format_folder, format_project
from tools.mac.common import msg
from tools.permissions import fix_hint
from tools.result import ToolResult

SORT_LABEL = {"size": ("حجم", "size"), "modified": ("تاریخ تغییر", "modified date"), "created": ("تاریخ ساخت", "created date"), "name": ("اسم", "name")}
WHERE_LABEL = {"computer": ("پوشه‌های کاربر و درایوهای خارجی", "user folders and mounted external volumes"), "home": ("پوشه‌ی شخصی", "your home folder"), "desktop": ("Desktop", "Desktop"),
               "downloads": ("Downloads", "Downloads"), "documents": ("Documents", "Documents"), "pictures": ("Pictures", "Pictures"),
               "movies": ("Movies", "Movies"), "music": ("Music", "Music"), "icloud": ("iCloud Drive", "iCloud Drive")}


def open_path(path: str) -> bool:
    if sys.platform != "darwin":
        return False
    try:
        subprocess.run(["/usr/bin/open", path], check=True, timeout=15)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _label(types: list[taxonomy.FileType], language: str) -> str:
    if not types:
        return "files" if language == "en" else "فایل"
    return (" / " if language == "en" else " و ").join(t.en if language == "en" else t.fa for t in types)


def _short_folder(folder: str) -> str:
    home = str(Path.home())
    return "~" + folder[len(home):] if folder.startswith(home) else folder


def _line(index: int, item) -> str:
    return f"{index}) {item.name} — {human_size(item.size)} — {datetime.fromtimestamp(item.mtime):%Y-%m-%d} — {_short_folder(item.folder)}"


def _notes(qr: QueryResult, language: str) -> list[str]:
    notes = []
    if qr.truncated:
        notes.append(msg(language, f"(فقط {qr.scanned:,} فایل اول رو بررسی کردم؛ ممکنه نتیجه کامل نباشه)",
                         f"(I only scanned the first {qr.scanned:,} files, so the result may be incomplete)"))
    if qr.errors:
        notes.append(msg(language, f"در خواندن {qr.errors} مورد خطا رخ داد؛ نتیجه ممکن است ناقص باشد.", f"{qr.errors} filesystem read errors; results may be incomplete."))
    if qr.denied:
        names = ", ".join(Path(d).name for d in qr.denied[:4])
        code = "files_folders" if any(Path(d).name in {"Desktop", "Documents", "Downloads"} for d in qr.denied) else "full_disk_access"
        notes.append(msg(language, f"به این پوشه‌ها دسترسی نداشتم: {names}. ", f"I had no access to: {names}. ") + fix_hint(code, language))
    return notes


def render(q: FileQuery, qr: QueryResult, intent: str, language: str, where: str = "", date_label: str = "") -> str:
    label = _label(q.types, language) if q.kind == "file" or q.types else msg(language, "پوشه" if q.kind == "folder" else "مورد", "folders" if q.kind == "folder" else "items")
    place = f" {where}" if where else ""
    when = ((f" — بازه: {date_label}" if language != "en" else f" — period: {date_label}") if date_label else "")
    if intent == "count" or q.count_only:
        if qr.total == 0:
            body = msg(language, f"هیچ {label}ی{place}{when} پیدا نکردم.", f"I found no {label}{place}{when}.")
        else:
            body = msg(language, f"{qr.total:,} {label}{place}{when} پیدا کردم ({human_size(qr.total_size)}).",
                       f"I found {qr.total:,} {label}{place}{when} ({human_size(qr.total_size)}).")
            if len(qr.by_folder) > 1 or (qr.by_folder and "." not in qr.by_folder):
                top = "، ".join(f"{k if k != '.' else '/'} ({v})" for k, v in qr.by_folder.items())
                body += "\n" + msg(language, f"بیشترشون توی: {top}", f"Mostly in: {top}")
            if len(q.types) != 1 and len(qr.by_kind) > 1:
                body += "\n" + ", ".join(f"{k} {v}" for k, v in qr.by_kind.items())
    elif qr.total == 0:
        body = msg(language, f"چیزی پیدا نکردم{place}{when}.", f"I found nothing{place}{when}.")
    elif intent == "random":
        head = msg(language, f"انتخاب تصادفی من (از بین {qr.total:,} {label}):", f"My random pick (out of {qr.total:,} {label}):")
        body = head + "\n" + "\n".join(_line(i, it) for i, it in enumerate(qr.items, 1))
    else:
        sort_name = SORT_LABEL.get(q.sort, SORT_LABEL["modified"])[1 if language == "en" else 0]
        start = qr.offset + 1 if qr.items else 0
        end = qr.offset + len(qr.items) if qr.items else 0
        head = msg(language, f"{len(qr.items)} از {qr.total:,} {label}{place}{when} (بر اساس {sort_name}؛ {start}–{end}):",
                   f"{len(qr.items)} of {qr.total:,} {label}{place}{when} (by {sort_name}; {start}–{end}):")
        body = head + "\n" + "\n".join(_line(i, it) for i, it in enumerate(qr.items, 1))
        if qr.next_offset is not None:
            remaining = qr.total - qr.next_offset
            body += "\n" + msg(language, f"{remaining:,} مورد باقی مانده؛ برای ادامه صفحه بعد را بخواه.", f"{remaining:,} remaining; ask for the next page.")
    return "\n".join([body, *_notes(qr, language)])


def _result(qr: QueryResult, text: str, intent: str) -> ToolResult:
    return ToolResult(text=text, data={"items": [item.as_dict() for item in qr.items], "count": qr.total, "total_size": qr.total_size,
                                       "intent": intent, "truncated": qr.truncated, "denied": qr.denied,
                                       "scan_complete": qr.scan_complete, "scan_errors": qr.errors,
                                       "offset": qr.offset, "returned": len(qr.items), "has_more": qr.has_more,
                                       "next_offset": qr.next_offset, "snapshot": qr.snapshot})


async def _execute(q: FileQuery, intent: str, language: str, where: str, date_label: str, open_it: bool, expected_snapshot: str = "") -> ToolResult:
    if not q.roots:
        return ToolResult(text=msg(language, "اون پوشه یا مسیر رو پیدا نکردم.", "I couldn't find that folder or path."), ok=False, error="path")
    qr = await asyncio.to_thread(run_query, q)
    if expected_snapshot and (not qr.scan_complete or qr.snapshot != expected_snapshot):
        return ToolResult(text=msg(language, "فهرست فایل‌ها تغییر کرده یا اسکن ناقص است؛ فهرست را از ابتدا درخواست کن.", "The file list changed or the scan is incomplete; request the listing again from the beginning."), ok=False, error="invalid")
    text = render(q, qr, intent, language, where, date_label)
    if open_it and len(qr.items) == 1:
        opened = await asyncio.to_thread(open_path, qr.items[0].path)
        text += "\n" + (msg(language, "بازش کردم ✅", "Opened it ✅") if opened else msg(language, "نتونستم بازش کنم.", "I couldn't open it."))
    return _result(qr, text, intent)


async def query_files(
    types: str = "", location: str = "computer", name_contains: str = "", modified_after: str = "", modified_before: str = "",
    min_size: str = "", max_size: str = "", sort: str = "modified", descending: bool = True, limit: int = 10,
    count_only: bool = False, random_count: int = 0, open: bool = False, language: str = "fa",  # noqa: A002
    offset: int = 0, kind: str = "file", recursive: bool = True, include_hidden: bool = False,
    include_excluded: bool = False, expected_snapshot: str = "",
) -> ToolResult:
    arguments = {k: v for k, v in locals().items() if k not in {"language", "open"}}
    q = query_from_arguments(arguments)
    names = [n for n in str(location or "computer").replace("|", ",").split(",") if n.strip()]
    where = ("in " if language == "en" else "توی ") + " و ".join(WHERE_LABEL.get(n.strip().lower(), (n, n))[1 if language == "en" else 0] for n in names)
    intent = "count" if q.count_only else "random" if (q.random_count or q.sort == "random") else "list"
    return await _execute(q, intent, language, where, "", bool(open) and offset == 0 and (q.random_count == 1 or q.limit == 1), expected_snapshot)


async def ask_computer(question: str, language: str = "fa", offset: int = 0, expected_snapshot: str = "") -> ToolResult:
    parsed: Parsed | None = parse_file_question(question)
    if parsed is not None:
        parsed.query.offset = offset
        where = msg(language, f"روی {parsed.location_label}", f"on {parsed.location_label}") if parsed.location_names else ""
        return await _execute(parsed.query, parsed.intent, language, where, parsed.date_label, parsed.query.open_after and offset == 0, expected_snapshot)
    if offset:
        return ToolResult(text=msg(language, "صفحه‌بندی این جست‌وجو در دسترس نیست.", "Paging is unavailable for this search."), ok=False, error="invalid")
    return await deep_search(query=question, language=language)


async def pick_random(count: int = 1, open: bool = False, language: str = "fa") -> ToolResult:  # noqa: A002
    items = working_memory.items if working_memory.fresh else []
    if not items:
        return ToolResult(text=msg(language, "هنوز نتیجه‌ای ندارم که ازش انتخاب کنم. اول یه جست‌وجو بکن.", "I have no earlier results to pick from. Search first."), ok=False, error="invalid")
    chosen = random.SystemRandom().sample(items, min(max(1, int(count)), len(items)))
    lines = [f"{i}) {it.get('name', it.get('path', ''))} — {_short_folder(str(it.get('folder', '')))}" for i, it in enumerate(chosen, 1)]
    text = msg(language, f"از بین {len(items)} مورد، این رو انتخاب کردم:\n", f"Out of {len(items)} results I picked:\n") + "\n".join(lines)
    if open and len(chosen) == 1 and chosen[0].get("path"):
        ok = await asyncio.to_thread(open_path, chosen[0]["path"])
        text += "\n" + (msg(language, "بازش کردم ✅", "Opened it ✅") if ok else msg(language, "نتونستم بازش کنم.", "I couldn't open it."))
    return ToolResult(text=text, data={"items": chosen})


async def deep_search(query: str, location: str = "computer", types: str = "", limit: int = 10, language: str = "fa") -> ToolResult:
    """Find files by name, content and meaning, planned per request.

    1. the model reads the request and plans keywords (synonyms, translations),
       content rewrites and file types; a rule-based plan is the fallback;
    2. file names are scanned (fuzzy + planner keywords) while the hybrid index
       (embeddings + BM25) is queried;
    3. both are fused by rank and every hit says why it matched and how confident
       the evidence is.
    """
    from config import SEARCH_SEMANTIC_AUTO_INDEX, SEARCH_SEMANTIC_AUTO_INDEX_MAX_FILES
    from search.planner import plan_search
    from search.semantic import active_search_model, hybrid_retrieve, start_background_index

    plan = await plan_search(query, language)
    words = deep.tokens(query)
    keywords = [k for k in plan.keywords if k.casefold() not in {w.casefold() for w in words}]
    roots = resolve_roots([n for n in str(location or "computer").replace("|", ",").split(",") if n.strip()])
    user_types = taxonomy.resolve(types) or taxonomy.types_in_text(query)
    plan_types = [] if user_types else taxonomy.resolve(plan.types)
    limit = max(1, min(int(limit), 30))
    requested_locations = [n.strip() for n in str(location or "computer").replace("|", ",").split(",") if n.strip()]
    # A specific location gets its own semantic index. "computer" falls back
    # to the Home index (external-volume filename search still runs below).
    semantic_root = requested_locations[0] if len(requested_locations) == 1 and requested_locations[0].lower() != "computer" else "home"

    async def semantic_lookup():
        try:
            model = await active_search_model()
            result = await asyncio.wait_for(
                hybrid_retrieve(
                    query, root=semantic_root, model=model, top_k=14, per_file=1,
                    extra_queries=plan.queries, keywords=plan.keywords,
                    auto_index=False, refresh_stale=True,
                ),
                timeout=12,
            )
            if result.get("files_indexed", 1) == 0 and SEARCH_SEMANTIC_AUTO_INDEX:
                result["indexing_started"] = start_background_index(
                    semantic_root, model=model, max_files=SEARCH_SEMANTIC_AUTO_INDEX_MAX_FILES)
            return result
        except Exception:
            return {"mode": "none", "chunks": []}

    name_task = asyncio.to_thread(deep.scan_names, words, roots, user_types, keywords=keywords)
    name_result, retrieved = await asyncio.gather(name_task, semantic_lookup())
    name_hits, truncated, denied = name_result
    chunks = retrieved.get("chunks", [])
    semantic: dict[str, float] = {}
    detail: dict[str, dict] = {}
    for chunk in chunks:
        path = chunk["path"]
        if float(chunk["score"]) > semantic.get(path, 0.0):
            semantic[path] = float(chunk["score"])
            detail[path] = {"dense": chunk.get("dense"), "lexical": bool(chunk.get("lexical"))}
    ranked = [deep.stat_hit(h) for h in deep.merge(name_hits, semantic, limit=limit, detail=detail)]
    if user_types:
        ranked = [h for h in ranked if taxonomy.matches(h.path, user_types)]
    elif plan_types:
        # The model's guess about the file type only narrows results when something matches it.
        narrowed = [h for h in ranked if taxonomy.matches(h.path, plan_types)]
        ranked = narrowed or ranked

    notes: list[str] = []
    if retrieved.get("indexing_started"):
        notes.append(msg(language, "(ایندکس محتوای فایل‌ها رو دارم تو پس‌زمینه می‌سازم؛ چند دقیقه‌ی دیگه نتیجه‌ی محتوایی بهتری می‌گیری)",
                         "(I started building the content index in the background; content results get better in a few minutes)"))
    elif retrieved.get("mode") == "lexical":
        notes.append(msg(language, "(مدل embedding در دسترس نیست؛ محتوا فقط با کلمه‌ها جست‌وجو شد)",
                         "(the embedding model isn't running, so content was searched by keywords only)"))
    notes += _notes(QueryResult([], 0, 0, 0, truncated, denied, {}, {}, 0.0), language)

    if not ranked:
        text = msg(language, "چیز مرتبطی پیدا نکردم.", "I found nothing relevant.")
        if not retrieved.get("chunks") and not retrieved.get("indexing_started") and retrieved.get("files_indexed", 0) == 0:
            text += " " + msg(language, "اگه محتوای فایل مهمه، بگو «ایندکس فایل‌ها رو بساز» و دوباره بپرس.",
                              "If the content matters, ask me to build the search index and try again.")
        return ToolResult(text=text + "".join("\n" + n for n in notes))

    why = {"name": msg(language, "اسمش", "name"), "content": msg(language, "محتواش", "content"), "meaning": msg(language, "مفهومش", "meaning")}
    conf = {"strong": msg(language, "قوی", "strong"), "likely": msg(language, "محتمل", "likely"), "possible": msg(language, "احتمالی", "possible")}
    lines = [
        f"{i}) {Path(h.path).name} — {human_size(h.size)} — {_short_folder(str(Path(h.path).parent))}"
        f"  [{' + '.join(why[r] for r in h.reasons)}; {conf[h.confidence]}]"
        for i, h in enumerate(ranked, 1)
    ]
    text = msg(language, f"{len(ranked)} نتیجه‌ی مرتبط:\n", f"{len(ranked)} relevant results:\n") + "\n".join(lines)
    text += "".join("\n" + n for n in notes)
    items = [{"path": h.path, "name": Path(h.path).name, "size": h.size, "folder": str(Path(h.path).parent), "kind": taxonomy.kind_of(h.path),
              "mtime": datetime.fromtimestamp(h.mtime).isoformat(timespec="seconds") if h.mtime else "",
              "reasons": h.reasons, "confidence": h.confidence} for h in ranked]
    return ToolResult(text=text, data={"items": items, "count": len(items), "plan": {"source": plan.source, "keywords": plan.keywords, "queries": plan.queries}})


def _folder_path(path: str) -> Path:
    names = {"desktop": "Desktop", "documents": "Documents", "downloads": "Downloads", "home": "", "pictures": "Pictures", "movies": "Movies", "music": "Music"}
    key = (path or "").strip().lower()
    return Path.home() / names[key] if key in names else resolve_read_path(path)


async def describe_folder(path: str = "home", language: str = "fa") -> ToolResult:
    folder = _folder_path(path)
    if not folder.is_dir():
        return ToolResult(text=msg(language, "این پوشه وجود نداره.", "That folder doesn't exist."), ok=False, error="path")
    data = await asyncio.to_thread(describe_folder_data, folder)
    return ToolResult(text=format_folder(data, language), data={"folder": data})


async def analyze_project(path: str, language: str = "fa") -> ToolResult:
    folder = _folder_path(path)
    if not folder.is_dir():
        return ToolResult(text=msg(language, "این پوشه وجود نداره.", "That folder doesn't exist."), ok=False, error="path")
    data = await asyncio.to_thread(analyze_project_data, folder)
    return ToolResult(text=format_project(data, language), data={"project": data})
