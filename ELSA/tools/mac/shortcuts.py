"""Run macOS Shortcuts (HomeKit scenes, automations...) with the `shortcuts` CLI."""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from tools.mac.common import msg

CLI = "/usr/bin/shortcuts"


def _list() -> list[str]:
    result = subprocess.run([CLI, "list"], capture_output=True, text=True, timeout=20, check=False)
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def pick_shortcut(name: str, available: list[str]) -> str | None:
    """Exact (case-insensitive) match only, so a vague request never runs the wrong one."""
    wanted = name.strip().lower()
    for item in available:
        if item.lower() == wanted:
            return item
    contains = [item for item in available if wanted and wanted in item.lower()]
    return contains[0] if len(contains) == 1 else None


def shortcuts_action(action: str = "list", name: str = "", input_text: str = "", language: str = "fa") -> str:
    action = action.strip().lower()
    available = _list()
    if action == "list":
        if not available:
            return msg(language, "هیچ Shortcut‌ای پیدا نشد.", "No shortcuts found.")
        return msg(language, "Shortcutهای تو:\n", "Your shortcuts:\n") + "\n".join(f"- {s}" for s in available)
    if action == "run":
        chosen = pick_shortcut(name, available)
        if chosen is None:
            return msg(language, "Shortcut مشخصی با این اسم پیدا نکردم. بگو «Shortcutهام رو لیست کن».", "I couldn't match a single shortcut by that name. Ask me to list them.")
        command = [CLI, "run", chosen]
        with tempfile.TemporaryDirectory(prefix="elsa-shortcut-") as folder:
            if input_text.strip():
                source = Path(folder) / "input.txt"
                source.write_text(input_text, encoding="utf-8")
                command += ["--input-path", str(source)]
            out_file = Path(folder) / "output.txt"
            command += ["--output-path", str(out_file)]
            result = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
            if result.returncode != 0:
                return msg(language, f"Shortcut خطا داد: {result.stderr.strip()[:300]}", f"The shortcut failed: {result.stderr.strip()[:300]}")
            output = out_file.read_text(encoding="utf-8", errors="replace").strip() if out_file.exists() else ""
        done = msg(language, f"Shortcut «{chosen}» اجرا شد ✅", f"Shortcut “{chosen}” ran ✅")
        return f"{done}\n{output[:1500]}" if output else done
    raise ValueError(msg(language, "عمل Shortcuts معتبر نیست (list یا run).", "Shortcuts action must be list or run."))
