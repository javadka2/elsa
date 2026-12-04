"""Turn tool failures into a clear message, a hint and (for read-only tools) an
automatic second attempt with a corrected path."""
from __future__ import annotations

import difflib
import os
import subprocess
from pathlib import Path

from tools.permissions import fix_hint

PATH_ARGUMENTS = ("path", "source", "destination")
PROTECTED = {"Desktop", "Documents", "Downloads", "Pictures", "Movies", "Music"}


def permission_key(error: BaseException) -> str | None:
    """Which System Settings pane would fix this error (None = not a permission problem)."""
    text = str(error)
    if "screencapture" in text or "could not create image" in text:
        return "screen_recording"
    if "-1743" in text or "Not authorized to send Apple events" in text:
        return "automation"
    if isinstance(error, PermissionError) or "Operation not permitted" in text:
        target = Path(getattr(error, "filename", "") or "")
        return "files_folders" if any(part in PROTECTED for part in target.parts) else "full_disk_access"
    return None


def classify_error(error: BaseException, language: str = "fa") -> tuple[str, str]:
    """-> (code, message with a fix hint)."""
    en = language == "en"
    text = str(error)
    key = permission_key(error)
    if key == "automation":
        return "automation", ("macOS blocked controlling that app. " if en else "macOS اجازه‌ی کنترل اون برنامه رو نداده. ") + fix_hint(key, language)
    if key == "screen_recording":
        return "permission", ("The screen couldn't be captured. " if en else "نتونستم صفحه رو بگیرم. ") + fix_hint(key, language)
    if key:
        target = str(getattr(error, "filename", "") or "")
        where = f" ({target})" if target else ""
        return "permission", (f"macOS blocked access{where}. " if en else f"macOS جلوی دسترسی رو گرفت{where}. ") + fix_hint(key, language)
    if isinstance(error, FileNotFoundError):
        return "path", ("That path doesn't exist." if en else "این مسیر وجود نداره.")
    if isinstance(error, (subprocess.TimeoutExpired, TimeoutError)):
        return "timeout", ("That took too long and was stopped." if en else "خیلی طول کشید و متوقفش کردم.")
    if isinstance(error, TypeError):
        return "invalid", ("The tool arguments are invalid: " if en else "آرگومان‌های ابزار اشتباهن: ") + text
    return "failed", ("The tool failed: " if en else "اجرای ابزار خطا داد: ") + text


def similar_paths(value: str, limit: int = 3) -> list[str]:
    """Existing siblings with a name close to the missing one."""
    path = Path(os.path.expanduser(value))
    parent = path.parent if str(path.parent) not in {"", "."} else Path.home()
    try:
        names = [entry.name for entry in os.scandir(parent)]
    except OSError:
        return []
    close = difflib.get_close_matches(path.name, names, n=limit, cutoff=0.7)
    return [str(parent / name) for name in close]


def recover_arguments(arguments: dict) -> tuple[dict, str] | None:
    """If exactly one close match exists for a missing path, return corrected
    arguments and a note. Only used for read-only tools."""
    for key in PATH_ARGUMENTS:
        value = arguments.get(key)
        if not isinstance(value, str) or not value or Path(os.path.expanduser(value)).exists():
            continue
        candidates = similar_paths(value)
        if len(candidates) == 1:
            return {**arguments, key: candidates[0]}, candidates[0]
    return None
