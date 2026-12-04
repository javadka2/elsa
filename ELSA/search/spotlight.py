from __future__ import annotations

import subprocess
from pathlib import Path


def _escape_metadata(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("*", "\\*")


def spotlight_filename_search(query: str, root: Path, limit: int = 50) -> list[Path]:
    query = query.strip()
    if not query:
        return []
    escaped = _escape_metadata(query)
    expression = f'kMDItemFSName == "*{escaped}*"cd'
    try:
        command = ["/usr/bin/mdfind", expression] if str(root) == "/" else ["/usr/bin/mdfind", "-onlyin", str(root), expression]
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except Exception:
        return []
    if result.returncode != 0:
        return []
    paths: list[Path] = []
    for line in result.stdout.splitlines():
        path = Path(line.strip())
        if path.exists():
            paths.append(path)
        if len(paths) >= limit:
            break
    return paths


def spotlight_natural_search(query: str, root: Path, limit: int = 50) -> list[Path]:
    query = query.strip()
    if not query:
        return []
    try:
        command = ["/usr/bin/mdfind", query] if str(root) == "/" else ["/usr/bin/mdfind", "-onlyin", str(root), query]
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except Exception:
        return []
    if result.returncode != 0:
        return []
    paths: list[Path] = []
    for line in result.stdout.splitlines():
        path = Path(line.strip())
        if path.exists():
            paths.append(path)
        if len(paths) >= limit:
            break
    return paths
