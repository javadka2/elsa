"""Common interface for every TTS engine."""
from collections.abc import Iterable, Mapping
from typing import Any


class TTSError(Exception):
    pass


class TTSEngine:
    name = "base"

    def speak(
        self,
        text_chunks: Iterable[str],
        *,
        expression: Mapping[str, Any] | None = None,
    ) -> None:
        """Speak a live text stream using an optional turn-level voice profile.

        Blocks until finished or stop() is called. Raise TTSError on failure
        BEFORE any audio played, so the manager can fall back to another engine.
        """
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError
