from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from search.common import DOCUMENT_EXTENSIONS, TEXT_EXTENSIONS, iter_files
from search.documents import extract_text


def _clip(text: str, query: str, width: int = 180) -> str:
    compact = re.sub(r"\s+", " ", text).strip()
    if not compact:
        return ""
    lower = compact.lower()
    index = lower.find(query.lower())
    if index < 0:
        return compact[:width]
    start = max(0, index - width // 3)
    end = min(len(compact), index + len(query) + width * 2 // 3)
    prefix = "…" if start else ""
    suffix = "…" if end < len(compact) else ""
    return prefix + compact[start:end] + suffix


def _scan_without_rg(
    query: str,
    root: Path,
    *,
    limit: int,
    case_sensitive: bool,
    already_seen: set[str],
) -> list[dict]:
    """Reliable pure-Python fallback when ripgrep is unavailable.

    v24 only scanned Office/PDF documents in the fallback path, which meant
    source code such as .py/.js/.go could return zero results on a Mac without
    `rg`. This scans all searchable text/code/doc types with bounded work.
    """
    results: list[dict] = []
    needle = query if case_sensitive else query.lower()

    for path in iter_files(root, searchable_only=True, max_files=5000):
        if str(path) in already_seen:
            continue
        try:
            if path.suffix.lower() in TEXT_EXTENSIONS or path.name in {"Dockerfile", "Makefile"}:
                # Keep the fallback bounded for code/text files.
                if path.stat().st_size > 8 * 1024 * 1024:
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
            elif path.suffix.lower() in DOCUMENT_EXTENSIONS:
                text = extract_text(path, max_chars=160_000, ocr=False)  # OCR belongs in the cached hybrid index
            else:
                continue
        except Exception:
            continue

        haystack = text if case_sensitive else text.lower()
        index = haystack.find(needle)
        if index < 0:
            continue

        line_no = None
        if path.suffix.lower() in TEXT_EXTENSIONS or path.name in {"Dockerfile", "Makefile"}:
            line_no = text.count("\n", 0, index) + 1

        results.append(
            {
                "path": str(path),
                "line": line_no,
                "snippet": _clip(text, query),
            }
        )
        already_seen.add(str(path))
        if len(results) >= limit:
            break

    return results


def search_text_content(query: str, root: Path, *, limit: int = 30, case_sensitive: bool = False) -> list[dict]:
    query = query.strip()
    if not query:
        return []

    results: list[dict] = []
    seen: set[str] = set()
    rg = shutil.which("rg")
    if rg:
        command = [rg, "--line-number", "--no-heading", "--color", "never", "--max-filesize", "8M"]
        if not case_sensitive:
            command.append("--ignore-case")
        for excluded in [".git", "node_modules", ".venv", "venv", "__pycache__", "Library"]:
            command.extend(["--glob", f"!{excluded}/**"])
        command.extend(["--", query, str(root)])
        try:
            proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            assert proc.stdout is not None
            for line in proc.stdout:
                parts = line.rstrip("\n").split(":", 2)
                if len(parts) < 3:
                    continue
                path, line_no, snippet = parts
                if path in seen:
                    continue
                seen.add(path)
                results.append({"path": path, "line": int(line_no), "snippet": snippet.strip()[:260]})
                if len(results) >= limit:
                    proc.terminate()
                    break
            try:
                proc.wait(timeout=2)
            except Exception:
                proc.kill()
        except Exception:
            pass

    # Always run the bounded Python fallback for document formats that rg cannot
    # decode; when rg is not installed it also covers source code and text.
    remaining = max(0, limit - len(results))
    if remaining:
        results.extend(
            _scan_without_rg(
                query,
                root,
                limit=remaining,
                case_sensitive=case_sensitive,
                already_seen=seen,
            )
        )

    return results[:limit]
