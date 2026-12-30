from __future__ import annotations

import asyncio
import heapq
import json
import os
import sqlite3
import time
import uuid
from pathlib import Path

import httpx
import numpy as np

from config import BASE_DIR, OLLAMA_URL, SEARCH_SEMANTIC_REFRESH_HOURS
from search.common import (
    EXCLUDED_DIR_NAMES, HOME, SEARCHABLE_EXTENSIONS, is_dependency_dir, is_excluded,
    path_in_dependency_dir, resolve_root,
)
from search.documents import extract_text
from search.pdf_ocr import enabled as pdf_ocr_enabled
from search.fileindex import OPAQUE_SUFFIXES as OPAQUE_SUFFIXES_TUPLE, _skip_dir
from search.textnorm import fts_match_query, normalize

DB_PATH = BASE_DIR / "data" / "search_index.db"

# Bump when what gets embedded changes (prefixes, file-name headers, chunking).
# Files indexed under an older schema are re-embedded on the next index run.
SCHEMA_VERSION = 2
PDF_OCR_SCHEMA_VERSION = 3  # only PDFs need migration when OCR is enabled
LEGACY_MODEL = "nomic-embed-text"      # what rows without a model column were built with
LEXICAL_MODEL = "lexical"              # rows indexed for keyword search only (no embeddings)
SCAN_CAP = 80_000                      # directory entries inspected per scan (cheap; no reading)
# Machine-written noise. Great for grep (search_contents), useless for "find my document".
INDEX_SKIP_SUFFIXES = {".log", ".jsonl"}
# What people mean by "my files": these are indexed before code and config.
_DOCUMENT_FIRST = {".pdf", ".docx", ".xlsx", ".pptx", ".rtf", ".txt", ".md", ".markdown", ".rst", ".csv"}


def _index_priority(path: Path) -> int:
    return 0 if path.suffix.lower() in _DOCUMENT_FIRST else 1


def _excluded_by_policy(path_value: str, scopes: list[Path]) -> bool:
    """True for files the index must never hold (app data, logs, excluded folders).

    Only the part of the path BELOW the scan root is judged: a root that happens to
    live under /private/var (macOS temp folders) or inside a folder named "build" is
    the user's choice, and its own files are not "excluded" because of where it sits.
    Used to clean records an older version already indexed."""
    path = Path(path_value)
    if path.suffix.lower() in INDEX_SKIP_SUFFIXES:
        return True
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError):
        resolved = path
    scope = next((Path(item).resolve() for item in scopes if _path_is_within(path_value, item)), None)
    try:
        below = resolved.relative_to(scope).parts[:-1] if scope else resolved.parts[:-1]
    except ValueError:
        below = resolved.parts[:-1]
    cursor = scope if scope else Path(resolved.anchor)
    for part in below:
        if part in EXCLUDED_DIR_NAMES or part.endswith(OPAQUE_SUFFIXES_TUPLE) or is_dependency_dir(cursor, part):
            return True
        cursor = cursor / part
    library = HOME / "Library"
    return _path_is_within(path_value, library) and not any(_path_is_within(str(item), library) for item in scopes)


_FTS_OK: dict[str, bool] = {}
_FTS_CHECKED: set[str] = set()


def _norm_model(name: str | None) -> str:
    value = (name or "").strip().lower()
    return value[:-7] if value.endswith(":latest") else value


def _doc_prefix(model: str) -> str:
    m = _norm_model(model)
    if "nomic" in m:
        return "search_document: "
    if "e5" in m:
        return "passage: "
    return ""


def _query_prefix(model: str) -> str:
    m = _norm_model(model)
    if "nomic" in m:
        return "search_query: "
    if "e5" in m:
        return "query: "
    if "mxbai" in m:
        return "Represent this sentence for searching relevant passages: "
    return ""


def _context_header(path: Path) -> str:
    """File name + folder help a chunk find the right file ("the invoice from March")."""
    stem = path.stem.replace("_", " ").replace("-", " ").strip()
    folder = path.parent.name
    return f"{stem} ({folder})\n" if folder else f"{stem}\n"


def _add_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def _ensure_fts(conn: sqlite3.Connection) -> bool:
    """Keyword (BM25) index over the same chunks. Falls back cleanly if FTS5 is missing."""
    key = str(DB_PATH)
    if key in _FTS_OK and _FTS_OK[key] is False:
        return False
    try:
        conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS semantic_chunks_fts USING fts5("
            "text, name, tokenize='unicode61 remove_diacritics 2')"
        )
    except sqlite3.OperationalError:
        _FTS_OK[key] = False
        return False
    _FTS_OK[key] = True
    if key not in _FTS_CHECKED:
        _FTS_CHECKED.add(key)
        total = conn.execute("SELECT COUNT(*) FROM semantic_chunks").fetchone()[0]
        indexed = conn.execute("SELECT COUNT(*) FROM semantic_chunks_fts").fetchone()[0]
        if total != indexed:
            _rebuild_fts(conn)
    return True


def _fts_rows(rows) -> list[tuple]:
    out = []
    for chunk_id, path, text in rows:
        p = Path(path)
        out.append((int(chunk_id), normalize(text), normalize(f"{p.stem} {p.parent.name}")))
    return out


def _rebuild_fts(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM semantic_chunks_fts")
    cursor = conn.execute("SELECT id, path, text FROM semantic_chunks")
    while True:
        batch = cursor.fetchmany(2000)
        if not batch:
            break
        conn.executemany(
            "INSERT INTO semantic_chunks_fts(rowid, text, name) VALUES (?,?,?)", _fts_rows(batch)
        )
    conn.commit()


def _resync_fts(conn: sqlite3.Connection) -> None:
    """Self-heal: if the keyword index and the chunk table disagree, rebuild the keyword index."""
    if not _FTS_OK.get(str(DB_PATH)):
        return
    total = conn.execute("SELECT COUNT(*) FROM semantic_chunks").fetchone()[0]
    indexed = conn.execute("SELECT COUNT(*) FROM semantic_chunks_fts").fetchone()[0]
    if total != indexed:
        _rebuild_fts(conn)


def _fts_forget(conn: sqlite3.Connection, paths) -> None:
    """Drop keyword rows for these files. Must run BEFORE their chunks are deleted."""
    if not _FTS_OK.get(str(DB_PATH)):
        return
    conn.executemany(
        "DELETE FROM semantic_chunks_fts WHERE rowid IN (SELECT id FROM semantic_chunks WHERE path = ?)",
        ((item,) for item in paths),
    )


def _fts_add(conn: sqlite3.Connection, paths) -> None:
    if not _FTS_OK.get(str(DB_PATH)):
        return
    paths = list(paths)
    for offset in range(0, len(paths), 200):
        part = paths[offset:offset + 200]
        marks = ",".join("?" for _ in part)
        rows = conn.execute(f"SELECT id, path, text FROM semantic_chunks WHERE path IN ({marks})", part).fetchall()
        conn.executemany(
            "INSERT INTO semantic_chunks_fts(rowid, text, name) VALUES (?,?,?)", _fts_rows(rows)
        )


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS semantic_files (
            path TEXT PRIMARY KEY,
            root TEXT NOT NULL,
            mtime_ns INTEGER NOT NULL,
            size INTEGER NOT NULL,
            indexed_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS semantic_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT NOT NULL,
            chunk_index INTEGER NOT NULL,
            text TEXT NOT NULL,
            embedding BLOB NOT NULL,
            dim INTEGER NOT NULL,
            FOREIGN KEY(path) REFERENCES semantic_files(path) ON DELETE CASCADE
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_semantic_chunks_path ON semantic_chunks(path)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_semantic_files_root ON semantic_files(root)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS semantic_roots (
            root TEXT PRIMARY KEY,
            last_scanned_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS semantic_files_stage (
            run_id TEXT NOT NULL,
            path TEXT NOT NULL,
            root TEXT NOT NULL,
            mtime_ns INTEGER NOT NULL,
            size INTEGER NOT NULL,
            indexed_at REAL NOT NULL,
            PRIMARY KEY(run_id, path)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS semantic_chunks_stage (
            run_id TEXT NOT NULL,
            path TEXT NOT NULL,
            chunk_index INTEGER NOT NULL,
            text TEXT NOT NULL,
            embedding BLOB NOT NULL,
            dim INTEGER NOT NULL,
            PRIMARY KEY(run_id, path, chunk_index)
        )
        """
    )
    # Migrations: remember WHICH model/schema produced each file's vectors, so a
    # model change (nomic -> bge-m3) re-embeds instead of silently matching nothing.
    for table in ("semantic_files", "semantic_files_stage"):
        _add_column(conn, table, "model", "model TEXT NOT NULL DEFAULT ''")
        _add_column(conn, table, "schema_version", "schema_version INTEGER NOT NULL DEFAULT 0")
    conn.commit()
    _ensure_fts(conn)
    conn.commit()
    return conn


def _chunk_text(text: str, size: int = 1100, overlap: int = 140, max_chunks: int = 24) -> list[str]:
    text = " ".join(text.split())
    if not text:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(text) and len(chunks) < max_chunks:
        end = min(len(text), start + size)
        if end < len(text):
            split = text.rfind(" ", start + size // 2, end)
            if split > start:
                end = split
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return chunks


# Ollama keeps a model in RAM for 5 minutes by default; embeddings are rare, so give the memory back sooner.
EMBED_KEEP_ALIVE = os.getenv("OLLAMA_EMBED_KEEP_ALIVE", "60s").strip() or "60s"


class OllamaEmbedder:
    def __init__(self, model: str):
        self.model = model
        self.client = httpx.AsyncClient(timeout=120)

    async def close(self) -> None:
        await self.client.aclose()

    async def embed(self, texts: list[str]) -> list[np.ndarray]:
        if not texts:
            return []
        try:
            response = await self.client.post(
                f"{OLLAMA_URL}/api/embed",
                json={"model": self.model, "input": texts, "truncate": True, "keep_alive": EMBED_KEEP_ALIVE},
            )
            response.raise_for_status()
            data = response.json()
            vectors = data.get("embeddings")
            if vectors:
                return [np.asarray(vector, dtype=np.float32) for vector in vectors]
        except Exception:
            pass

        vectors: list[np.ndarray] = []
        for text in texts:
            response = await self.client.post(
                f"{OLLAMA_URL}/api/embeddings",
                json={"model": self.model, "prompt": text, "keep_alive": EMBED_KEEP_ALIVE},
            )
            response.raise_for_status()
            vector = response.json().get("embedding")
            if not vector:
                raise RuntimeError(f"Ollama embedding model '{self.model}' returned no embedding.")
            vectors.append(np.asarray(vector, dtype=np.float32))
        return vectors


_MODEL_CACHE: tuple[float, list[str]] = (0.0, [])
# Preference order when the configured model is not installed. bge-m3 first: it is
# multilingual (Persian included); nomic-embed-text is English-optimised.
FALLBACK_MODELS = ("bge-m3", "nomic-embed-text-v2-moe", "mxbai-embed-large", "nomic-embed-text")


async def installed_models(*, ttl: float = 60.0) -> list[str]:
    """Names of the models the local Ollama server has (empty if it is not running)."""
    global _MODEL_CACHE
    stamp, cached = _MODEL_CACHE
    if time.time() - stamp < ttl:
        return list(cached)
    names: list[str] = []
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            response = await client.get(f"{OLLAMA_URL}/api/tags")
            response.raise_for_status()
            names = [_norm_model(item.get("name")) for item in response.json().get("models", [])]
    except Exception:
        names = []
    _MODEL_CACHE = (time.time(), names)
    return list(names)


async def resolve_embedding_model(preferred: str) -> str:
    """Use the configured model if installed, else the best installed alternative."""
    want = _norm_model(preferred)
    have = await installed_models()
    if not have or want in have:
        return want or LEGACY_MODEL
    for candidate in FALLBACK_MODELS:
        if candidate in have:
            return candidate
    return want or LEGACY_MODEL


_refreshing: set[str] = set()
_refresh_tasks: set[asyncio.Task] = set()
_building_roots: set[str] = set()


def schedule_refresh(root: str, *, model: str, max_files: int, max_age_hours: float) -> bool:
    """Re-scan changed/new files in the background when the index is older than
    `max_age_hours`. Unchanged files are skipped, so it is cheap. 0 disables."""
    if max_age_hours <= 0:
        return False
    key = str(resolve_root(root))
    age = index_age_hours(root)
    if age is None or age < max_age_hours or key in _refreshing:
        return False
    _refreshing.add(key)

    async def run() -> None:
        try:
            await build_index(root=root, model=model, force=False, max_files=max_files)
        except Exception:
            pass
        finally:
            _refreshing.discard(key)

    task = asyncio.get_running_loop().create_task(run())
    _refresh_tasks.add(task)
    task.add_done_callback(_refresh_tasks.discard)
    return True


def _scan_searchable_files(root: Path, max_files: int) -> tuple[list[Path], dict]:
    """Walk a root without following symlinks and report whether it was complete.

    Candidates are collected cheaply (names + mtimes only), then ``max_files`` are
    kept: documents (PDF, Office, text, Markdown) before code/config, newest first
    within each group. App data (``~/Library``), logs and caches are never indexed. A scan is not "complete" if it
    was cut short or could not inspect something; callers never prune on an
    incomplete scan, but they may still index what was seen.
    """
    found: list[tuple[int, float, Path]] = []
    denied: list[str] = []
    errors: list[str] = []
    capped = False
    # A full-computer request deliberately scans user-visible roots only; it
    # must not recurse through protected macOS internals such as /System or /dev.
    scope_roots = [HOME, Path("/Volumes")] if root == Path("/") else [root]
    stack = list(reversed(scope_roots))
    inspected = 0

    while stack and not capped:
        folder = stack.pop()
        try:
            with os.scandir(folder) as iterator:
                entries = sorted(iterator, key=lambda item: item.name.casefold(), reverse=True)
        except PermissionError:
            denied.append(str(folder))
            continue
        except OSError as exc:
            errors.append(f"{folder}: {exc}")
            continue

        for entry in entries:
            if entry.name.startswith("."):
                continue
            inspected += 1
            if inspected > SCAN_CAP:
                capped = True
                break
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    child = Path(entry.path)
                    if (entry.name not in EXCLUDED_DIR_NAMES and not is_excluded(child)
                            and not _skip_dir(entry.name, folder == HOME)
                            and not is_dependency_dir(folder, entry.name)):
                        stack.append(child)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                path = Path(entry.path)
                suffix = path.suffix.lower()
                if suffix in INDEX_SKIP_SUFFIXES:
                    continue
                if suffix not in SEARCHABLE_EXTENSIONS and path.name not in {"Dockerfile", "Makefile"}:
                    continue
                found.append((_index_priority(path), entry.stat(follow_symlinks=False).st_mtime, path))
            except PermissionError:
                denied.append(entry.path)
            except OSError as exc:
                errors.append(f"{entry.path}: {exc}")

    found.sort(key=lambda item: (item[0], -item[1]))        # documents first, newest first within each group
    truncated = capped or len(found) > max_files
    files = [path for _, _, path in found[:max_files]]
    return files, {
        "complete": not truncated and not denied and not errors,
        "truncated": truncated,
        "denied_directories": sorted(set(denied)),
        "scan_errors": errors[:20],
        "scope_roots": [str(item.resolve()) for item in scope_roots],
    }


def _path_is_within(path_value: str, root_path: Path) -> bool:
    try:
        Path(path_value).resolve().relative_to(root_path)
        return True
    except (OSError, RuntimeError, ValueError):
        return False


async def _probe_embedder(embedder) -> bool:
    try:
        vectors = await embedder.embed(["ping"])
        return bool(vectors) and vectors[0].ndim == 1 and vectors[0].size > 0 and bool(np.all(np.isfinite(vectors[0])))
    except Exception:
        return False


async def _build_index_impl(
    *,
    root: str = "home",
    model: str = "nomic-embed-text",
    force: bool = False,
    max_files: int = 900,
) -> dict:
    """Build/update an index transactionally.

    - Staged first, promoted atomically; searches never see half-written data.
    - A scan that is cut short (file limit, protected folders) still indexes the
      files it saw, newest first, but NEVER prunes anything. Only a complete scan
      removes records of deleted files.
    - One file failing to embed no longer throws away everyone else's work.
    - If the embedding service is unavailable, files are indexed for keyword
      (BM25) search only and upgraded with vectors on a later run.
    - Rows remember the model and schema that produced them; a changed model
      re-embeds instead of silently matching nothing.
    """
    root_path = resolve_root(root)
    if not root_path.exists() or not root_path.is_dir():
        raise ValueError(f"Search root isn't an accessible folder: {root_path}")
    max_files = max(1, min(int(max_files), 5000))
    root_str = str(root_path)
    paths, scan = _scan_searchable_files(root_path, max_files)
    conn = _connect()
    _resync_fts(conn)
    indexed = skipped = chunks_written = 0
    errors: list[str] = list(scan["scan_errors"])
    file_errors = 0                      # files that failed to read/embed in THIS run
    run_id = uuid.uuid4().hex
    embedder = OllamaEmbedder(model)
    scanned_paths = {str(path.resolve()) for path in paths}
    empty_paths: set[str] = set()
    staged_paths: list[str] = []
    wanted_model = _norm_model(model) or LEGACY_MODEL
    dense_ok = await _probe_embedder(embedder)
    effective_model = wanted_model if dense_ok else LEXICAL_MODEL
    doc_prefix = _doc_prefix(wanted_model)
    consecutive_failures = 0

    try:
        # Each run owns its stage rows, so a failed run is simply discarded.
        conn.execute("DELETE FROM semantic_chunks_stage WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM semantic_files_stage WHERE run_id = ?", (run_id,))
        conn.commit()

        for path in paths:
            try:
                stat = path.stat()
            except OSError as exc:
                errors.append(f"{path.name}: stat failed: {exc}")
                file_errors += 1
                continue

            resolved = str(path.resolve())
            schema_version = PDF_OCR_SCHEMA_VERSION if path.suffix.lower() == ".pdf" and pdf_ocr_enabled() else SCHEMA_VERSION
            row = conn.execute(
                "SELECT mtime_ns, size, model, schema_version FROM semantic_files WHERE path = ?",
                (resolved,),
            ).fetchone()
            if not force and row and int(row[0]) == stat.st_mtime_ns and int(row[1]) == stat.st_size:
                row_model = _norm_model(row[2]) or LEGACY_MODEL
                current = int(row[3]) == schema_version and row_model == effective_model
                keep_dense = (not dense_ok) and row_model != LEXICAL_MODEL   # never downgrade vectors
                if current or keep_dense:
                    skipped += 1
                    continue

            try:
                text = await asyncio.to_thread(extract_text, path, max_chars=180_000)
                chunks = _chunk_text(text)
                if not chunks:
                    empty_paths.add(resolved)
                    continue
            except Exception as exc:
                # A PDF/OCR read failure is not an embedding outage. Preserve
                # any last good rows and report this run as partial.
                errors.append(f"{path.name}: extraction failed: {exc}")
                file_errors += 1
                continue
            try:
                vectors: list = []
                if dense_ok:
                    header = _context_header(path)
                    inputs = [f"{doc_prefix}{header}{chunk}" for chunk in chunks]
                    for offset in range(0, len(inputs), 4):
                        vectors.extend(await embedder.embed(inputs[offset:offset + 4]))
                    if len(vectors) != len(chunks):
                        raise RuntimeError("Embedding service returned an unexpected number of vectors.")
                    for vector in vectors:
                        if vector.ndim != 1 or vector.size == 0 or not np.all(np.isfinite(vector)):
                            raise RuntimeError("Embedding service returned an invalid vector.")
                else:
                    vectors = [None] * len(chunks)
                consecutive_failures = 0
            except Exception as exc:
                errors.append(f"{path.name}: {exc}")
                file_errors += 1
                if dense_ok:
                    consecutive_failures += 1
                    if consecutive_failures >= 5:
                        # The embedding service has gone away mid-run: finish the
                        # remaining files for keyword search instead of failing.
                        dense_ok = False
                        effective_model = LEXICAL_MODEL
                continue

            file_model = effective_model if dense_ok else LEXICAL_MODEL
            conn.execute(
                "INSERT OR REPLACE INTO semantic_files_stage(run_id, path, root, mtime_ns, size, indexed_at, model, schema_version) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (run_id, resolved, root_str, stat.st_mtime_ns, stat.st_size, time.time(), file_model, schema_version),
            )
            for index, (chunk, vector) in enumerate(zip(chunks, vectors)):
                blob = b"" if vector is None else vector.astype(np.float32).tobytes()
                conn.execute(
                    "INSERT OR REPLACE INTO semantic_chunks_stage(run_id, path, chunk_index, text, embedding, dim) VALUES(?,?,?,?,?,?)",
                    (run_id, resolved, index, chunk, blob, 0 if vector is None else int(vector.size)),
                )
                chunks_written += 1
            staged_paths.append(resolved)
            indexed += 1
            conn.commit()      # small commits; stage data is invisible until promotion

        # ---- atomic promotion ----
        conn.execute("BEGIN IMMEDIATE")
        scope_roots = [Path(item) for item in scan.get("scope_roots", [root_str])]
        stale: list[str] = []
        fully_current = bool(scan["complete"]) and file_errors == 0
        if fully_current:
            # Only a COMPLETE traversal with no failures may remove records of
            # deleted files. After any trouble the old rows stay (queries already
            # skip files that no longer exist).
            existing = conn.execute("SELECT path FROM semantic_files").fetchall()
            stale = [str(row[0]) for row in existing
                     if any(_path_is_within(str(row[0]), scope) for scope in scope_roots)
                     and str(row[0]) not in scanned_paths]
        existing_all = [str(row[0]) for row in conn.execute("SELECT path FROM semantic_files")]
        just_indexed = set(staged_paths)
        policy_stale = [item for item in existing_all
                        if item not in just_indexed
                        and any(_path_is_within(item, scope) for scope in scope_roots)
                        and _excluded_by_policy(item, scope_roots)]
        stale = list(dict.fromkeys(stale + policy_stale))
        gone = list(dict.fromkeys(stale + sorted(empty_paths) + staged_paths))
        _fts_forget(conn, gone)
        if stale:
            conn.executemany("DELETE FROM semantic_chunks WHERE path = ?", ((item,) for item in stale))
            conn.executemany("DELETE FROM semantic_files WHERE path = ?", ((item,) for item in stale))
        if empty_paths:
            conn.executemany("DELETE FROM semantic_chunks WHERE path = ?", ((item,) for item in empty_paths))
            conn.executemany("DELETE FROM semantic_files WHERE path = ?", ((item,) for item in empty_paths))

        staged = conn.execute(
            "SELECT path, root, mtime_ns, size, indexed_at, model, schema_version FROM semantic_files_stage WHERE run_id = ?",
            (run_id,),
        ).fetchall()
        for staged_path, staged_root, mtime_ns, size, indexed_at, file_model, schema_version in staged:
            conn.execute("DELETE FROM semantic_chunks WHERE path = ?", (staged_path,))
            conn.execute(
                "INSERT OR REPLACE INTO semantic_files(path, root, mtime_ns, size, indexed_at, model, schema_version) VALUES(?,?,?,?,?,?,?)",
                (staged_path, staged_root, mtime_ns, size, indexed_at, file_model, schema_version),
            )
        conn.execute(
            "INSERT INTO semantic_chunks(path, chunk_index, text, embedding, dim) "
            "SELECT path, chunk_index, text, embedding, dim FROM semantic_chunks_stage WHERE run_id = ?",
            (run_id,),
        )
        _fts_add(conn, [row[0] for row in staged])
        conn.execute("DELETE FROM semantic_chunks_stage WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM semantic_files_stage WHERE run_id = ?", (run_id,))
        if fully_current:
            conn.execute(
                "INSERT OR REPLACE INTO semantic_roots(root, last_scanned_at) VALUES(?,?)",
                (root_str, time.time()),
            )
        elif indexed or skipped:
            # A partial scan still refreshes the clock, so auto-refresh does not
            # re-run on every question; the missing part is reported as partial.
            conn.execute(
                "INSERT OR REPLACE INTO semantic_roots(root, last_scanned_at) VALUES(?,?)",
                (root_str, time.time()),
            )
        conn.commit()

        return {
            "root": root_str,
            "indexed_files": indexed,
            "unchanged_files": skipped,
            "chunks_written": chunks_written,
            "empty_files": len(empty_paths),
            "errors": errors[:8],
            "scan_complete": fully_current,
            "scan_truncated": bool(scan["truncated"]),
            "denied_directories": scan["denied_directories"][:8],
            "rebuild_committed": bool(indexed or stale or empty_paths),
            "partial": not fully_current,
            "mode": "hybrid" if effective_model != LEXICAL_MODEL else "lexical",
            "model": effective_model,
        }
    except BaseException:
        try:
            conn.rollback()
            conn.execute("DELETE FROM semantic_chunks_stage WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM semantic_files_stage WHERE run_id = ?", (run_id,))
            conn.commit()
        except sqlite3.Error:
            pass
        raise
    finally:
        await embedder.close()
        conn.close()


def _roots_overlap(first: str | Path, second: str | Path) -> bool:
    a, b = Path(first).resolve(), Path(second).resolve()
    try:
        a.relative_to(b)
        return True
    except ValueError:
        pass
    try:
        b.relative_to(a)
        return True
    except ValueError:
        return False


async def build_index(
    *,
    root: str = "home",
    model: str = "nomic-embed-text",
    force: bool = False,
    max_files: int = 900,
) -> dict:
    """Serialize index jobs whose roots overlap, preventing stale concurrent swaps."""
    root_path = resolve_root(root)
    key = str(root_path)
    if any(_roots_overlap(key, active) for active in _building_roots):
        raise RuntimeError("An index operation is already running for this folder or an overlapping folder.")
    _building_roots.add(key)
    try:
        return await _build_index_impl(
            root=root, model=model, force=force, max_files=max_files
        )
    finally:
        _building_roots.discard(key)


def _prefix_of(root_str: str) -> str:
    return root_str.rstrip(os.sep) + os.sep


def _count_files(root_str: str) -> int:
    prefix = _prefix_of(root_str)
    conn = _connect()
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM semantic_files WHERE path = ? OR substr(path,1,?) = ?",
            (root_str, len(prefix), prefix),
        ).fetchone()[0]
    finally:
        conn.close()


def _lexical_candidates(conn: sqlite3.Connection, match: str, root_str: str, limit: int = 80) -> list[int]:
    """Chunk ids ranked by BM25 (file name counts double). Empty if FTS5 is unavailable."""
    if not match or not _FTS_OK.get(str(DB_PATH)):
        return []
    prefix = _prefix_of(root_str)
    try:
        rows = conn.execute(
            "SELECT c.id FROM semantic_chunks_fts JOIN semantic_chunks c ON c.id = semantic_chunks_fts.rowid "
            "WHERE semantic_chunks_fts MATCH ? AND (c.path = ? OR substr(c.path,1,?) = ?) "
            "ORDER BY bm25(semantic_chunks_fts, 1.0, 2.0) LIMIT ?",
            (match, root_str, len(prefix), prefix, limit),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    return [int(row[0]) for row in rows]


def _dense_candidates(
    conn: sqlite3.Connection, root_str: str, model: str, query_vectors: list, limit: int = 80,
) -> list[tuple[int, float]]:
    """(chunk id, cosine) for the best chunks, scored in vectorised batches (bounded RAM)."""
    want = _norm_model(model) or LEGACY_MODEL
    queries = []
    for vector in query_vectors:
        norm = float(np.linalg.norm(vector)) or 1.0
        queries.append(np.asarray(vector, dtype=np.float32) / norm)
    if not queries:
        return []
    dim = int(queries[0].size)
    query_matrix = np.vstack(queries).astype(np.float64)
    prefix = _prefix_of(root_str)
    cursor = conn.execute(
        "SELECT c.id, c.embedding, c.dim, f.model FROM semantic_chunks c JOIN semantic_files f ON f.path = c.path "
        "WHERE (f.path = ? OR substr(f.path,1,?) = ?) AND c.dim = ?",
        (root_str, len(prefix), prefix, dim),
    )
    heap: list[tuple[float, int]] = []
    while True:
        batch = cursor.fetchmany(2048)
        if not batch:
            break
        ids, vectors = [], []
        for chunk_id, blob, d, file_model in batch:
            if (_norm_model(file_model) or LEGACY_MODEL) != want or len(blob) != int(d) * 4:
                continue
            ids.append(int(chunk_id))
            vectors.append(np.frombuffer(blob, dtype=np.float32))
        if not vectors:
            continue
        # float64 + errstate: numpy's float32 matmul on some macOS BLAS builds emits
        # spurious "divide by zero / overflow" warnings; this path is warning-free
        # and any invalid value is forced to the worst score, never into the ranking.
        matrix = np.vstack(vectors).astype(np.float64)
        norms = np.linalg.norm(matrix, axis=1)
        norms[norms == 0] = 1.0
        with np.errstate(all="ignore"):
            scores = ((matrix / norms[:, None]) @ query_matrix.T).max(axis=1)
        scores = np.nan_to_num(scores, nan=-1.0, posinf=-1.0, neginf=-1.0)
        for index in np.argsort(-scores)[:limit]:
            item = (float(scores[index]), ids[int(index)])
            if len(heap) < limit:
                heapq.heappush(heap, item)
            elif item[0] > heap[0][0]:
                heapq.heapreplace(heap, item)
    return [(chunk_id, score) for score, chunk_id in sorted(heap, reverse=True)]


RRF_K = 60


def _rrf(ranked_lists: list[tuple[float, list[int]]]) -> dict[int, float]:
    """Reciprocal Rank Fusion: model-agnostic, needs no score thresholds."""
    fused: dict[int, float] = {}
    for weight, ids in ranked_lists:
        for rank, chunk_id in enumerate(ids, start=1):
            fused[chunk_id] = fused.get(chunk_id, 0.0) + weight / (RRF_K + rank)
    return fused


async def active_search_model() -> str:
    """The configured search model, or the best installed alternative (e.g. when
    bge-m3 has not been pulled yet). Use for every build and every query."""
    from config import SEARCH_SEMANTIC_MODEL
    return await resolve_embedding_model(SEARCH_SEMANTIC_MODEL)


def start_background_index(root: str, *, model: str, max_files: int) -> bool:
    """Build the index for a root that has none, without making the user wait."""
    try:
        key = str(resolve_root(root))
    except Exception:
        return False
    if key in _refreshing or any(_roots_overlap(key, active) for active in _building_roots):
        return False
    _refreshing.add(key)

    async def run() -> None:
        try:
            await build_index(root=root, model=model, force=False, max_files=max_files)
        except Exception:
            pass
        finally:
            _refreshing.discard(key)

    try:
        task = asyncio.get_running_loop().create_task(run())
    except RuntimeError:
        _refreshing.discard(key)
        return False
    _refresh_tasks.add(task)
    task.add_done_callback(_refresh_tasks.discard)
    return True


async def hybrid_retrieve(
    query: str,
    *,
    root: str = "home",
    model: str = "nomic-embed-text",
    top_k: int = 12,
    per_file: int = 2,
    extra_queries: tuple | list = (),
    keywords: tuple | list = (),
    auto_index: bool = True,
    auto_index_max_files: int = 350,
    use_dense: bool = True,
    refresh_stale: bool | None = None,
) -> dict:
    """Dense (embeddings) + lexical (BM25) retrieval fused with RRF.

    ``extra_queries`` / ``keywords`` come from the query planner (rewrites,
    synonyms, cross-language names). Works without the embedding service: it
    then returns ``mode="lexical"``. Missing files are dropped from results.
    """
    root_path = resolve_root(root)
    root_str = str(root_path)
    count = await asyncio.to_thread(_count_files, root_str)
    if count == 0 and auto_index:
        await build_index(root=root, model=model, force=False, max_files=auto_index_max_files)
    elif count and (auto_index if refresh_stale is None else refresh_stale):
        schedule_refresh(root, model=model, max_files=auto_index_max_files, max_age_hours=SEARCH_SEMANTIC_REFRESH_HOURS)

    queries = [query] + [q for q in extra_queries if q and q != query]
    conn = _connect()
    try:
        lexical = _lexical_candidates(conn, fts_match_query(list(keywords) + queries), root_str)
        dense: list[tuple[int, float]] = []
        if use_dense:
            embedder = OllamaEmbedder(model)
            try:
                prefix = _query_prefix(model)
                vectors = await embedder.embed([prefix + q for q in queries[:4]])
                dense = _dense_candidates(conn, root_str, model, vectors)
            except Exception:
                dense = []
            finally:
                await embedder.close()

        lists = []
        if dense:
            lists.append((1.0, [chunk_id for chunk_id, _ in dense]))
        if lexical:
            lists.append((1.0, lexical))
        if not lists:
            return {"mode": "none", "chunks": [], "files_indexed": count}
        fused = _rrf(lists)
        ceiling = sum(weight for weight, _ in lists) / (RRF_K + 1)
        dense_score = dict(dense)
        ordered = sorted(fused, key=lambda cid: fused[cid], reverse=True)[: max(top_k * 4, 24)]
        marks = ",".join("?" for _ in ordered)
        rows = {
            int(r[0]): r for r in conn.execute(
                f"SELECT id, path, chunk_index, text FROM semantic_chunks WHERE id IN ({marks})", ordered
            )
        }
    finally:
        conn.close()

    lexical_set = set(lexical)
    picked: list[dict] = []
    taken: dict[str, int] = {}
    exists_cache: dict[str, bool] = {}
    for chunk_id in ordered:
        row = rows.get(chunk_id)
        if row is None:
            continue
        _, path, chunk_index, text = row
        if path not in exists_cache:
            exists_cache[path] = os.path.exists(path)
        if not exists_cache[path] or taken.get(path, 0) >= per_file:
            continue
        taken[path] = taken.get(path, 0) + 1
        picked.append({
            "path": path,
            "chunk_index": int(chunk_index),
            "score": min(1.0, fused[chunk_id] / ceiling),
            "dense": dense_score.get(chunk_id),
            "lexical": chunk_id in lexical_set,
            "text": text,
        })
        if len(picked) >= top_k:
            break
    return {"mode": "hybrid" if dense else "lexical", "chunks": picked, "files_indexed": count}


async def semantic_search(
    query: str,
    *,
    root: str = "home",
    model: str = "nomic-embed-text",
    limit: int = 10,
    auto_index: bool = True,
    auto_index_max_files: int = 350,
    extra_queries: tuple | list = (),
    keywords: tuple | list = (),
) -> list[dict]:
    limit = max(1, min(int(limit), 30))
    result = await hybrid_retrieve(
        query, root=root, model=model, top_k=limit, per_file=1, extra_queries=extra_queries,
        keywords=keywords, auto_index=auto_index, auto_index_max_files=auto_index_max_files,
    )
    return [
        {"path": c["path"], "score": c["score"], "chunk_index": c["chunk_index"],
         "snippet": c["text"][:420], "dense": c["dense"], "mode": result["mode"]}
        for c in result["chunks"]
    ]


async def retrieve_chunks(
    query: str,
    *,
    root: str = "home",
    model: str = "nomic-embed-text",
    top_k: int = 6,
    per_file: int = 2,
    auto_index: bool = True,
    auto_index_max_files: int = 350,
    extra_queries: tuple | list = (),
    keywords: tuple | list = (),
) -> list[dict]:
    """Best text chunks (not just best files) for answering a question."""
    result = await hybrid_retrieve(
        query, root=root, model=model, top_k=top_k, per_file=per_file, extra_queries=extra_queries,
        keywords=keywords, auto_index=auto_index, auto_index_max_files=auto_index_max_files,
    )
    return result["chunks"]


def index_age_hours(root: str = "home") -> float | None:
    """Hours since the last completed scan of this root (None = never indexed)."""
    root_str = str(resolve_root(root))
    conn = _connect()
    row = conn.execute(
        "SELECT last_scanned_at FROM semantic_roots WHERE root = ?",
        (root_str,),
    ).fetchone()
    if not row or row[0] is None:
        # Backward compatibility for indexes created before semantic_roots existed.
        row = conn.execute(
            "SELECT MAX(indexed_at) FROM semantic_files WHERE root = ?",
            (root_str,),
        ).fetchone()
    conn.close()
    if not row or row[0] is None:
        return None
    return max(0.0, (time.time() - float(row[0])) / 3600.0)

