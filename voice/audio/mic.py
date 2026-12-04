"""Microphone input as 16 kHz mono int16 frames."""
import queue
import numpy as np
import sounddevice as sd


class Mic:
    def __init__(self, rate=16000, frame_ms=80, device=None):
        self.rate = rate
        self.frame = int(rate * frame_ms / 1000)
        self.device = device
        self._q: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=50)
        self._stream = None

    def _cb(self, indata, frames, time_info, status):
        try:
            self._q.put_nowait(indata[:, 0].copy())
        except queue.Full:
            pass  # drop frames rather than lag

    def start(self):
        self._stream = sd.InputStream(
            samplerate=self.rate, channels=1, dtype="int16",
            blocksize=self.frame, device=self.device, callback=self._cb,
        )
        self._stream.start()

    def read(self, timeout=1.0):
        try:
            return self._q.get(timeout=timeout)
        except queue.Empty:
            return None

    def flush(self):
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except queue.Empty:
                break

    def stop(self):
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None
