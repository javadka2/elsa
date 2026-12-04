import numpy as np


class STTEngine:
    name = "base"

    def transcribe(self, audio: np.ndarray, sample_rate: int = 16000) -> str:
        """audio: float32 mono in [-1, 1]. Returns the recognized text ('' if none)."""
        raise NotImplementedError
