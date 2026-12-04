"""Common interface for every TTS engine."""
from typing import Iterable


class TTSError(Exception):
    pass


class TTSEngine:
    name = "base"

    def speak(self, text_chunks: Iterable[str]) -> None:
        """Speak text that arrives piece by piece (a generator or a list).
        Blocks until finished or stop() is called. Raise TTSError on failure
        BEFORE any audio played, so the manager can fall back to another engine."""
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError
