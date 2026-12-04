from __future__ import annotations

from pathlib import Path
from typing import Iterable

HOME = Path.home().resolve()

ROOT_ALIASES = {
    "computer": Path("/"),
    "mac": Path("/"),
    "all": Path("/"),
    "root": Path("/"),
    "home": HOME,
    "desktop": HOME / "Desktop",
    "documents": HOME / "Documents",
    "downloads": HOME / "Downloads",
}

EXCLUDED_DIR_NAMES = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "build",
    "dist",
    ".next",
    ".cache",
    # dependency folders that are never somebody's own documents
    "site-packages",
    "__pypackages__",
    "Pods",
    "Carthage",
    "bower_components",
}

# "vendor" / "third_party" are ordinary words (a business may have a "Vendor" folder), so
# they only count as dependency folders when they sit inside a code project.
_DEPENDENCY_DIR_NAMES = {"vendor", "third_party", "third-party", "thirdparty"}
_EXTRA_PROJECT_MARKERS = {"composer.json", "Gemfile", "go.work", "mix.exs", "Package.swift", "setup.py"}

EXCLUDED_HOME_RELATIVE_PREFIXES = {
    ".Trash",
}

TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".rst", ".log", ".csv", ".tsv",
    ".json", ".jsonl", ".yaml", ".yml", ".toml", ".ini", ".cfg",
    ".conf", ".env", ".xml", ".html", ".htm", ".css", ".scss",
    ".js", ".jsx", ".ts", ".tsx", ".py", ".pyi", ".go", ".rs",
    ".java", ".kt", ".kts", ".c", ".h", ".cpp", ".hpp", ".m",
    ".mm", ".swift", ".sh", ".zsh", ".bash", ".fish", ".sql",
    ".dockerfile", ".gitignore", ".gitattributes", ".ipynb",
}

DOCUMENT_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".pptx", ".rtf"}
SEARCHABLE_EXTENSIONS = TEXT_EXTENSIONS | DOCUMENT_EXTENSIONS
PROJECT_MARKERS = {
    "pyproject.toml", "requirements.txt", "package.json", "go.mod",
    "Cargo.toml", "pom.xml", "build.gradle", "docker-compose.yml",
    "compose.yml", ".git",
}


def is_dependency_dir(parent: Path, name: str) -> bool:
    """vendor/third_party inside a code project (a folder that has go.mod, package.json, ...)."""
    if name.lower() not in _DEPENDENCY_DIR_NAMES:
        return False
    try:
        return any((parent / marker).exists() for marker in PROJECT_MARKERS | _EXTRA_PROJECT_MARKERS)
    except OSError:
        return False


def path_in_dependency_dir(path: Path) -> bool:
    return any(
        part.lower() in _DEPENDENCY_DIR_NAMES and is_dependency_dir(Path(*path.parts[:i]), part)
        for i, part in enumerate(path.parts) if i > 0
    )


def resolve_root(root: str | None) -> Path:
    value = (root or "home").strip()
    alias = ROOT_ALIASES.get(value.lower())
    if alias is not None:
        return alias.resolve()

    path = Path(value).expanduser()
    if not path.is_absolute():
        path = HOME / path
    # Search roots are read-only and may point anywhere macOS allows. Mutating
    # tools use resolve_user_path() separately and remain Home-restricted.
    return path.resolve()


def resolve_user_path(path_value: str) -> Path:
    if not path_value or not path_value.strip():
        raise ValueError("path is required")
    path = Path(path_value.strip()).expanduser()
    if not path.is_absolute():
        path = HOME / path
    path = path.resolve()
    ensure_within_home(path)
    return path


def resolve_read_path(path_value: str) -> Path:
    """Resolve a path for read-only search/preview operations anywhere on the Mac.

    macOS privacy/permissions still apply. Mutating file tools continue to use
    ``resolve_user_path`` and remain restricted to the user's Home directory.
    """
    if not path_value or not path_value.strip():
        raise ValueError("path is required")
    path = Path(path_value.strip()).expanduser()
    if not path.is_absolute():
        path = HOME / path
    return path.resolve()


def ensure_within_home(path: Path) -> None:
    try:
        path.relative_to(HOME)
    except ValueError as exc:
        raise ValueError("ELSA only performs file actions inside your Home folder.") from exc


def is_excluded(path: Path) -> bool:
    if any(part in EXCLUDED_DIR_NAMES for part in path.parts):
        return True
    try:
        rel = path.resolve().relative_to(HOME).as_posix()
    except Exception:
        # Outside Home is searchable/readable. Skip only macOS internals that are
        # either protected or overwhelmingly noisy; Spotlight still covers them
        # when the OS grants access.
        absolute = path.resolve().as_posix()
        return absolute.startswith(("/System/Volumes/Data/private/var/", "/private/var/", "/dev/", "/proc/"))
    return any(rel == prefix or rel.startswith(prefix + "/") for prefix in EXCLUDED_HOME_RELATIVE_PREFIXES)


def iter_files(root: Path, *, searchable_only: bool = False, max_files: int | None = None) -> Iterable[Path]:
    count = 0
    if str(root) == "/":
        # Full-Mac filename discovery is handled by Spotlight. For recursive
        # content/index fallback, scan user-visible data roots and external
        # volumes instead of protected OS internals.
        stack = [HOME, Path("/Applications"), Path("/Library"), Path("/Volumes")]
    else:
        stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = list(current.iterdir())
        except (PermissionError, FileNotFoundError, OSError):
            continue

        for entry in entries:
            if entry.name.startswith("."):
                continue
            # Never follow symlinks during recursive indexing/search. A symlink
            # can point back to an ancestor and create an unbounded traversal loop.
            try:
                if entry.is_symlink():
                    continue
            except OSError:
                continue
            if is_excluded(entry):
                continue
            if entry.name == "Library" and current == HOME:
                continue          # app caches/logs, not the user's documents (same rule as fileindex)
            if is_dependency_dir(current, entry.name):
                continue
            try:
                if entry.is_dir():
                    stack.append(entry)
                    continue
                if not entry.is_file():
                    continue
            except OSError:
                continue

            if searchable_only and entry.suffix.lower() not in SEARCHABLE_EXTENSIONS and entry.name not in {"Dockerfile", "Makefile"}:
                continue

            yield entry
            count += 1
            if max_files is not None and count >= max_files:
                return


def human_size(size: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{size} B"
