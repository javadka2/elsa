"""Offline speech-to-text with faster-whisper (CPU, int8). Persian + English.

The model is loaded lazily on first use (not at startup) so the always-on
service stays light until you actually talk to ELSA."""
import gc
import threading

import numpy as np

from .base import STTEngine


class WhisperSTT(STTEngine):
    name = "faster-whisper"

    def __init__(self, cfg: dict):
        self.size = cfg.get("model", "small")
        self.compute_type = cfg.get("compute_type", "int8")
        self.language = cfg.get("language")        # None = auto-detect, or "fa" / "en"
        self._model = None
        self.unload_after = float(cfg.get("unload_after_seconds", 300) or 0)
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None

    def _load(self):
        if self._model is None:
            from faster_whisper import WhisperModel
            print(f"[voice] loading STT model '{self.size}' (first use may download it)")
            self._model = WhisperModel(self.size, device="cpu", compute_type=self.compute_type)

    def _schedule_unload(self) -> None:
        if self.unload_after <= 0:
            return
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self.unload_after, self.unload)
            self._timer.daemon = True
            self._timer.start()

    def unload(self) -> None:
        """Drop the model so its RAM is returned after a quiet period (reloads on next use)."""
        with self._lock:
            if self._model is not None:
                self._model = None
                gc.collect()
                print("[voice] STT model unloaded after idle (memory freed)", flush=True)

    def transcribe(self, audio: np.ndarray, sample_rate: int = 16000) -> str:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()          # never unload in the middle of a request
        self._load()
        try:
            return self._transcribe(audio)
        finally:
            self._schedule_unload()

    def _transcribe(self, audio: np.ndarray) -> str:
        segments, info = self._model.transcribe(
            audio.astype(np.float32),
            language=self.language,
            vad_filter=True,
            beam_size=1,
            condition_on_previous_text=False,
        )
        text = " ".join(s.text.strip() for s in segments).strip()
        print(f"[voice] heard ({info.language}): {text}")
        return text
