from __future__ import annotations

import asyncio
import hashlib
import os
import time
from datetime import datetime
from pathlib import Path

from config import (
    SEARCH_DEFAULT_LIMIT,
    SEARCH_SEMANTIC_AUTO_INDEX,
    SEARCH_SEMANTIC_AUTO_INDEX_MAX_FILES,
    SEARCH_SEMANTIC_MODEL,
)
from search.common import PROJECT_MARKERS, HOME, human_size, is_excluded, iter_files, resolve_read_path, resolve_root, resolve_user_path
from search.content import search_text_content
from search.documents import extract_text
from search.semantic import active_search_model, build_index, semantic_search as semantic_search_impl
from search.spotlight import spotlight_filename_search


SEARCH_QUERY_ALIASES = {
    "پایتون": ("python",),
    "پایتون۳": ("python3", "python"),
    "پی دی اف": ("pdf",),
    "پی‌دی‌اف": ("pdf",),
    "پی‌دی اف": ("pdf",),
    "جاوااسکریپت": ("javascript", "js"),
    "جاوا اسکریپت": ("javascript", "js"),
    "تایپ اسکریپت": ("typescript", "ts"),
    "فست ای پی آی": ("fastapi",),
}

# Search/List results shown to the user intentionally contain only friendly
# names. Full paths remain in this private runtime context so follow-up commands
# like «اولی رو باز کن» or «داخلش رو نشون بده» still have exact filesystem
# grounding without forcing TTS to read /Users/... paths.
_LAST_RESULT_PATHS: list[str] = []
_LAST_LISTED_DIRECTORY: str | None = None


def _remember_paths(paths: list[Path | str], *, listed_directory: Path | str | None = None) -> None:
    global _LAST_RESULT_PATHS, _LAST_LISTED_DIRECTORY
    cleaned: list[str] = []
    for item in paths:
        try:
            path = Path(item).expanduser().resolve()
        except Exception:
            path = Path(str(item)).expanduser()
        cleaned.append(str(path))
    _LAST_RESULT_PATHS = cleaned
    if listed_directory is not None:
        try:
            _LAST_LISTED_DIRECTORY = str(Path(listed_directory).expanduser().resolve())
        except Exception:
            _LAST_LISTED_DIRECTORY = str(listed_directory)


def get_last_result_paths() -> list[str]:
    return list(_LAST_RESULT_PATHS)


def get_last_listed_directory() -> str | None:
    return _LAST_LISTED_DIRECTORY


def _query_variants(query: str) -> list[str]:
    raw = query.strip()
    if not raw:
        return []
    variants = [raw]
    lower = raw.lower()
    for key, aliases in SEARCH_QUERY_ALIASES.items():
        if key in lower:
            variants.extend(aliases)
    result: list[str] = []
    seen: set[str] = set()
    for item in variants:
        key = item.casefold()
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def _name_match_rank(name: str, variants: list[str]) -> int | None:
    """0 = same name, 1 = every query word appears as a whole word, 2 = every word appears
    somewhere in the name, None = no match. Underscores, dashes, dots, Persian yeh/kaf
    variants and ZWNJ are ignored, so "tax form" finds Tax_Form_2024.pdf."""
    from search.textnorm import normalize, tokenize
    stem = normalize(name.rsplit(".", 1)[0] if "." in name.strip(".") else name)
    stem = " ".join(stem.replace("-", " ").replace(".", " ").split())
    words = set(stem.split())
    best: int | None = None
    for variant in variants:
        query = " ".join(normalize(variant).replace("-", " ").replace(".", " ").split())
        tokens = tokenize(variant)
        if not tokens:
            continue
        if query == stem:
            rank = 0
        elif all(t in words for t in tokens):
            rank = 1
        elif all(t in stem for t in tokens):
            rank = 2
        else:
            continue
        best = rank if best is None else min(best, rank)
    return best


def _language_text(language: str, fa: str, en: str) -> str:
    return en if language == "en" else fa


def _display_name(path_value: str | Path) -> str:
    path = Path(path_value)
    name = path.name
    return name or str(path)


def _format_paths(
    results: list[dict],
    language: str,
    heading_fa: str,
    heading_en: str,
    *,
    show_extra: bool = True,
) -> str:
    if not results:
        _remember_paths([])
        return _language_text(language, "چیزی پیدا نکردم.", "I couldn't find anything matching that.")
    _remember_paths([item["path"] for item in results])
    lines = [_language_text(language, heading_fa, heading_en)]
    for index, item in enumerate(results, start=1):
        extra = item.get("extra") if show_extra else None
        suffix = f" — {extra}" if extra else ""
        lines.append(f"{index}. {_display_name(item['path'])}{suffix}")
    return "\n".join(lines)


def path_exists(
    name: str,
    root: str = "home",
    kind: str = "any",
    language: str = "fa",
) -> str:
    """Check an exact immediate child name inside a known directory.

    This is deliberately not Spotlight/search. Existence questions such as
    "is Telegram in Downloads?" should be answered by the actual directory,
    not by fuzzy indexing or file contents.
    """
    directory = resolve_root(root)
    wanted = name.strip().strip("`\"' ").rstrip(".،؟!")
    if not wanted:
        _remember_paths([])
        return _language_text(language, "اسم فایل یا پوشه مشخص نیست.", "The file or folder name isn't clear.")

    aliases = SEARCH_QUERY_ALIASES.get(wanted.casefold(), ())
    wanted_names = [wanted, *aliases]
    wanted_folded = {value.casefold() for value in wanted_names}
    kind = (kind or "any").strip().lower()

    match: Path | None = None
    try:
        for child in directory.iterdir():
            if child.name.startswith(".") or is_excluded(child):
                continue
            if child.name.casefold() not in wanted_folded:
                continue
            try:
                if kind == "file" and not child.is_file():
                    continue
                if kind == "folder" and not child.is_dir():
                    continue
            except OSError:
                continue
            match = child.resolve()
            break
    except (PermissionError, OSError) as exc:
        _remember_paths([])
        return _language_text(language, f"نتونستم این مسیر رو بررسی کنم: {exc}", f"I couldn't check that location: {exc}")

    root_name = directory.name or "Home"
    if match is None:
        _remember_paths([], listed_directory=directory)
        if language == "en":
            return f"No. I couldn't find “{wanted}” directly inside {root_name}."
        return f"نه، «{wanted}» رو مستقیم داخل {root_name} پیدا نکردم."

    _remember_paths([match], listed_directory=directory)
    if language == "en":
        return f"Yes. “{match.name}” exists inside {root_name}."
    return f"آره، «{match.name}» داخل {root_name} وجود داره."


IMAGE_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".jpe", ".webp", ".gif", ".bmp",
    ".tif", ".tiff", ".heic", ".heif", ".avif", ".svg",
    ".jfif", ".jif", ".jp2", ".j2k", ".ico", ".icns",
    ".raw", ".dng", ".cr2", ".nef", ".arw",
}


def _directory_entries(directory: Path, kind: str, types: str = "", include_hidden: bool = False) -> list[Path]:
    """One matching policy for directory listing and counting (never recursive)."""
    from search import taxonomy

    selected_types = taxonomy.resolve(types) if types.strip() else []
    entries: list[Path] = []
    for child in directory.iterdir():
        if (child.name.startswith(".") and not include_hidden) or child.is_symlink():
            continue
        try:
            is_file = child.is_file()
            is_dir = child.is_dir()
            match = (
                (kind == "image" and is_file and child.suffix.lower() in IMAGE_EXTENSIONS)
                or (kind == "file" and is_file)
                or (kind == "folder" and is_dir)
                or (kind in {"all", "breakdown"} and (is_file or is_dir))
            )
            if match and selected_types:
                match = is_file and taxonomy.matches(child, selected_types)
            if match:
                entries.append(child)
        except OSError:
            raise
    return sorted(entries, key=lambda p: (0 if p.is_dir() else 1, p.name.casefold(), p.name))


def count_directory_items(
    path: str,
    kind: str = "image",
    language: str = "fa",
    types: str = "",
    include_hidden: bool = False,
) -> str:
    """Count immediate visible children using the same rules as list_directory."""
    directory = resolve_read_path(path)
    if not directory.exists():
        return _language_text(language, "این پوشه وجود نداره.", "That folder doesn't exist.")
    if not directory.is_dir():
        return _language_text(language, "این مسیر پوشه نیست.", "That path isn't a folder.")
    normalized_kind = (kind or "image").strip().lower()
    if normalized_kind not in {"image", "file", "folder", "all", "breakdown"}:
        raise ValueError("kind must be image, file, folder, all or breakdown")
    try:
        matches = _directory_entries(directory, normalized_kind, types, include_hidden)
    except (PermissionError, OSError) as exc:
        return _language_text(language, f"نتونستم این پوشه رو بخونم: {exc}", f"I couldn't read that folder: {exc}")

    _remember_paths(matches, listed_directory=directory)
    if normalized_kind == "breakdown":
        files = sum(item.is_file() for item in matches)
        folders = sum(item.is_dir() for item in matches)
        return (_language_text(language,
                f"در پوشه «{directory.name or 'Home'}»: {files} فایل، {folders} پوشه؛ مجموع {len(matches)} مورد.",
                f"In {directory.name or 'Home'}: {files} files, {folders} folders; {len(matches)} items total."))

    from search import taxonomy
    requested_types = taxonomy.resolve(types) if types.strip() else []
    singular = {"image": "عکس", "file": "فایل", "folder": "پوشه", "all": "مورد"}[normalized_kind]
    if requested_types:
        singular = " و ".join(item.fa for item in requested_types)
    if language == "en":
        noun = {"image": "images", "file": "files", "folder": "folders", "all": "items"}[normalized_kind]
        heading = f"{len(matches)} {' / '.join(item.en for item in requested_types) if requested_types else noun} found in {directory.name or 'Home'}."
    else:
        heading = f"{len(matches)} {singular} در پوشه «{directory.name or 'Home'}» پیدا شد."
    # Counting is a distinct operation: report the verified total only.
    # Listing matching names here used to make a count request behave like a
    # listing request and caused unnecessary, sometimes misleading output.
    return heading


def list_directory_page(
    path: str = "", root: str = "home", limit: int = 100, language: str = "fa",
    kind: str = "all", types: str = "", offset: int = 0, include_hidden: bool = False,
    expected_snapshot: str = "",
):
    """Structured page of immediate children; no embedding or content reading."""
    from tools.result import ToolResult
    from search import taxonomy

    directory = resolve_read_path(path) if path.strip() else resolve_root(root)
    def failure(fa, en, code):
        _remember_paths([])
        return ToolResult(text=_language_text(language, fa, en), ok=False, error=code)
    if not directory.exists():
        return failure("این پوشه وجود نداره.", "That folder doesn't exist.", "path")
    if not directory.is_dir():
        return failure("این مسیر پوشه نیست.", "That path isn't a folder.", "path")
    normalized_kind = (kind or "all").strip().lower()
    if normalized_kind not in {"image", "file", "folder", "all"}:
        raise ValueError("kind must be image, file, folder or all")
    offset = int(offset)
    if offset < 0:
        raise ValueError("offset must be nonnegative")
    try:
        matches = _directory_entries(directory, normalized_kind, types, include_hidden)
        total = len(matches)
        snapshot = hashlib.sha256(repr([str(p) for p in matches]).encode("utf-8", errors="surrogateescape")).hexdigest()
        if expected_snapshot and snapshot != expected_snapshot:
            return failure("محتویات پوشه تغییر کرده؛ فهرست را از ابتدا درخواست کن.", "The directory listing changed; request the listing again from the beginning.", "invalid")
        shown = matches[offset:offset + max(1, min(int(limit), 200))]
        items = []
        for child in shown:
            stat = child.stat()
            is_dir = child.is_dir()
            items.append({"path": str(child), "name": child.name, "folder": str(directory),
                          "kind": "folder" if is_dir else taxonomy.kind_of(child),
                          "size": 0 if is_dir else stat.st_size,
                          "mtime": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds")})
    except OSError:
        return failure("نتونستم این پوشه رو کامل بخونم.", "I couldn't read this directory completely.", "path")
    _remember_paths(shown, listed_directory=directory)
    end = offset + len(shown)
    start = offset + 1 if shown else 0
    has_more = end < total and bool(shown)
    heading = _language_text(language,
        f"محتویات {directory} ({total:,} مورد؛ نمایش {start}–{end if shown else 0}):",
        f"Contents of {directory} ({total:,} items; showing {start}–{end if shown else 0}):")
    if not shown:
        heading += "\n" + _language_text(language, "مورد دیگری برای نمایش نیست.", "No items to display.")
    text = heading + ("\n" + "\n".join(f"{i}. {item.name}" for i, item in enumerate(shown, 1)) if shown else "")
    if has_more:
        text += "\n" + _language_text(language, f"{total - end:,} مورد باقی مانده؛ صفحه بعد را بخواه.", f"{total - end:,} remaining; ask for the next page.")
    return ToolResult(text=text, data={"items": items, "count": total, "offset": offset,
        "returned": len(items), "has_more": has_more, "next_offset": end if has_more else None,
        "scan_complete": True, "truncated": False, "denied": [], "snapshot": snapshot})


def list_directory(
    path: str = "", root: str = "home", limit: int = 100, language: str = "fa",
    kind: str = "all", types: str = "", offset: int = 0, include_hidden: bool = False,
) -> str:
    """Compatibility string API for existing callers."""
    return list_directory_page(path=path, root=root, limit=limit, language=language,
        kind=kind, types=types, offset=offset, include_hidden=include_hidden).text


def search_files(
    query: str = "",
    root: str = "computer",
    extension: str = "",
    kind: str = "any",
    modified_within_days: int | None = None,
    limit: int = SEARCH_DEFAULT_LIMIT,
    language: str = "fa",
) -> str:
    root_path = resolve_root(root)
    limit = max(1, min(int(limit), 50))
    extension = extension.strip().lower()
    if extension and not extension.startswith("."):
        extension = "." + extension
    kind = kind.strip().lower()

    variants = _query_variants(query)
    candidates: list[Path] = []
    seen: set[str] = set()

    if variants:
        for variant in variants:
            for path in spotlight_filename_search(variant, root_path, limit=limit * 4):
                key = str(path)
                if key not in seen:
                    seen.add(key)
                    candidates.append(path)

        walked = 0
        walk_roots = [root_path]
        if str(root_path) == "/":
            # Spotlight searches the whole indexed Mac. This fallback deliberately
            # walks the useful user-visible roots instead of recursively crawling
            # /System and other protected macOS internals.
            walk_roots = [HOME, Path("/Applications"), Path("/Volumes")]
        stop_walk = False
        for _walk_root in walk_roots:
            if not _walk_root.exists():
                continue
            for current, dirs, files in os.walk(_walk_root):
                current_path = Path(current)
                dirs[:] = [d for d in dirs if not d.startswith(".") and not is_excluded(current_path / d)]
                for name in list(dirs) + files:
                    path = current_path / name
                    walked += 1
                    if _name_match_rank(name, variants) is not None:
                        key = str(path)
                        if key not in seen:
                            seen.add(key)
                            candidates.append(path)
                    if len(candidates) >= limit * 6 or walked >= 30000:
                        stop_walk = True
                        break
                if stop_walk:
                    break
            if stop_walk:
                break
    else:
        if kind == "folder":
            walked = 0
            for current, dirs, _files in os.walk(root_path):
                current_path = Path(current)
                dirs[:] = [d for d in dirs if not d.startswith(".") and not is_excluded(current_path / d)]
                for name in dirs:
                    candidates.append(current_path / name)
                    walked += 1
                    if walked >= 4000:
                        break
                if walked >= 4000:
                    break
        else:
            candidates.extend(iter_files(root_path, searchable_only=False, max_files=6000))

    cutoff = None
    if modified_within_days is not None:
        cutoff = time.time() - max(0, int(modified_within_days)) * 86400

    results: list[dict] = []
    for path in candidates:
        try:
            if is_excluded(path):
                continue
            if kind == "file" and not path.is_file():
                continue
            if kind == "folder" and not path.is_dir():
                continue
            if extension and (not path.is_file() or path.suffix.lower() != extension):
                continue
            stat = path.stat()
            if cutoff is not None and stat.st_mtime < cutoff:
                continue
            rank = _name_match_rank(path.name, variants) if variants else 2
            if variants and rank is None:
                continue
            results.append({
                "path": str(path),
                "name_hit": True,
                "rank": rank,
                "mtime": stat.st_mtime,
                "extra": f"modified {datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M')}",
            })
        except OSError:
            continue

    results.sort(key=lambda item: (item.get("rank", 2), -item["mtime"]))   # best name match first, then newest
    # Normal find/list requests should speak and display names, not /Users paths
    # or modification timestamps. Full paths remain in private runtime context.
    return _format_paths(
        results[:limit],
        language,
        "این‌ها رو پیدا کردم:",
        "I found these:",
        show_extra=False,
    )


def search_contents(
    query: str,
    root: str = "computer",
    limit: int = SEARCH_DEFAULT_LIMIT,
    case_sensitive: bool = False,
    language: str = "fa",
) -> str:
    root_path = resolve_root(root)
    results = search_text_content(query, root_path, limit=max(1, min(int(limit), 40)), case_sensitive=case_sensitive)
    if not results:
        _remember_paths([])
        return _language_text(language, "داخل فایل‌ها چیزی پیدا نکردم.", "I couldn't find that inside your files.")
    _remember_paths([item["path"] for item in results])
    heading = _language_text(language, "این تطابق‌ها رو پیدا کردم:", "I found these matches:")
    lines = [heading]
    for index, item in enumerate(results, start=1):
        line_part = f"، خط {item['line']}" if item.get("line") else ""
        lines.append(f"{index}. {_display_name(item['path'])}{line_part}\n   {item.get('snippet', '')}")
    return "\n".join(lines)


async def semantic_search(
    query: str,
    root: str = "computer",
    limit: int = 8,
    language: str = "fa",
) -> str:
    try:
        results = await semantic_search_impl(
            query,
            root=root,
            model=await active_search_model(),
            limit=max(1, min(int(limit), 20)),
            auto_index=SEARCH_SEMANTIC_AUTO_INDEX,
            auto_index_max_files=SEARCH_SEMANTIC_AUTO_INDEX_MAX_FILES,
        )
    except Exception as exc:
        _remember_paths([])
        return _language_text(language, f"جست‌وجوی مفهومی آماده نیست: {exc}", f"Semantic search isn't ready: {exc}")
    if not results:
        _remember_paths([])
        return _language_text(language, "نتیجه مفهومی مناسبی پیدا نکردم.", "I couldn't find a good semantic match.")
    _remember_paths([item["path"] for item in results])
    heading = _language_text(language, "از نظر مفهومی این‌ها نزدیک‌ترن:", "These are the closest semantic matches:")
    lines = [heading]
    for index, item in enumerate(results, start=1):
        lines.append(f"{index}. {_display_name(item['path'])}\n   {item['snippet']}")
    return "\n".join(lines)


async def build_search_index(
    root: str = "home",
    force: bool = False,
    max_files: int = 900,
    language: str = "fa",
) -> str:
    try:
        stats = await build_index(root=root, model=await active_search_model(), force=bool(force), max_files=max(1, min(int(max_files), 5000)))
    except Exception as exc:
        return _language_text(language, f"ساخت ایندکس انجام نشد: {exc}", f"I couldn't build the semantic index: {exc}")
    errors = stats.get("errors") or []
    notes_fa, notes_en = [], []
    if stats.get("mode") == "lexical":
        notes_fa.append("مدل embedding در دسترس نبود، فقط جست‌وجوی کلمه‌ای ساخته شد؛ بعداً با مدل ارتقا پیدا می‌کنه")
        notes_en.append("the embedding model was unavailable, so only keyword search was built; it upgrades automatically later")
    if not stats.get("scan_complete", True):
        if stats.get("scan_truncated"):
            notes_fa.append("به سقف تعداد فایل رسیدم و جدیدترین فایل‌ها رو اول ایندکس کردم؛ برای پوشش بیشتر سقف رو بالاتر ببر")
            notes_en.append("the file limit was reached, so the newest files were indexed first; raise the limit for more coverage")
        elif stats.get("denied_directories"):
            notes_fa.append("به بعضی پوشه‌ها دسترسی نداشتم و از اون‌ها رد شدم")
            notes_en.append("some folders were not accessible and were skipped")
        else:
            notes_fa.append("بعضی فایل‌ها قابل خواندن نبودن")
            notes_en.append("some files could not be read")
    error_text = f"\nWarnings: {len(errors)}" if errors else ""
    note_fa = ("\n" + "؛ ".join(notes_fa)) if notes_fa else ""
    note_en = ("\n" + "; ".join(notes_en)) if notes_en else ""
    return _language_text(
        language,
        f"ایندکس آماده شد. {stats['indexed_files']} فایل جدید/تغییرکرده، {stats['unchanged_files']} فایل بدون تغییر، {stats['chunks_written']} تکه متن.{note_fa}{error_text}",
        f"Index is ready. {stats['indexed_files']} new/changed files, {stats['unchanged_files']} unchanged files, {stats['chunks_written']} text chunks.{note_en}{error_text}",
    )


def preview_file(path: str, max_chars: int = 3500, language: str = "fa") -> str:
    file_path = resolve_read_path(path)
    if not file_path.exists():
        return _language_text(language, "این فایل وجود نداره.", "That file doesn't exist.")
    _remember_paths([file_path])
    if file_path.is_dir():
        names = sorted(child.name for child in file_path.iterdir())[:80]
        return _language_text(language, f"محتویات {file_path.name}:\n", f"Contents of {file_path.name}:\n") + "\n".join(names)
    try:
        text = extract_text(file_path, max_chars=max(300, min(int(max_chars), 12000)))
    except Exception as exc:
        return _language_text(language, f"نتونستم پیش‌نمایش بگیرم: {exc}", f"I couldn't preview it: {exc}")
    if not text.strip():
        return _language_text(language, "پیش‌نمایش متنی برای این فایل ندارم.", "I don't have a text preview for this file.")
    return f"{file_path.name}\n\n{text.strip()}"


def get_file_info(path: str, language: str = "fa") -> str:
    target = resolve_read_path(path)
    if not target.exists():
        return _language_text(language, "این مسیر وجود نداره.", "That path doesn't exist.")
    _remember_paths([target])
    stat = target.stat()
    kind = "folder" if target.is_dir() else "file"
    info = [
        f"Name: {target.name}",
        f"Type: {kind}",
        f"Size: {human_size(stat.st_size) if target.is_file() else '-'}",
        f"Modified: {datetime.fromtimestamp(stat.st_mtime).isoformat(timespec='seconds')}",
        f"Created: {datetime.fromtimestamp(stat.st_ctime).isoformat(timespec='seconds')}",
    ]
    if target.is_dir():
        try:
            count = sum(1 for _ in target.iterdir())
            info.append(f"Direct children: {count}")
        except OSError:
            pass
    return "\n".join(info)


def recent_files(root: str = "home", days: int = 7, limit: int = 20, language: str = "fa") -> str:
    root_path = resolve_root(root)
    cutoff = time.time() - max(0, int(days)) * 86400
    items: list[tuple[float, Path]] = []
    for path in iter_files(root_path, max_files=7000):
        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_mtime >= cutoff:
            items.append((stat.st_mtime, path))
    items.sort(reverse=True, key=lambda item: item[0])
    results = [{"path": str(path), "extra": datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")} for ts, path in items[:max(1, min(int(limit), 50))]]
    return _format_paths(results, language, "فایل‌های اخیر:", "Recent files:")


def largest_files(root: str = "downloads", limit: int = 20, language: str = "fa") -> str:
    root_path = resolve_root(root)
    items: list[tuple[int, Path]] = []
    for path in iter_files(root_path, max_files=12000):
        try:
            items.append((path.stat().st_size, path))
        except OSError:
            continue
    items.sort(reverse=True, key=lambda item: item[0])
    results = [{"path": str(path), "extra": human_size(size)} for size, path in items[:max(1, min(int(limit), 50))]]
    return _format_paths(results, language, "بزرگ‌ترین فایل‌ها:", "Largest files:")


def find_projects(query: str = "", root: str = "home", limit: int = 20, language: str = "fa") -> str:
    root_path = resolve_root(root)
    max_results = max(1, min(int(limit), 50))
    projects: list[dict] = []
    seen: set[str] = set()

    query_lower = query.strip().casefold()
    wants_python = any(token in query_lower for token in ("python", "پایتون", ".py"))
    wants_js = any(token in query_lower for token in ("javascript", "جاوااسکریپت", "جاوا اسکریپت", "node", "typescript"))
    wants_go = any(token in query_lower for token in ("golang", " go", "گو", "go ")) or query_lower == "go"

    for current, dirs, files in os.walk(root_path):
        current_path = Path(current)
        dirs[:] = [d for d in dirs if not d.startswith(".") and not is_excluded(current_path / d)]
        file_set = set(files)
        marker_hits = sorted(PROJECT_MARKERS.intersection(file_set | set(dirs)))
        has_python = any(name.endswith((".py", ".pyi")) for name in files) or "pyproject.toml" in file_set
        has_js = any(name.endswith((".js", ".jsx", ".ts", ".tsx")) for name in files) or "package.json" in file_set
        has_go = any(name.endswith(".go") for name in files) or "go.mod" in file_set

        is_project = bool(marker_hits or has_python or has_js or has_go)
        if not is_project:
            continue
        if wants_python and not has_python:
            continue
        if wants_js and not has_js:
            continue
        if wants_go and not has_go:
            continue
        if query_lower and not (wants_python or wants_js or wants_go):
            if query_lower not in current_path.name.casefold() and query_lower not in str(current_path).casefold():
                continue

        key = str(current_path)
        if key in seen:
            continue
        seen.add(key)
        labels = list(marker_hits[:4])
        if has_python and "Python" not in labels:
            labels.append("Python")
        if has_js and "JavaScript/TypeScript" not in labels:
            labels.append("JavaScript/TypeScript")
        if has_go and "Go" not in labels:
            labels.append("Go")
        projects.append({"path": key, "extra": ", ".join(labels[:5])})
        if marker_hits:
            dirs[:] = []
        if len(projects) >= max_results:
            break

    return _format_paths(projects, language, "پروژه‌هایی که واقعاً پیدا کردم:", "Projects I actually found:")
