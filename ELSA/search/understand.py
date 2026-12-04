"""Understand a folder and a code project (read-only)."""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from search import taxonomy
from search.fileindex import human_size, iter_files

MARKERS = {
    "package.json": "Node/JavaScript", "requirements.txt": "Python", "pyproject.toml": "Python", "setup.py": "Python",
    "Cargo.toml": "Rust", "go.mod": "Go", "Package.swift": "Swift", "pom.xml": "Java (Maven)", "build.gradle": "Java/Kotlin (Gradle)",
    "Gemfile": "Ruby", "composer.json": "PHP", "CMakeLists.txt": "C/C++", "Makefile": "Make", "Dockerfile": "Docker",
}
JS_FRAMEWORKS = {"react": "React", "vue": "Vue", "next": "Next.js", "vite": "Vite", "electron": "Electron", "express": "Express",
                 "three": "Three.js", "svelte": "Svelte", "typescript": "TypeScript", "tailwindcss": "Tailwind", "@angular/core": "Angular"}
PY_FRAMEWORKS = {"fastapi": "FastAPI", "flask": "Flask", "django": "Django", "sqlalchemy": "SQLAlchemy", "torch": "PyTorch",
                 "tensorflow": "TensorFlow", "numpy": "NumPy", "pandas": "pandas", "aiohttp": "aiohttp", "httpx": "httpx", "pytest": "pytest"}
ENTRY_NAMES = ("main.py", "app.py", "manage.py", "__main__.py", "run.py", "server.py", "index.js", "main.js", "main.mjs", "server.js", "index.ts", "main.ts")
CODE_EXTENSIONS = {"py": "Python", "js": "JavaScript", "jsx": "JavaScript (JSX)", "ts": "TypeScript", "tsx": "TypeScript (TSX)", "swift": "Swift",
                   "rs": "Rust", "go": "Go", "java": "Java", "kt": "Kotlin", "c": "C", "cpp": "C++", "rb": "Ruby", "php": "PHP", "html": "HTML", "css": "CSS", "sh": "Shell"}


def _scan(folder: Path, seconds: float = 8.0, cap: int = 30000):
    counters = {"scanned": 0, "truncated": False}
    denied: list[str] = []
    files = []
    deadline = time.monotonic() + seconds
    for entry in iter_files([folder], recursive=True, include_hidden=False, deadline=deadline, counters=counters, denied=denied):
        try:
            stat = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        files.append((entry.path, entry.name, stat.st_size, stat.st_mtime))
        if len(files) >= cap:
            counters["truncated"] = True
            break
    return files, counters["truncated"], denied


def describe_folder_data(folder: Path) -> dict:
    files, truncated, denied = _scan(folder)
    by_kind: dict[str, int] = {}
    by_child: dict[str, int] = {}
    top_ext: dict[str, int] = {}
    for path, name, _size, _mtime in files:
        kind = taxonomy.kind_of(name)
        by_kind[kind] = by_kind.get(kind, 0) + 1
        parts = Path(path).relative_to(folder).parts
        key = parts[0] if len(parts) > 1 else "."
        by_child[key] = by_child.get(key, 0) + 1
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else "(none)"
        top_ext[ext] = top_ext.get(ext, 0) + 1
    total = len(files)
    names = {name for _p, name, *_ in files if _p.count(os.sep) - str(folder).count(os.sep) <= 2}
    project = [label for marker, label in MARKERS.items() if marker in names] + (["Git"] if (folder / ".git").exists() else [])
    share = lambda kinds: sum(by_kind.get(k, 0) for k in kinds) / total if total else 0
    if project and share({"code"}) > 0.15:
        kind = "project"
    elif share({"image", "screenshot", "video"}) > 0.6:
        kind = "media"
    elif share({"audio"}) > 0.5:
        kind = "music"
    elif share({"pdf", "document", "spreadsheet", "presentation", "ebook"}) > 0.5:
        kind = "documents"
    elif share({"installer", "archive"}) > 0.3:
        kind = "downloads"
    else:
        kind = "mixed"
    biggest = sorted(files, key=lambda f: f[2], reverse=True)[:3]
    mtimes = [f[3] for f in files]
    return {
        "path": str(folder), "files": total, "size": sum(f[2] for f in files), "kind": kind, "markers": project,
        "by_kind": dict(sorted(by_kind.items(), key=lambda kv: kv[1], reverse=True)[:6]),
        "children": dict(sorted(by_child.items(), key=lambda kv: kv[1], reverse=True)[:6]),
        "extensions": dict(sorted(top_ext.items(), key=lambda kv: kv[1], reverse=True)[:6]),
        "biggest": [(p, s) for p, _n, s, _m in biggest],
        "newest": max(mtimes) if mtimes else None, "oldest": min(mtimes) if mtimes else None,
        "truncated": truncated, "denied": denied,
    }


def format_folder(data: dict, language: str) -> str:
    en = language == "en"
    labels = {
        "project": ("a code project", "یه پروژه‌ی کدنویسیه"), "media": ("a media folder (photos/videos)", "یه پوشه‌ی عکس و ویدیوئه"),
        "music": ("a music folder", "یه پوشه‌ی موزیکه"), "documents": ("a documents folder", "یه پوشه‌ی اسناد و مدارکه"),
        "downloads": ("looks like a downloads dump (installers/archives)", "شبیه پوشه‌ی دانلودهای پخش‌وپلاست (نصب‌کننده و فشرده)"),
        "mixed": ("a mixed folder", "یه پوشه‌ی ترکیبیه"),
    }[data["kind"]]
    name = Path(data["path"]).name or data["path"]
    lines = [f"{name}: " + (f"this is {labels[0]}" if en else labels[1]) + f" — {data['files']} " + ("files" if en else "فایل") + f", {human_size(data['size'])}"]
    if data["markers"]:
        lines.append(("Detected: " if en else "تشخیص: ") + ", ".join(data["markers"]))
    if data["by_kind"]:
        lines.append(("Types: " if en else "نوع‌ها: ") + ", ".join(f"{k} {v}" for k, v in data["by_kind"].items()))
    children = {k: v for k, v in data["children"].items() if k != "."}
    if children:
        lines.append(("Main subfolders: " if en else "زیرپوشه‌های اصلی: ") + ", ".join(f"{k} ({v})" for k, v in children.items()))
    if data["newest"]:
        lines.append(("Modified between " if en else "تاریخ تغییرات: از ") + f"{datetime.fromtimestamp(data['oldest']):%Y-%m-%d} " + ("and " if en else "تا ") + f"{datetime.fromtimestamp(data['newest']):%Y-%m-%d}")
    if data["biggest"]:
        lines.append(("Largest: " if en else "بزرگ‌ترین‌ها: ") + ", ".join(f"{Path(p).name} ({human_size(s)})" for p, s in data["biggest"]))
    if data["truncated"]:
        lines.append("(partial scan: the folder is very large)" if en else "(اسکن ناقصه؛ پوشه خیلی بزرگه)")
    if data["denied"]:
        lines.append(("No access to: " if en else "دسترسی نداشتم به: ") + ", ".join(Path(d).name for d in data["denied"][:4]))
    return "\n".join(lines)


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _read_text(path: Path, limit: int = 20000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""


def analyze_project_data(folder: Path) -> dict:
    files, truncated, _denied = _scan(folder, seconds=6.0, cap=20000)
    langs: dict[str, int] = {}
    for _p, name, *_ in files:
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext in CODE_EXTENSIONS:
            langs[CODE_EXTENSIONS[ext]] = langs.get(CODE_EXTENSIONS[ext], 0) + 1
    roots = [folder] + [p for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".") and p.name not in {"node_modules", "venv", ".venv"}][:12] if folder.is_dir() else [folder]
    stacks: list[str] = []
    frameworks: set[str] = set()
    run: list[str] = []
    entry: list[str] = []
    name = folder.name
    for base in roots:
        for marker, label in MARKERS.items():
            if (base / marker).exists() and label not in stacks:
                stacks.append(label)
        package = _read_json(base / "package.json") if (base / "package.json").exists() else {}
        if package:
            name = package.get("name", name) if base == folder else name
            deps = {**package.get("dependencies", {}), **package.get("devDependencies", {})}
            frameworks |= {label for dep, label in JS_FRAMEWORKS.items() if dep in deps}
            prefix = "" if base == folder else f"cd {base.name} && "
            for script in ("dev", "start", "electron:dev", "build", "test"):
                if script in package.get("scripts", {}):
                    run.append(f"{prefix}npm run {script}")
            if package.get("main"):
                entry.append(f"{base.name}/{package['main']}" if base != folder else package["main"])
        lowered = (_read_text(base / "requirements.txt") + _read_text(base / "pyproject.toml")).casefold()
        frameworks |= {label for dep, label in PY_FRAMEWORKS.items() if re.search(rf"(?<![\w-]){dep}(?![\w-])", lowered)}
        for candidate in ENTRY_NAMES:
            if (base / candidate).exists():
                relative = candidate if base == folder else f"{base.name}/{candidate}"
                if relative not in entry:
                    entry.append(relative)
                if candidate in {"main.py", "app.py", "manage.py", "run.py"}:
                    run.append(f"{'' if base == folder else f'cd {base.name} && '}python {candidate}")
    readme = next((p for p in (folder / "README.md", folder / "readme.md", folder / "README.txt") if p.exists()), None)
    summary = ""
    if readme:
        for line in _read_text(readme, 4000).splitlines():
            clean = line.strip("# ").strip()
            if clean and not clean.startswith(("[", "!", "<", "```")):
                summary = clean[:160]
                break
    tests = [p.name for p in folder.iterdir() if p.name in {"tests", "test", "__tests__", "spec"}] if folder.is_dir() else []
    return {
        "path": str(folder), "name": name, "stacks": stacks, "frameworks": sorted(frameworks),
        "languages": dict(sorted(langs.items(), key=lambda kv: kv[1], reverse=True)[:5]),
        "entry_points": entry[:6], "run": list(dict.fromkeys(run))[:6], "summary": summary, "git": (folder / ".git").exists(),
        "has_tests": bool(tests) or any(re.match(r"test_.*\.py$|.*\.test\.[jt]sx?$", n) for _p, n, *_ in files), "files": len(files), "truncated": truncated,
    }


def format_project(data: dict, language: str) -> str:
    en = language == "en"
    if not (data["stacks"] or data["languages"]):
        return "This doesn't look like a code project." if en else "این شبیه یه پروژه‌ی کدنویسی نیست."
    lines = [f"{data['name']}" + (f" — {data['summary']}" if data["summary"] else "")]
    lines.append(("Stack: " if en else "تکنولوژی: ") + ", ".join(data["stacks"] + data["frameworks"]))
    if data["languages"]:
        lines.append(("Languages (files): " if en else "زبان‌ها (تعداد فایل): ") + ", ".join(f"{k} {v}" for k, v in data["languages"].items()))
    if data["entry_points"]:
        lines.append(("Entry points: " if en else "نقطه‌ی شروع: ") + ", ".join(data["entry_points"]))
    if data["run"]:
        lines.append(("How to run: " if en else "طرز اجرا: ") + " | ".join(data["run"]))
    git = ("yes" if data["git"] else "no") if en else ("دارد" if data["git"] else "ندارد")
    lines.append("Git: " + git + ((", has tests" if en else "، تست دارد") if data["has_tests"] else ""))
    return "\n".join(lines)
