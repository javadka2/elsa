"""Offline speech-to-text with faster-whisper (CPU, int8). Persian + English.

The model is loaded lazily on first use (not at startup) so the always-on
service stays light until you actually talk to ELSA."""
import numpy as np

from .base import STTEngine


class WhisperSTT(STTEngine):
    name = "faster-whisper"

    def __init__(self, cfg: dict):
        self.size = cfg.get("model", "small")
        self.compute_type = cfg.get("compute_type", "int8")
        self.language = cfg.get("language")        # None = auto-detect, or "fa" / "en"
        self._model = None

    def _load(self):
        if self._model is None:
            from faster_whisper import WhisperModel
            print(f"[voice] loading STT model '{self.size}' (first use may download it)")
            self._model = WhisperModel(self.size, device="cpu", compute_type=self.compute_type)

    def transcribe(self, audio: np.ndarray, sample_rate: int = 16000) -> str:
        self._load()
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
