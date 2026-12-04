from __future__ import annotations

import subprocess


def is_en(language: str) -> bool:
    return language == "en"


def msg(language: str, fa: str, en: str) -> str:
    return en if is_en(language) else fa


def run(command: list[str], *, timeout: int = 20, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=check)


def apple_script(script: str, *, timeout: int = 20) -> str:
    result = run(["/usr/bin/osascript", "-e", script], timeout=timeout, check=False)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "AppleScript failed")
    return result.stdout.strip()


def esc_applescript(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')
