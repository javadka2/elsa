"""Run from the ELSA-full folder:  python3 -m voice.test_loop"""
import threading
import time

import numpy as np

from voice.bridge.listener import STREAM_IDLE_SECONDS, ChatSpeaker, _Stream
import voice.bridge.listener as listener
from voice.wake.loop import WakeLoop

FRAME = np.zeros(1280, dtype=np.int16)


class FakeMic:
    def __init__(self, frames, delay=0.0):
        self.frames, self.starts, self.stops, self.delay = list(frames), 0, 0, delay

    def start(self):
        self.starts += 1

    def stop(self):
        self.stops += 1

    def flush(self):
        pass

    def read(self, timeout=1.0):
        if self.frames:
            time.sleep(self.delay)                         # a real microphone delivers a frame every 80 ms
            return self.frames.pop(0)
        time.sleep(0.01)
        return None


class Engine:
    def __init__(self, behaviour):
        self.behaviour, self.calls, self.last_score, self.resets = behaviour, 0, 0.0, 0

    def process(self, frame):
        self.calls += 1
        return self.behaviour(self.calls)

    def reset(self):
        self.resets += 1


def run_loop(loop, seconds=0.6):
    loop.start()
    time.sleep(seconds)
    loop.stop()


def test_an_engine_error_does_not_kill_the_loop():
    def behaviour(n):
        if n == 2:
            raise RuntimeError("bad frame")
        return n == 5
    woke = []
    engine = Engine(behaviour)
    loop = WakeLoop(engine, FakeMic([FRAME] * 8), lambda: woke.append(1), lambda: False)
    run_loop(loop)
    assert loop.errors == 1 and "bad frame" in loop.last_error
    assert engine.calls >= 6 and woke == [1]               # kept going and still woke up later


def test_a_silent_stream_gets_the_microphone_reopened():
    mic = FakeMic([FRAME] * 2)                             # two frames, then nothing: the stream died
    loop = WakeLoop(Engine(lambda n: False), mic, lambda: None, lambda: False, stall_seconds=0.15)
    run_loop(loop, 0.8)
    assert loop.restarts >= 1 and mic.starts >= 2 and mic.stops >= 1


def test_speech_stuck_on_forever_is_released():
    mic = FakeMic([FRAME] * 300, delay=0.01)
    state = {"speaking": True, "unstuck": 0}

    def unstick():
        state["speaking"] = False
        state["unstuck"] += 1
    loop = WakeLoop(Engine(lambda n: n >= 3), mic, lambda: state.setdefault("woke", True),
                    lambda: state["speaking"], unstick=unstick, stuck_mute_seconds=0.1)
    run_loop(loop, 1.0)
    assert state["unstuck"] == 1 and state.get("woke") is True   # muted, released, then the word worked


def test_exact_digital_silence_reopens_the_microphone():
    mic = FakeMic([FRAME] * 200, delay=0.01)                  # FRAME is all zeros
    loop = WakeLoop(Engine(lambda n: False), mic, lambda: None, lambda: False, silence_seconds=0.1)
    run_loop(loop, 0.8)
    assert loop.restarts >= 1
    assert loop.stats()["digital_silence_for"] >= 0.0 and loop.last_level == 0


def test_noise_is_not_mistaken_for_silence():
    noisy = (np.random.randn(1280) * 50).astype(np.int16)
    mic = FakeMic([noisy] * 100, delay=0.005)
    loop = WakeLoop(Engine(lambda n: False), mic, lambda: None, lambda: False, silence_seconds=0.1)
    run_loop(loop, 0.5)
    assert loop.restarts == 0 and loop.last_level > 0


def test_loop_reports_its_health():
    loop = WakeLoop(Engine(lambda n: False), FakeMic([FRAME] * 5), lambda: None, lambda: False)
    run_loop(loop, 0.3)
    stats = loop.stats()
    assert stats["frames"] == 5 and stats["errors"] == 0 and stats["mic_restarts"] == 0


def test_a_reply_that_never_finishes_does_not_block_speech_forever():
    saved = listener.STREAM_IDLE_SECONDS
    listener.STREAM_IDLE_SECONDS = 0.2
    try:
        stream = _Stream()
        stream.put("half a sentence")
        started = time.time()
        assert "".join(stream.iterate()) == "half a sentence"    # no done/close ever arrives
        assert time.time() - started < 2
    finally:
        listener.STREAM_IDLE_SECONDS = saved


def test_losing_the_connection_closes_open_replies():
    speaker = ChatSpeaker("ws://x", lambda chunks: None, lambda: None, {})
    speaker.handle({"type": "chunk", "id": "ui-1", "text": "Hel"})
    stream = speaker._sessions["ui-1"]
    assert not stream.closed
    speaker._close_all()
    assert stream.closed and not speaker._sessions


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("voice loop tests passed")
