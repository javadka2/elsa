"""Streaming PCM playback with instant stop."""
import threading
import numpy as np
import sounddevice as sd


class PCMPlayer:
    def __init__(self, sample_rate=44100, device=None):
        self.sample_rate = sample_rate
        self.device = device
        self._stop = threading.Event()
        self._stream = None

    def start(self):
        self._stop.clear()
        self._stream = sd.RawOutputStream(
            samplerate=self.sample_rate, channels=1, dtype="int16", device=self.device
        )
        self._stream.start()

    def write(self, pcm_bytes: bytes):
        if self._stop.is_set() or not self._stream:
            return
        # keep each write even-sized (int16)
        if len(pcm_bytes) % 2:
            pcm_bytes = pcm_bytes[:-1]
        self._stream.write(pcm_bytes)

    def stop(self):
        self._stop.set()
        self.close()

    def close(self):
        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

    @property
    def stopped(self):
        return self._stop.is_set()
