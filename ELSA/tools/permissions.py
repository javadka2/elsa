"""macOS privacy permissions ELSA relies on: how to check them and how to fix them."""
from __future__ import annotations

import os
import sys
from pathlib import Path

SETTINGS = "x-apple.systempreferences:com.apple.preference.security?"
PERMISSIONS = {
    "screen_recording": {"fa": "ضبط صفحه (Screen Recording)", "en": "Screen Recording", "url": SETTINGS + "Privacy_ScreenCapture"},
    "full_disk_access": {"fa": "دسترسی کامل به دیسک (Full Disk Access)", "en": "Full Disk Access", "url": SETTINGS + "Privacy_AllFiles"},
    "files_folders": {"fa": "فایل‌ها و پوشه‌ها (Desktop/Documents/Downloads)", "en": "Files and Folders", "url": SETTINGS + "Privacy_FilesAndFolders"},
    "accessibility": {"fa": "دسترسی‌پذیری (Accessibility)", "en": "Accessibility", "url": SETTINGS + "Privacy_Accessibility"},
    "accessibility_verified": {"fa": "دسترسی‌پذیری، تست واقعی (Accessibility)", "en": "Accessibility (verified by a real read)", "url": SETTINGS + "Privacy_Accessibility"},
    "automation": {"fa": "Automation (Calendar، Notes، Reminders...)", "en": "Automation", "url": SETTINGS + "Privacy_Automation"},
}


def _ctypes_bool(framework: str, function: str) -> bool | None:
    if sys.platform != "darwin":
        return None
    try:
        import ctypes

        library = ctypes.cdll.LoadLibrary(f"/System/Library/Frameworks/{framework}.framework/{framework}")
        return bool(getattr(library, function)())
    except Exception:
        return None


def _verified_accessibility() -> bool | None:
    try:
        from tools.mac.ax_probe import effective_accessibility
        return effective_accessibility()
    except Exception:
        return None


def _can_list(path: Path) -> bool | None:
    if not path.exists():
        return None
    try:
        next(iter(os.scandir(path)), None)
        return True
    except PermissionError:
        return False
    except OSError:
        return None


def check_all(home: Path | None = None) -> dict[str, bool | None]:
    """True = granted, False = denied, None = cannot be checked silently."""
    home = home or Path.home()
    folders = [_can_list(home / name) for name in ("Desktop", "Documents", "Downloads")]
    known = [value for value in folders if value is not None]
    return {
        "screen_recording": _ctypes_bool("CoreGraphics", "CGPreflightScreenCaptureAccess"),
        "full_disk_access": _can_list(home / "Library" / "Safari"),
        "files_folders": (all(known) if known else None),
        "accessibility": _ctypes_bool("ApplicationServices", "AXIsProcessTrusted"),
        # The flag above can say "trusted" while reads return nothing (reported on macOS 27),
        # so also try a real read.
        "accessibility_verified": _verified_accessibility(),
        "automation": None,  # macOS only reveals this when an app is first controlled
    }


def fix_hint(code: str, language: str = "fa") -> str:
    name = PERMISSIONS[code]["en" if language == "en" else "fa"]
    if language == "en":
        return f"Allow your terminal/Python under System Settings > Privacy & Security > {name}, then restart ELSA."
    return f"توی System Settings ← Privacy & Security ← «{name}» به ترمینال/Python اجازه بده و ELSA رو دوباره اجرا کن."


def check_permissions(language: str = "fa"):
    from tools.result import ToolResult

    status = check_all()
    icon = {True: "✅", False: "❌", None: "❔"}
    lines, missing = [], []
    for code, value in status.items():
        name = PERMISSIONS[code]["en" if language == "en" else "fa"]
        suffix = ""
        if value is False:
            missing.append(code)
            suffix = " — " + fix_hint(code, language)
        elif value is None:
            suffix = " — " + ("can't be checked in advance; macOS asks the first time" if language == "en" else "از قبل قابل بررسی نیست؛ macOS اولین بار خودش می‌پرسه")
        lines.append(f"{icon[value]} {name}{suffix}")
    head = "Permissions:\n" if language == "en" else "وضعیت اجازه‌های macOS:\n"
    return ToolResult(text=head + "\n".join(lines), data={"status": status, "missing": missing,
                      "urls": {c: PERMISSIONS[c]["url"] for c in missing}})
