"""Offline wake word with openWakeWord (light, CPU only).

model: a built-in name (e.g. 'hey_jarvis') OR a path to a custom .onnx/.tflite
trained for 'Alexa' / 'الکسا'. See README for how to train a custom one."""
import os
import numpy as np

from .base import WakeEngine


WARMUP_FRAMES = 20          # 20 x 80 ms: the model's audio buffers need ~1.6 s before scores mean anything


class OpenWakeWord(WakeEngine):
    def __init__(self, cfg: dict):
        import openwakeword
        from openwakeword.model import Model

        self.threshold = float(cfg.get("threshold", 0.55))
        # A spoken word keeps the score high for several 80 ms frames; a noise spike is one frame.
        self.hits_required = max(1, int(cfg.get("hits_required", 2)))
        self._hits = 0
        model = cfg.get("model", "hey_jarvis")
        try:
            openwakeword.utils.download_models()   # no-op if already present
        except Exception:
            pass                                    # offline is fine once downloaded
        if os.path.exists(model):
            self.m = Model(wakeword_models=[model])
        else:
            self.m = Model(wakeword_models=[model])
        self._cooldown = 0
        self._warmup = WARMUP_FRAMES
        self.last_score = 0.0

    def process(self, frame) -> bool:
        scores = self.m.predict(np.asarray(frame, dtype=np.int16))
        self.last_score = float(max(scores.values())) if scores else 0.0
        if self._warmup > 0:                   # feed the model, but never trigger on start-up noise
            self._warmup -= 1
            return False
        if self._cooldown > 0:
            self._cooldown -= 1
            return False
        if self.last_score >= self.threshold:
            self._hits += 1
            if self._hits >= self.hits_required:
                self._hits = 0
                self._cooldown = 15      # ~1.2 s so one word = one trigger
                self.m.reset()
                return True
        else:
            self._hits = 0               # the score dropped: it was a spike, not the word
        return False

    def reset(self):
        self.m.reset()
        self._warmup = WARMUP_FRAMES
        self._hits = 0
