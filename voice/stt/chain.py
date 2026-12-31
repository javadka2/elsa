"""Try engines in order; remember a failing one for a while so each sentence is not delayed."""
from __future__ import annotations

import time

import numpy as np

from .base import STTEngine


class ChainSTT(STTEngine):
    name = "chain"

    def __init__(self, engines: list[STTEngine], cooldown_seconds: float = 60.0, clock=time.monotonic):
        if not engines:
            raise ValueError("ChainSTT needs at least one engine")
        self.engines = list(engines)
        self.cooldown = float(cooldown_seconds)
        self._clock = clock
        self._skip_until: dict[int, float] = {}

    def transcribe(self, audio: np.ndarray, sample_rate: int = 16000) -> str:
        last_error: Exception | None = None
        for index, engine in enumerate(self.engines):
            is_last = index == len(self.engines) - 1
            if not is_last and self._skip_until.get(index, 0.0) > self._clock():
                continue
            try:
                return engine.transcribe(audio, sample_rate)
            except Exception as error:
                last_error = error
                if not is_last:
                    self._skip_until[index] = self._clock() + self.cooldown
                    print(f"[voice] STT {engine.name} failed ({error}); using {self.engines[index + 1].name} "
                          f"for the next {self.cooldown:.0f}s", flush=True)
        raise last_error if last_error else RuntimeError("no STT engine available")
