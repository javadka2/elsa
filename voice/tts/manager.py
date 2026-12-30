"""Chooses Fish (online) or the local engine automatically."""
import socket
import threading
import time
from collections.abc import Mapping
from typing import Any, Iterable, List

from .base import TTSEngine, TTSError
from .pronounce import pronounce_stream
from emotion.voice import LiveVoiceExpression, hold_final_sentence


class _ReplayStream:
    """Pass text through live while remembering it for safe engine fallback."""

    def __init__(self, source):
        self._src = iter(source)
        self._seen: List[str] = []

    def prime(self):
        """Read the first speakable chunk so the matching turn profile is ready."""
        if self._seen:
            return self._seen[0]
        try:
            first = next(self._src)
        except StopIteration:
            return None
        self._seen.append(first)
        return first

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


def _normalise_expression(expression: Any) -> Mapping[str, Any] | LiveVoiceExpression | None:
    if callable(expression):
        expression = expression()
    if isinstance(expression, LiveVoiceExpression):
        return expression
    if hasattr(expression, "to_dict"):
        expression = expression.to_dict()
    return expression if isinstance(expression, Mapping) else None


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
        if name == "fish_fa_fallback":
            from .fish import FishPersianFallbackTTS
            return FishPersianFallbackTTS(self.cfg["fish"], self.audio_cfg)
        from .local_say import SayTTS
        return SayTTS(self.cfg["local"])

    def speak(self, text_chunks: Iterable[str], *, expression: Any = None) -> str:
        """Speak a text stream using the profile belonging to this reply turn."""
        with self._serial:
            return self._speak(text_chunks, expression=expression)

    def _speak(self, text_chunks: Iterable[str], *, expression: Any = None) -> str:
        # Resolve the expression source before priming. A LiveVoiceExpression
        # remains shared with the bridge so updates can reach the active TTS.
        if expression is None:
            expression = getattr(text_chunks, "voice_expression", None)
        profile = _normalise_expression(expression)
        live_expression = profile if isinstance(profile, LiveVoiceExpression) else None
        spoken_chunks = hold_final_sentence(
            pronounce_stream(
                text_chunks,
                self.cfg.get("pronunciations"),
                preserve_chunks=live_expression is not None,
            ),
            live_expression,
        )
        stream = _ReplayStream(spoken_chunks)
        first = stream.prime()
        if first is None:
            return "silent"

        order = list(self.cfg.get("engine_order", ["fish", "local"]))
        self.speaking.set()
        try:
            last_err = None
            for name in order:
                try:
                    engine = self._build(name)
                    with self._lock:
                        self._current = engine
                    engine.speak(stream.fresh(), expression=profile)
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
        """Stop whatever is playing and clear the 'speaking' flag."""
        self.stop()
        self.speaking.clear()

    def stop(self):
        with self._lock:
            if self._current:
                self._current.stop()
