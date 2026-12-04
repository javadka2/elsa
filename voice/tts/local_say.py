"""Offline fallback using the macOS `say` command (no RAM, no downloads).
English is fine. macOS has no Persian voice, so Persian text falls back to
the configured say_voice_fa (empty = skipped with a warning). For real offline
Persian, add a Piper engine here later."""
import re
import subprocess
from typing import Iterable

from .base import TTSEngine, TTSError

_PERSIAN = re.compile(r"[\u0600-\u06FF]")


class SayTTS(TTSEngine):
    name = "local-say"

    def __init__(self, cfg: dict):
        self.voice_en = cfg.get("say_voice_en", "Samantha")
        self.voice_fa = cfg.get("say_voice_fa", "")
        self._proc = None
        self._stopped = False

    def speak(self, text_chunks: Iterable[str]) -> None:
        self._stopped = False
        buf = ""
        for chunk in text_chunks:
            buf += chunk
            # speak whole sentences as they complete
            while True:
                m = re.search(r"[.!?؟\n]\s", buf)
                if not m:
                    break
                self._say(buf[: m.end()].strip())
                buf = buf[m.end():]
                if self._stopped:
                    return
        if buf.strip() and not self._stopped:
            self._say(buf.strip())

    def _say(self, sentence: str):
        if not sentence:
            return
        voice = self.voice_fa if _PERSIAN.search(sentence) else self.voice_en
        if _PERSIAN.search(sentence) and not voice:
            print("[voice] offline Persian TTS not available yet, skipped a sentence")
            return
        cmd = ["say"] + (["-v", voice] if voice else []) + [sentence]
        try:
            self._proc = subprocess.Popen(cmd)
            self._proc.wait()
        except FileNotFoundError:
            raise TTSError("`say` not found (not macOS?)")

    def stop(self) -> None:
        self._stopped = True
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
