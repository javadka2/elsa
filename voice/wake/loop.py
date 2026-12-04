"""Runs the mic + wake engine in a background thread — and keeps it alive.

on_wake runs INSIDE this thread, so while ELSA talks/listens the wake detector is
naturally paused and never fights over the microphone.

A service that listens for days must survive things that happen on a Mac:
- the audio stream silently stops (sleep/wake, headset connected or removed)
  -> no frames for a few seconds: the microphone is reopened;
- the wake engine raises on one frame -> logged, the loop keeps going;
- "ELSA is speaking" stays set forever (a reply that never finished)
  -> after a long mute the speech is force-stopped and listening resumes.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import TYPE_CHECKING, Callable

import numpy as np

from .base import WakeEngine

if TYPE_CHECKING:                       # only for annotations: no audio library needed to import this module
    from ..audio.mic import Mic


class WakeLoop:
    def __init__(self, engine: WakeEngine, mic: Mic, on_wake: Callable[[], None],
                 is_speaking: Callable[[], bool], mute_while_speaking=True, *,
                 unstick: Callable[[], None] | None = None,
                 stall_seconds: float = 4.0, stuck_mute_seconds: float = 45.0, peak_window: float = 20.0,
                 silence_seconds: float = 6.0):
        self.engine, self.mic, self.on_wake = engine, mic, on_wake
        self.is_speaking, self.mute, self.unstick = is_speaking, mute_while_speaking, unstick
        self.stall_seconds, self.stuck_mute_seconds, self.peak_window = stall_seconds, stuck_mute_seconds, peak_window
        self.silence_seconds = silence_seconds
        self._zero_since: float | None = None
        self._last_silence_restart = 0.0
        self.last_level = 0
        self._run = threading.Event()
        self._t = None
        self.frames = 0
        self.restarts = 0
        self.errors = 0
        self.last_error = ""
        self.last_frame_at = 0.0
        self._muted_since: float | None = None
        self._scores: deque = deque()          # (time, score) inside the window

    # ---- visibility (shown by /status and by `doctor`) -------------------------
    def stats(self) -> dict:
        now = time.time()
        while self._scores and now - self._scores[0][0] > self.peak_window:
            self._scores.popleft()
        return {
            "alive": bool(self._t and self._t.is_alive()),
            "frames": self.frames,
            "seconds_since_frame": round(now - self.last_frame_at, 1) if self.last_frame_at else None,
            "mic_restarts": self.restarts,
            "errors": self.errors,
            "last_error": self.last_error,
            "recent_peak": round(max((s for _, s in self._scores), default=0.0), 2),
            "muted_for": round(now - self._muted_since, 1) if self._muted_since else 0.0,
            "last_level": self.last_level,
            "digital_silence_for": round(now - self._zero_since, 1) if self._zero_since else 0.0,
        }

    def start(self):
        self._run.set()
        self.last_frame_at = time.time()
        self.mic.start()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def _restart_mic(self, now: float) -> None:
        print("[voice] no audio from the microphone for a few seconds: reopening it", flush=True)
        try:
            self.mic.stop()
        except Exception:
            pass
        try:
            self.mic.start()
            self.restarts += 1
        except Exception as error:
            self.last_error = f"microphone restart failed: {error}"
            print(f"[voice] {self.last_error}", flush=True)
        self.last_frame_at = now            # give the new stream time before the next attempt

    def _loop(self):
        while self._run.is_set():
            frame = self.mic.read()
            now = time.time()
            if frame is None:
                if now - self.last_frame_at > self.stall_seconds:
                    self._restart_mic(now)
                continue
            self.last_frame_at = now
            self.frames += 1

            # A real microphone always has a little noise. Exact zeros for seconds mean macOS is
            # withholding the microphone (typically from a background process whose Terminal was
            # closed): reopen it, and let `doctor` explain the cause.
            self.last_level = int(np.abs(frame).max())
            if self.last_level == 0:
                self._zero_since = self._zero_since or now
                if now - self._zero_since > self.silence_seconds and now - self._last_silence_restart > 30:
                    self._last_silence_restart = now
                    print("[voice] the microphone delivers only digital silence: reopening it", flush=True)
                    self._restart_mic(now)
            else:
                self._zero_since = None

            if self.mute and self.is_speaking():
                if self._muted_since is None:
                    self._muted_since = now
                elif now - self._muted_since > self.stuck_mute_seconds:
                    print("[voice] 'speaking' was stuck for too long: stopping it so the wake word works again", flush=True)
                    self._muted_since = None
                    if self.unstick:
                        try:
                            self.unstick()
                        except Exception as error:
                            print(f"[voice] could not unstick speech: {error}", flush=True)
                continue                      # don't hear ELSA's own voice
            self._muted_since = None

            try:
                woke = self.engine.process(frame)
                score = float(getattr(self.engine, "last_score", 0.0))
                self._scores.append((now, score))
            except Exception as error:
                self.errors += 1
                self.last_error = f"{type(error).__name__}: {error}"[:200]
                if self.errors <= 3:
                    print(f"[voice] wake engine error (continuing): {self.last_error}", flush=True)
                try:
                    self.engine.reset()
                except Exception:
                    pass
                continue

            if woke:
                self.mic.flush()
                try:
                    self.on_wake()
                except Exception as error:
                    print(f"[voice] wake handler error: {error}", flush=True)
                self.mic.flush()
                self.engine.reset()

    def stop(self):
        self._run.clear()
        self.mic.stop()
