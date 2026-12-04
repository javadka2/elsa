"""Session-scoped directory resolution for semantic navigation.

Intent classification belongs to the conversation router/LLM. This module only
resolves a model-selected path against the real filesystem; it never infers
whether the user wanted navigation, listing, counting, or another operation.
"""
from __future__ import annotations

from pathlib import Path
import re


class DirectoryResolutionError(ValueError):
    """A requested directory cannot be resolved safely."""

    def __init__(self, code: str, target: str = "") -> None:
        self.code = code
        self.target = target
        super().__init__(code)


def _canonical_directory(path: Path) -> Path:
    try:
        resolved = path.expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        raise DirectoryResolutionError("not_found", str(path))
    if not resolved.is_dir():
        raise DirectoryResolutionError("not_directory", str(path))
    return resolved


def _match_child(parent: Path, name: str) -> Path | None:
    """Find one immediate directory child, preserving the real on-disk name."""
    if name in {"", "."}:
        return parent if parent.is_dir() else None
    if name == "..":
        return parent.parent if parent.parent.is_dir() else None
    if not parent.is_dir():
        return None
    try:
        matches = [entry for entry in parent.iterdir()
                   if entry.name.casefold() == name.casefold() and entry.is_dir()]
    except OSError:
        return None
    exact = [entry for entry in matches if entry.name == name]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise DirectoryResolutionError("ambiguous", name)
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise DirectoryResolutionError("ambiguous", name)
    return None


def _walk_from(base: Path, segments: list[str]) -> Path | None:
    current = base
    for segment in segments:
        if segment in {"", "."}:
            continue
        if segment == "..":
            current = current.parent
            continue
        child = _match_child(current, segment)
        if child is None:
            return None
        current = child
    return _canonical_directory(current)


def _clean_target(target: str) -> str:
    value = str(target or "").strip().strip("`\"'«» ")
    return value.rstrip("،,؛;؟?!.").strip()


def resolve_directory_target(
    target: str,
    active_directory: str | Path | None = None,
    *,
    home: str | Path | None = None,
) -> Path:
    """Resolve a semantic-router-selected target without global recursive search.

    Absolute and home-relative paths are authoritative. A single bare name is
    resolved against the active directory, its parent scope, then Home. Multi-segment
    relative paths are resolved against Home when their first segment is an
    actual Home child, otherwise against the active directory. If both bases
    produce different valid targets, resolution fails closed as ambiguous.
    """
    value = _clean_target(target)
    home_path = Path(home) if home is not None else Path.home()
    home_path = home_path.expanduser().resolve()
    active: Path | None = None
    if active_directory:
        try:
            active = _canonical_directory(Path(active_directory))
        except DirectoryResolutionError:
            active = None

    if not value:
        if active is not None:
            return active
        raise DirectoryResolutionError("missing_context")

    folded = value.casefold()
    if folded in {"current", "here", "this folder", "this directory", "همین پوشه", "اینجا", "."}:
        if active is not None:
            return active
        raise DirectoryResolutionError("missing_context", value)
    if folded in {"parent", "parent directory", "up", "..", "بالا", "پوشه قبلی", "مسیر قبلی"}:
        if active is not None and active.parent.is_dir():
            return _canonical_directory(active.parent)
        raise DirectoryResolutionError("missing_context", value)

    # Expand ~ using the injected Home path (Path.home() is patchable in tests,
    # while Path.expanduser() reads the process environment directly).
    if value == "~":
        return _canonical_directory(home_path)
    if value.startswith("~/") or value.startswith("~\\"):
        relative = value[2:].replace("\\", "/")
        resolved = _walk_from(home_path, relative.split("/"))
        if resolved is None:
            raise DirectoryResolutionError("not_found", value)
        return resolved

    path = Path(value)
    if path.is_absolute():
        resolved = _walk_from(Path(path.anchor), list(path.parts[1:]))
        if resolved is None:
            raise DirectoryResolutionError("not_found", value)
        return resolved

    segments = [part for part in re.split(r"[\\/]+", value) if part not in {""}]
    if not segments:
        if active is not None:
            return active
        raise DirectoryResolutionError("missing_context", value)

    # For one segment, conversational scope is current directory, its parent
    # (sibling folders), then Home. This supports moving between sibling
    # directories without scanning unrelated locations elsewhere on the Mac.
    if len(segments) == 1:
        name = segments[0]
        if active is not None and active.name.casefold() == name.casefold():
            return active
        if active is not None:
            local = _match_child(active, name)
            if local is not None:
                return _canonical_directory(local)
            if active.parent.name.casefold() == name.casefold():
                return _canonical_directory(active.parent)
            sibling = _match_child(active.parent, name)
            if sibling is not None:
                return _canonical_directory(sibling)
        home_child = _match_child(home_path, name)
        if home_child is not None:
            return _canonical_directory(home_child)
        raise DirectoryResolutionError("not_found", value)

    # A multi-segment path whose first segment is a real Home child is usually
    # Home-relative (e.g. Parent/Child). Do not assume that from a name:
    # verify it against the filesystem, and detect collisions with active scope.
    home_first = _match_child(home_path, segments[0])
    active_first = _match_child(active, segments[0]) if active is not None else None
    home_result = _walk_from(home_path, segments) if home_first is not None else None
    active_result = _walk_from(active, segments) if active is not None else None

    if home_result is not None and active_result is not None and home_result != active_result:
        raise DirectoryResolutionError("ambiguous", value)
    if home_result is not None:
        return home_result
    if active_result is not None:
        return active_result

    # Relative dot/parent paths are scoped to the active directory when present.
    if active is not None and segments[0] in {".", ".."}:
        resolved = _walk_from(active, segments)
        if resolved is not None:
            return resolved
    raise DirectoryResolutionError("not_found", value)


def resolve_directory_tool_path(
    arguments: dict,
    active_directory: str | Path | None = None,
    *,
    home: str | Path | None = None,
) -> Path:
    """Resolve list/count tool arguments into one verified absolute directory."""
    raw_path = str(arguments.get("path") or "").strip()
    if raw_path:
        return resolve_directory_target(raw_path, active_directory, home=home)

    root = str(arguments.get("root") or "").strip()
    if root:
        # Existing root aliases are an OS path abstraction, not a user-utterance
        # mapping. Resolve them through the same canonical filesystem checks.
        from search.common import resolve_root
        try:
            root_path = resolve_root(root)
        except Exception:
            raise DirectoryResolutionError("not_found", root)
        return _canonical_directory(root_path)

    if active_directory:
        return _canonical_directory(Path(active_directory))
    raise DirectoryResolutionError("missing_context")
