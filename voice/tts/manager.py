"""Chooses Fish (online) or the local engine automatically."""
import socket
import threading
import time
from typing import Iterable, List

from .base import TTSEngine, TTSError
from .pronounce import pronounce_stream


class _ReplayStream:
    """Passes chunks through live, but remembers them so a fallback engine
    can replay everything from the start."""

    def __init__(self, source):
        self._src = iter(source)
        self._seen: List[str] = []

    def fresh(self):
        i = 0
        while True:
            if i < len(self._seen):
                yield self._seen[i]
                i += 1
                continue
            try:
                chunk = next(self._src)
            except StopIteration:
                return
            self._seen.append(chunk)


class TTSManager:
    def __init__(self, cfg: dict, audio_cfg: dict):
        self.cfg = cfg
        self.audio_cfg = audio_cfg
        self.check_host = cfg.get("online_check_host", "api.fish.audio")
        self._online_cache = (0.0, False)
        self._current: TTSEngine | None = None
        self._lock = threading.Lock()
        self._serial = threading.Lock()      # one voice at a time
        self.speaking = threading.Event()

    def _online(self) -> bool:
        ts, val = self._online_cache
        if time.time() - ts < 15:
            return val
        try:
            socket.create_connection((self.check_host, 443), timeout=1.5).close()
            val = True
        except OSError:
            val = False
        self._online_cache = (time.time(), val)
        return val

    def _build(self, name: str) -> TTSEngine:
        if name == "fish":
            from .fish import FishTTS
            return FishTTS(self.cfg["fish"], self.audio_cfg)
        from .local_say import SayTTS
        return SayTTS(self.cfg["local"])

    def speak(self, text_chunks: Iterable[str]) -> str:
        """Returns the name of the engine that spoke."""
        with self._serial:
            return self._speak(text_chunks)

    def _speak(self, text_chunks: Iterable[str]) -> str:
        stream = _ReplayStream(pronounce_stream(text_chunks, self.cfg.get("pronunciations")))      # live streaming, replayable on fallback
        order = list(self.cfg.get("engine_order", ["fish", "local"]))
        # Do not perform a separate blocking TCP preflight before each speech.
        # Fish itself is the authoritative connection check; existing fallback
        # handles failures before any audio plays.

        self.speaking.set()
        try:
            last_err = None
            for name in order:
                try:
                    engine = self._build(name)
                    with self._lock:
                        self._current = engine
                    engine.speak(stream.fresh())
                    return engine.name
                except TTSError as e:
                    last_err = e
                    print(f"[voice] {name} unavailable: {e}")
            raise TTSError(f"all engines failed: {last_err}")
        finally:
            with self._lock:
                self._current = None
            self.speaking.clear()

    def reset(self):
        """Stop whatever is playing and clear the 'speaking' flag (used when it got stuck)."""
        self.stop()
        self.speaking.clear()

    def stop(self):
        with self._lock:
            if self._current:
                self._current.stop()
