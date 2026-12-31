"""Cloud speech-to-text through ELSA's local /stt route (Groq Whisper).

The voice service never sees the Groq key or the VPN proxy: it posts the recorded
WAV to the running ELSA process on this machine, which does the Groq call.
Nothing needs to be installed here (standard library only) and no model is loaded,
so this costs no RAM.
"""
from __future__ import annotations

import io
import json
import re
import urllib.error
import urllib.request
import wave

import numpy as np

from .base import STTEngine

# Whisper invents these on near-silence; a real command is never exactly one of them.
_HALLUCINATIONS = re.compile(
    r"(?i)^\W*(?:thanks?\s+for\s+watching|thank\s+you\s+for\s+watching|please\s+subscribe|subtitles?\s+by[^.]*|"
    r"amara\.org[^.]*|you|bye|"
    r"ممنون\s+که\s+تماشا\s+کردید|زیرنویس[^.]*|اشتراک\s+بگیرید|لطفا\s+مشترک\s+شوید)\W*$"
)


class STTError(RuntimeError):
    pass


def to_wav_bytes(audio: np.ndarray, sample_rate: int = 16000) -> bytes:
    """float32 mono in [-1, 1] -> 16-bit PCM WAV."""
    pcm = (np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0) * 32767.0).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())
    return buffer.getvalue()


def clean_transcript(text: str) -> str:
    text = " ".join(str(text or "").split())
    if len(text) < 2 or _HALLUCINATIONS.match(text):
        return ""
    return text


class ElsaCloudSTT(STTEngine):
    name = "cloud"

    def __init__(self, cfg: dict):
        self.url = str(cfg.get("url") or "http://127.0.0.1:8765/stt")
        self.timeout = float(cfg.get("timeout_seconds", 12))
        self.language = cfg.get("language") or None

    def transcribe(self, audio: np.ndarray, sample_rate: int = 16000) -> str:
        url = self.url + (f"?lang={self.language}" if self.language else "")
        request = urllib.request.Request(url, data=to_wav_bytes(audio, sample_rate), method="POST",
                                         headers={"Content-Type": "audio/wav"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            raise STTError(f"cloud STT refused the audio (HTTP {error.code})") from error
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            raise STTError(f"cloud STT unreachable ({type(error).__name__})") from error
        text = clean_transcript(payload.get("text", ""))
        print(f"[voice] heard (cloud): {text}", flush=True)
        return text
