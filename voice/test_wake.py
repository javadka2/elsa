"""Run from the ELSA-full folder:  python3 -m voice.test_wake"""
import numpy as np

from voice.wake.oww import WARMUP_FRAMES, OpenWakeWord


class FakeModel:
    def __init__(self, score):
        self.score, self.resets = score, 0

    def predict(self, frame):
        return {"alexa": self.score}

    def reset(self):
        self.resets += 1


def make(score, hits=1):
    engine = OpenWakeWord.__new__(OpenWakeWord)         # skip loading the real model
    engine.threshold, engine._cooldown, engine._warmup, engine.m = 0.5, 0, WARMUP_FRAMES, FakeModel(score)
    engine.hits_required, engine._hits, engine.last_score = hits, 0, 0.0
    return engine


FRAME = np.zeros(1280, dtype=np.int16)


def test_start_up_noise_cannot_trigger_the_wake_word():
    engine = make(0.9)                                   # a score that would normally trigger
    early = [engine.process(FRAME) for _ in range(WARMUP_FRAMES)]
    assert not any(early)
    assert engine.process(FRAME) is True                 # after warm-up it works as before


def test_reset_warms_up_again_and_cooldown_still_applies():
    engine = make(0.9)
    for _ in range(WARMUP_FRAMES):
        engine.process(FRAME)
    assert engine.process(FRAME) is True
    assert engine.process(FRAME) is False                # cooldown: one word = one trigger
    engine.reset()
    assert engine.m.resets >= 1 and engine._warmup == WARMUP_FRAMES



class Scripted(FakeModel):
    """Returns a different score for each frame."""
    def __init__(self, scores):
        super().__init__(0.0)
        self.scores = list(scores)

    def predict(self, frame):
        return {"alexa": self.scores.pop(0) if self.scores else 0.0}


def run_scores(scores, hits):
    engine = make(0.0, hits)
    engine._warmup = 0
    engine.m = Scripted(scores)
    return [engine.process(FRAME) for _ in scores]


def test_a_single_noise_spike_does_not_wake_but_a_sustained_word_does():
    assert not any(run_scores([0.0, 0.9, 0.0, 0.0, 0.8, 0.0], hits=2))        # isolated spikes
    assert run_scores([0.0, 0.7, 0.9, 0.8, 0.0], hits=2) == [False, False, True, False, False]
    assert run_scores([0.9], hits=1) == [True]                                   # hits_required=1 keeps the old behaviour
    assert not any(run_scores([0.9, 0.2, 0.9, 0.2, 0.9], hits=2))                # not consecutive: the count resets


if __name__ == "__main__":
    test_start_up_noise_cannot_trigger_the_wake_word()
    print("ok test_start_up_noise_cannot_trigger_the_wake_word")
    test_reset_warms_up_again_and_cooldown_still_applies()
    print("ok test_reset_warms_up_again_and_cooldown_still_applies")
    test_a_single_noise_spike_does_not_wake_but_a_sustained_word_does()
    print("ok test_a_single_noise_spike_does_not_wake_but_a_sustained_word_does")
    print("voice wake tests passed")
