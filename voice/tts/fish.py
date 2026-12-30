"""Fish Audio streaming TTS with per-turn emotional direction."""
import itertools
import os
import time
from collections.abc import Iterable, Mapping
from typing import Any

from .base import TTSEngine, TTSError
from emotion.voice import LiveVoiceExpression, VoiceExpressionProfile, fish_direction_stream


def _is_persian_text(text: str) -> bool:
    """Choose the TTS language from the first complete spoken sentence."""
    def is_persian_letter(char: str) -> bool:
        codepoint = ord(char)
        return (
            0x0600 <= codepoint <= 0x06FF
            or 0x0750 <= codepoint <= 0x077F
            or 0x08A0 <= codepoint <= 0x08FF
        )

    persian_letters = sum(1 for char in text if char.isalpha() and is_persian_letter(char))
    latin_letters = sum(1 for char in text if char.isascii() and char.isalpha())
    return persian_letters > latin_letters


class FishTTS(TTSEngine):
    name = "fish"

    def __init__(self, cfg: dict, audio_cfg: dict):
        self.voice_id = cfg["voice_id"]
        # Keep the existing English model unchanged. Persian uses the free S3 Pro
        # evaluation tier validated with this exact shared Fish voice ID.
        self.model = str(cfg.get("model", "s2.1-pro"))
        self.model_fa = str(cfg.get("model_fa", "s3-pro-free"))
        self.language_fa = str(cfg.get("language_fa", "fa"))
        self.sample_rate = cfg.get("sample_rate", 44100)
        self.latency = cfg.get("latency", "balanced")
        self.device = audio_cfg.get("output_device")
        self.api_key = os.getenv("FISH_API_KEY")
        self._player = None
        self._stream = None
        if not self.api_key:
            raise TTSError("FISH_API_KEY is not set")

    @staticmethod
    def _profile(expression: Mapping[str, Any] | LiveVoiceExpression | None) -> VoiceExpressionProfile:
        if isinstance(expression, LiveVoiceExpression):
            profile, _ = expression.snapshot()
            return profile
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

        profile = self._profile(
            expression if isinstance(expression, (Mapping, LiveVoiceExpression)) else None
        )

        # Peek only the first complete sentence (the manager primes this stream
        # before calling the engine), then replay it into Fish unchanged. This
        # keeps language selection from buffering the full reply or adding an
        # extra model request/LLM latency.
        chunks = iter(text_chunks)
        try:
            first_chunk = next(chunks)
        except StopIteration:
            return
        is_persian = _is_persian_text(str(first_chunk or ""))
        language = self.language_fa if is_persian else None
        model = self.model_fa if is_persian else self.model
        # Keep the live source connected: later sentence chunks can carry
        # a new direction tag if the bridge updates the emotional state mid-reply.
        direction_source = expression if isinstance(expression, LiveVoiceExpression) else profile
        tagged_chunks = fish_direction_stream(
            itertools.chain((first_chunk,), chunks), direction_source
        )
        client = None
        player = PCMPlayer(self.sample_rate, self.device)
        self._player = player
        started = False
        begin = time.monotonic()
        try:
            client = FishAudio(api_key=self.api_key)
            stream_kwargs = {
                "reference_id": self.voice_id,
                "model": model,
                "format": "pcm",
                "speed": profile.speed,
            }
            # The free S3 Pro evaluation tier requires latency to be omitted.
            # Paid and existing English routes keep the configured latency.
            if model != "s3-pro-free":
                stream_kwargs["latency"] = self.latency
            # English keeps its previous auto-detected path; explicitly set
            # Persian so S3 Pro uses its Persian text normalization.
            if language:
                stream_kwargs["language"] = language
            print(
                f"[voice] fish_language={'fa' if is_persian else 'auto'} model={model}",
                flush=True,
            )
            stream = client.tts.stream_websocket(tagged_chunks, **stream_kwargs)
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


class FishPersianFallbackTTS(FishTTS):
    """Second chance for Persian when the free S3 Pro tier fails before any audio.

    The free tier is documented as slower, less reliable and without uptime
    guarantees. Without this engine a failure silently fell through to macOS say,
    which has no Persian voice, and the reply was skipped. English text is left to
    the primary engine (this one declines it at once).
    """
    name = "fish-fa-fallback"

    def __init__(self, cfg: dict, audio_cfg: dict):
        super().__init__(cfg, audio_cfg)
        self.model_fa = str(cfg.get("model_fa_fallback", "s2.1-pro"))
        self.language_fa = ""       # older models take no explicit language: keep auto-detect

    def speak(self, text_chunks: Iterable[str], *, expression=None) -> None:
        chunks = iter(text_chunks)
        try:
            first = next(chunks)
        except StopIteration:
            return
        if not _is_persian_text(str(first or "")):
            raise TTSError("Persian fallback is not needed for this text")
        print(f"[voice] Persian retry with model={self.model_fa}", flush=True)
        super().speak(itertools.chain((first,), chunks), expression=expression)
