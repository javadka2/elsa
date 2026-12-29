"""Offline fallback using macOS `say`; applies subtle pacing only."""
import re
import subprocess
from collections.abc import Iterable, Mapping
from typing import Any

from .base import TTSEngine, TTSError
from emotion.voice import LiveVoiceExpression
from emotion.vocal import strip_cues

_PERSIAN = re.compile(r"[\u0600-\u06FF]")


class SayTTS(TTSEngine):
    name = "local-say"

    def __init__(self, cfg: dict):
        self.voice_en = cfg.get("say_voice_en", "Samantha")
        self.voice_fa = cfg.get("say_voice_fa", "")
        self.base_rate = int(cfg.get("say_rate", 175))
        self._proc = None
        self._stopped = False

    def speak(
        self,
        text_chunks: Iterable[str],
        *,
        expression: Mapping[str, Any] | LiveVoiceExpression | None = None,
    ) -> None:
        self._stopped = False

        def current_rate() -> int:
            if isinstance(expression, LiveVoiceExpression):
                profile, _ = expression.snapshot()
                speed = profile.speed
            elif isinstance(expression, Mapping):
                try:
                    speed = float(expression.get("speed", 1.0))
                except (TypeError, ValueError):
                    speed = 1.0
            else:
                speed = 1.0
            speed = max(0.94, min(1.06, speed))
            return max(100, min(300, round(self.base_rate * speed)))

        if isinstance(expression, LiveVoiceExpression):
            # The live path receives one cleaned sentence per chunk.
            for chunk in text_chunks:
                sentence = str(chunk or "").strip()
                if sentence:
                    self._say(sentence, current_rate())
                if self._stopped:
                    return
            return

        buf = ""
        for chunk in text_chunks:
            buf += chunk
            # Speak whole sentences as they complete; a live profile can alter
            # the rate of the next sentence without restarting the process.
            while True:
                match = re.search(r"[.!?؟\n]\s", buf)
                if not match:
                    break
                self._say(buf[: match.end()].strip(), current_rate())
                buf = buf[match.end():]
                if self._stopped:
                    return
        if buf.strip() and not self._stopped:
            self._say(buf.strip(), current_rate())

    def _say(self, sentence: str, rate: int):
        sentence = strip_cues(sentence).strip()      # macOS say cannot make laughs or kisses
        if not sentence:
            return
        voice = self.voice_fa if _PERSIAN.search(sentence) else self.voice_en
        if _PERSIAN.search(sentence) and not voice:
            print("[voice] offline Persian TTS not available yet, skipped a sentence")
            return
        cmd = ["say", "-r", str(rate)] + (["-v", voice] if voice else []) + [sentence]
        try:
            self._proc = subprocess.Popen(cmd)
            self._proc.wait()
        except FileNotFoundError:
            raise TTSError("`say` not found (not macOS?)")

    def stop(self) -> None:
        self._stopped = True
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
