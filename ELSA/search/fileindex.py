"""Fast, bounded file scanning and filtering for the whole computer.

Pure standard library (os.scandir). Directories that only hold caches, packages or
system data are skipped; the scan is capped by files and by time and says so when
it stops early. Permission-denied folders are collected so the user can be told.
"""
from __future__ import annotations

import hashlib
import heapq
import os
import random
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from search import taxonomy

SKIP_DIR_NAMES = {
    "node_modules", ".git", ".svn", ".hg", ".venv", "venv", "env", "__pycache__", ".cache", ".npm", ".cargo", ".rustup",
    ".gradle", "Pods", "DerivedData", ".Trash", ".idea", ".vscode", "site-packages", ".pnpm-store", ".next", "dist-packages",
    "CoreSimulator", ".docker", ".ollama", ".conda", ".pyenv", ".nvm",
}
OPAQUE_SUFFIXES = (".app", ".framework", ".photoslibrary", ".musiclibrary", ".tvlibrary", ".xcodeproj", ".xcworkspace", ".bundle", ".kext", ".plugin", ".lproj")
# Bounded defaults keep broad queries responsive and memory use predictable.
# Advanced users can raise these without changing code.
try:
    MAX_SCAN = max(10_000, min(int(os.getenv("ELSA_FILE_QUERY_MAX_SCAN", "250000")), 1_000_000))
except ValueError:
    MAX_SCAN = 250_000
try:
    MAX_SECONDS = max(2.0, min(float(os.getenv("ELSA_FILE_QUERY_MAX_SECONDS", "12")), 60.0))
except ValueError:
    MAX_SECONDS = 12.0


@dataclass
class FileItem:
    path: str
    name: str
    size: int
    mtime: float
    ctime: float
    kind: str

    @property
    def folder(self) -> str:
        return str(Path(self.path).parent)

    def as_dict(self) -> dict:
        return {"path": self.path, "name": self.name, "size": self.size, "kind": self.kind, "folder": self.folder,
                "mtime": datetime.fromtimestamp(self.mtime).isoformat(timespec="seconds")}


@dataclass
class FileQuery:
    roots: list[Path] = field(default_factory=list)
    types: list[taxonomy.FileType] = field(default_factory=list)
    name_contains: str = ""
    modified_after: float | None = None
    modified_before: float | None = None
    min_size: int | None = None
    max_size: int | None = None
    sort: str = "modified"            # name | size | modified | created | random
    descending: bool = True
    limit: int = 10
    count_only: bool = False
    random_count: int = 0
    recursive: bool = True
    include_hidden: bool = False
    open_after: bool = False
    offset: int = 0
    kind: str = "file"                # file | folder | all
    include_excluded: bool = False


@dataclass
class QueryResult:
    items: list[FileItem]            # the selected items (already sorted / picked)
    total: int                        # files that matched the filters
    total_size: int
    scanned: int
    truncated: bool
    denied: list[str]
    by_folder: dict[str, int]
    by_kind: dict[str, int]
    seconds: float
    offset: int = 0
    paginated: bool = False
    errors: int = 0
    snapshot: str = ""

    @property
    def scan_complete(self) -> bool:
        return not self.truncated and not self.denied and not self.errors

    @property
    def has_more(self) -> bool:
        return self.paginated and self.offset + len(self.items) < self.total

    @property
    def next_offset(self) -> int | None:
        return self.offset + len(self.items) if self.has_more and self.items and self.scan_complete else None


def external_volumes() -> list[Path]:
    base = Path("/Volumes")
    try:
        return [p for p in base.iterdir() if p.is_dir() and not p.is_symlink()] if sys.platform == "darwin" and base.exists() else []
    except OSError:
        return []


def _skip_dir(name: str, parent_is_home: bool) -> bool:
    if name in SKIP_DIR_NAMES or name.endswith(OPAQUE_SUFFIXES):
        return True
    return parent_is_home and name == "Library"


def iter_files(roots: list[Path], *, recursive: bool, include_hidden: bool, deadline: float, counters: dict, denied: list[str], include_dirs: bool = False, include_excluded: bool = False):
    home = Path.home()
    stack = [Path(r).resolve() for r in roots]
    visited: set[Path] = set()
    while stack:
        folder = stack.pop()
        if folder in visited:
            continue
        visited.add(folder)
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if counters.get("entries", 0) >= MAX_SCAN or time.monotonic() > deadline:
                        counters["truncated"] = True
                        return
                    counters["entries"] = counters.get("entries", 0) + 1
                    name = entry.name
                    if name.startswith(".") and not include_hidden:
                        continue
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if recursive and (include_excluded or not _skip_dir(name, folder == home)):
                                stack.append(Path(entry.path))
                            if include_dirs:
                                yield entry
                            continue
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        counters["scanned"] += 1
                        yield entry
                    except OSError:
                        counters["errors"] = counters.get("errors", 0) + 1
        except PermissionError:
            denied.append(str(folder))
        except OSError:
            counters["errors"] = counters.get("errors", 0) + 1


def _matches(entry, stat, q: FileQuery) -> bool:
    if q.types and not taxonomy.matches(entry.name, q.types):
        return False
    if q.name_contains and q.name_contains.casefold() not in entry.name.casefold():
        return False
    if q.modified_after is not None and stat.st_mtime < q.modified_after:
        return False
    if q.modified_before is not None and stat.st_mtime >= q.modified_before:
        return False
    if q.min_size is not None and stat.st_size < q.min_size:
        return False
    if q.max_size is not None and stat.st_size > q.max_size:
        return False
    return True


class _ReverseKey:
    """Heap wrapper that reverses comparison for ascending top-N selection."""
    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value

    def __lt__(self, other):
        return self.value > other.value


def run_query(q: FileQuery, *, rng: random.Random | None = None) -> QueryResult:
    started = time.monotonic()
    counters = {"scanned": 0, "truncated": False, "errors": 0, "entries": 0}
    denied: list[str] = []
    by_folder: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    total_size = 0
    matched_count = 0
    snapshot_sum = 0
    roots = [str(Path(r).resolve()) for r in q.roots]
    limit = max(1, min(int(q.limit or 10), 200))
    offset = int(q.offset)
    if not 0 <= offset <= MAX_SCAN:
        raise ValueError(f"offset must be between 0 and {MAX_SCAN}")
    if q.kind not in {"file", "folder", "all"}:
        raise ValueError("kind must be file, folder or all")
    random_mode = q.random_count > 0 or q.sort == "random"
    if offset and (random_mode or q.count_only):
        raise ValueError("offset applies only to ordered listings")
    window = min(MAX_SCAN, offset + limit)
    sample_size = max(1, min(int(q.random_count or limit), 50)) if random_mode else 0
    chooser = rng or random.SystemRandom()
    sample: list[FileItem] = []
    heap: list[tuple[object, int, FileItem, object]] = []
    sequence = 0

    sort_key = {
        "name": lambda item: item.name.casefold(),
        "size": lambda item: item.size,
        "modified": lambda item: item.mtime,
        "created": lambda item: item.ctime,
    }.get(q.sort, lambda item: item.mtime)

    primary_sort = sort_key
    # Stable tie-breaker, independent of filesystem traversal order.
    sort_key = lambda item: (primary_sort(item), item.path.casefold(), item.path)

    for entry in iter_files(q.roots, recursive=q.recursive, include_hidden=q.include_hidden,
                            deadline=started + MAX_SECONDS, counters=counters, denied=denied,
                            include_dirs=q.kind != "file", include_excluded=q.include_excluded):
        try:
            stat = entry.stat(follow_symlinks=False)
            is_dir = entry.is_dir(follow_symlinks=False)
        except OSError:
            counters["errors"] += 1
            continue
        if (q.kind == "folder" and not is_dir) or (is_dir and q.types):
            continue
        if not _matches(entry, stat, q):
            continue

        item = FileItem(
            entry.path, entry.name, 0 if is_dir else stat.st_size, stat.st_mtime,
            getattr(stat, "st_birthtime", stat.st_ctime), "folder" if is_dir else taxonomy.kind_of(entry.name),
        )
        matched_count += 1
        if not (q.count_only or random_mode):
            # Order-independent fingerprint of all matching paths and ordering keys.
            payload = repr((item.path, sort_key(item))).encode("utf-8", errors="surrogateescape")
            snapshot_sum = (snapshot_sum + int.from_bytes(hashlib.sha256(payload).digest(), "big")) % (1 << 256)
        total_size += item.size
        by_kind[item.kind] = by_kind.get(item.kind, 0) + 1

        root = next((root for root in roots if entry.path == root or entry.path.startswith(root.rstrip(os.sep) + os.sep)),
                    roots[0] if roots else "")
        try:
            relative = Path(entry.path).relative_to(root)
            key = relative.parts[0] if len(relative.parts) > 1 else "."
        except (ValueError, TypeError):
            key = "."
        by_folder[key] = by_folder.get(key, 0) + 1

        if q.count_only:
            continue
        if random_mode:
            if len(sample) < sample_size:
                sample.append(item)
            else:
                replacement = chooser.randrange(matched_count)
                if replacement < sample_size:
                    sample[replacement] = item
            continue

        original_key = sort_key(item)
        heap_key = original_key if q.descending else _ReverseKey(original_key)
        entry_tuple = (heap_key, sequence, item, original_key)
        sequence += 1
        if len(heap) < window:
            heapq.heappush(heap, entry_tuple)
        elif heap_key > heap[0][0]:
            heapq.heapreplace(heap, entry_tuple)

    if q.count_only:
        chosen: list[FileItem] = []
    elif random_mode:
        chosen = sample
    else:
        chosen = [row[2] for row in heap]
        chosen.sort(key=sort_key, reverse=q.descending)
        chosen = chosen[offset:offset + limit]

    return QueryResult(
        chosen, matched_count, total_size, counters["scanned"], counters["truncated"],
        sorted(set(denied)),
        dict(sorted(by_folder.items(), key=lambda kv: kv[1], reverse=True)[:6]),
        dict(sorted(by_kind.items(), key=lambda kv: kv[1], reverse=True)),
        time.monotonic() - started,
        offset=offset, paginated=not (q.count_only or random_mode), errors=counters["errors"],
        snapshot=f"{matched_count}:{snapshot_sum:064x}" if not (q.count_only or random_mode) else "",
    )


def human_size(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


_UNITS = {"b": 1, "kb": 1024, "k": 1024, "mb": 1024**2, "m": 1024**2, "gb": 1024**3, "g": 1024**3, "tb": 1024**4}


def parse_size(value: str | int | float | None) -> int | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    match = re.fullmatch(r"\s*([\d.]+)\s*([a-zA-Z]*)\s*", str(value))
    if not match:
        return None
    return int(float(match.group(1)) * _UNITS.get(match.group(2).lower() or "b", 1))
