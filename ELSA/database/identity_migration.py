"""One-time, non-destructive migration of the old EDITH SQLite database."""
from __future__ import annotations

import sqlite3
from pathlib import Path


def preserve_legacy_database(
    destination_path: Path,
    legacy_candidates: tuple[Path, ...],
    configured_legacy_path: Path | None = None,
) -> Path | None:
    """Copy a legacy DB into the new location once; never delete its source."""
    destination_path = Path(destination_path)
    if destination_path.exists():
        return None

    candidates = list(legacy_candidates)
    if configured_legacy_path is not None:
        candidates.insert(0, Path(configured_legacy_path).expanduser())
    source_path = next((Path(path) for path in candidates if Path(path).is_file()), None)
    if source_path is None:
        return None

    destination_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = destination_path.with_name(destination_path.name + ".migrating")
    try:
        source = sqlite3.connect(source_path.resolve().as_uri() + "?mode=ro", uri=True)
        destination = sqlite3.connect(str(temporary_path))
        try:
            source.backup(destination)
        finally:
            destination.close()
            source.close()
        temporary_path.replace(destination_path)
        return source_path
    except sqlite3.Error as error:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError:
            pass
        # Keep startup available and preserve the original DB for manual recovery.
        print(f"ELSA database migration warning: {error}. Original data remains at {source_path}")
        return None
