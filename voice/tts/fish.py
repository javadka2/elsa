"""Fish Audio streaming TTS (online). Uses the official Python SDK."""
import os
import time
from typing import Iterable

from .base import TTSEngine, TTSError
from ..audio.player import PCMPlayer


class FishTTS(TTSEngine):
    name = "fish"

    def __init__(self, cfg: dict, audio_cfg: dict):
        self.voice_id = cfg["voice_id"]
        self.sample_rate = cfg.get("sample_rate", 44100)
        self.latency = cfg.get("latency", "balanced")
        self.device = audio_cfg.get("output_device")
        self.api_key = os.getenv("FISH_API_KEY")
        self._player = None
        if not self.api_key:
            raise TTSError("FISH_API_KEY is not set")

    def speak(self, text_chunks: Iterable[str]) -> None:
        try:
            from fish_audio_sdk import WebSocketSession, TTSRequest
        except ImportError as e:
            raise TTSError(f"fish-audio-sdk missing: {e}")

        req = TTSRequest(
            text="",                      # empty on purpose: text comes from the stream
            reference_id=self.voice_id,
            format="pcm",
            latency=self.latency,
        )
        player = PCMPlayer(self.sample_rate, self.device)
        self._player = player
        started = False
        begin = time.monotonic()
        try:
            with WebSocketSession(self.api_key) as ws:
                for audio in ws.tts(req, text_chunks):
                    if player.stopped:
                        break
                    if not started:
                        print(f"[voice-latency] fish_first_audio_ms={(time.monotonic()-begin)*1000:.0f}", flush=True)
                        player.start()
                        started = True
                    player.write(audio)
        except Exception as e:
            if not started:                 # nothing played yet -> safe to fall back
                raise TTSError(f"fish failed: {e}")
            # failed mid-sentence: just end quietly
        finally:
            player.close()
            self._player = None

    def stop(self) -> None:
        if self._player:
            self._player.stop()
