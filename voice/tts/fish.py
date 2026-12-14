"""Fish Audio streaming TTS with per-turn emotional direction."""
import os
import time
from collections.abc import Iterable, Mapping
from typing import Any

from .base import TTSEngine, TTSError
from emotion.voice import VoiceExpressionProfile, fish_direction_stream


class FishTTS(TTSEngine):
    name = "fish"

    def __init__(self, cfg: dict, audio_cfg: dict):
        self.voice_id = cfg["voice_id"]
        self.model = str(cfg.get("model", "s2.1-pro"))
        self.sample_rate = cfg.get("sample_rate", 44100)
        self.latency = cfg.get("latency", "balanced")
        self.device = audio_cfg.get("output_device")
        self.api_key = os.getenv("FISH_API_KEY")
        self._player = None
        self._stream = None
        if not self.api_key:
            raise TTSError("FISH_API_KEY is not set")

    @staticmethod
    def _profile(expression: Mapping[str, Any] | None) -> VoiceExpressionProfile:
        return VoiceExpressionProfile.from_dict(expression)

    def speak(self, text_chunks: Iterable[str], *, expression=None) -> None:
        try:
            from fishaudio import FishAudio
        except ImportError as error:
            raise TTSError(f"fish-audio-sdk 1.x is required: {error}") from error

        try:
            from ..audio.player import PCMPlayer
        except ImportError as error:
            raise TTSError(f"audio playback dependencies are missing: {error}") from error

        profile = self._profile(expression if isinstance(expression, Mapping) else None)
        tagged_chunks = fish_direction_stream(text_chunks, profile)
        client = None
        player = PCMPlayer(self.sample_rate, self.device)
        self._player = player
        started = False
        begin = time.monotonic()
        try:
            client = FishAudio(api_key=self.api_key)
            stream = client.tts.stream_websocket(
                tagged_chunks,
                reference_id=self.voice_id,
                model=self.model,
                format="pcm",
                latency=self.latency,
                speed=profile.speed,
            )
            self._stream = stream
            for audio in stream:
                if player.stopped:
                    break
                if not started:
                    print(
                        f"[voice-latency] fish_first_audio_ms={(time.monotonic()-begin)*1000:.0f}",
                        flush=True,
                    )
                    player.start()
                    started = True
                player.write(audio)
        except Exception as error:
            if not started:
                raise TTSError(f"fish failed before audio playback: {error}") from error
            # A mid-stream failure ends this utterance quietly; replaying it would
            # duplicate already-heard speech and sound unnatural.
        finally:
            stream_close = getattr(self._stream, "close", None)
            if callable(stream_close):
                try:
                    stream_close()
                except Exception:
                    pass
            self._stream = None
            player.close()
            self._player = None
            client_close = getattr(client, "close", None)
            if callable(client_close):
                try:
                    client_close()
                except Exception:
                    pass

    def stop(self) -> None:
        stream_close = getattr(self._stream, "close", None)
        if callable(stream_close):
            try:
                stream_close()
            except Exception:
                pass
        if self._player:
            self._player.stop()
