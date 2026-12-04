"""Pick up edits to voice/config.yaml and voice/pronunciations.yaml without a restart."""
from __future__ import annotations

from pathlib import Path
from typing import Callable


class ConfigWatcher:
    def __init__(self, paths: list[Path], load: Callable[[], dict]):
        self.paths, self.load = paths, load
        self._stamp = self._now()
        self.last_error = ""

    def _now(self) -> tuple:
        return tuple(p.stat().st_mtime_ns if p.exists() else 0 for p in self.paths)

    def check(self) -> dict | None:
        """The new config if a watched file changed and still parses; otherwise None
        (a half-saved or broken file keeps the previous settings running)."""
        stamp = self._now()
        if stamp == self._stamp:
            return None
        self._stamp = stamp
        try:
            cfg = self.load()
            self.last_error = ""
            return cfg
        except Exception as error:
            self.last_error = str(error)
            return None
