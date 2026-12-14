from datetime import datetime, timedelta, timezone
import unittest

from emotion import Emotion, EmotionAssessment, EmotionEngine


BASE_TIME = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)


class EmotionEngineTests(unittest.TestCase):
    def test_moderately_positive_message_causes_gradual_change(self):
        engine = EmotionEngine(updated_at=BASE_TIME)
        before = engine.snapshot(now=BASE_TIME).value(Emotion.JOY)

        after = engine.observe(
            EmotionAssessment(
                signals={Emotion.JOY: 0.7},
                confidence=0.9,
                salience=1.0,
                cause="A warm, encouraging message",
            ),
            now=BASE_TIME,
        )

        self.assertAlmostEqual(before, 50.0)
        self.assertAlmostEqual(after.value(Emotion.JOY), 55.04, places=2)
        self.assertEqual(after.last_cause, "A warm, encouraging message")

    def test_small_signal_has_small_effect(self):
        engine = EmotionEngine(updated_at=BASE_TIME)
        snapshot = engine.observe(
            EmotionAssessment(
                signals={Emotion.JOY: 0.2},
                confidence=0.6,
                salience=0.5,
            ),
            now=BASE_TIME,
        )
        self.assertLess(snapshot.value(Emotion.JOY) - 50.0, 1.0)
        self.assertGreater(snapshot.value(Emotion.JOY), 50.0)

    def test_values_are_bounded(self):
        engine = EmotionEngine(
            initial_values={Emotion.JOY: 99.0, Emotion.ANGER: 1.0},
            updated_at=BASE_TIME,
        )
        engine.observe(
            EmotionAssessment(
                signals={Emotion.JOY: 1.0, Emotion.ANGER: -1.0},
                confidence=1.0,
                salience=1.0,
            ),
            now=BASE_TIME,
        )
        snapshot = engine.snapshot(now=BASE_TIME)
        self.assertLessEqual(snapshot.value(Emotion.JOY), 100.0)
        self.assertGreaterEqual(snapshot.value(Emotion.ANGER), 0.0)

    def test_decay_moves_values_toward_baseline(self):
        engine = EmotionEngine(
            initial_values={Emotion.JOY: 90.0},
            updated_at=BASE_TIME,
        )
        snapshot = engine.snapshot(now=BASE_TIME + timedelta(hours=10))
        self.assertAlmostEqual(snapshot.value(Emotion.JOY), 70.0, delta=0.1)

    def test_time_cannot_move_backwards(self):
        engine = EmotionEngine(updated_at=BASE_TIME)
        with self.assertRaises(ValueError):
            engine.snapshot(now=BASE_TIME - timedelta(seconds=1))

    def test_repair_reduces_hurt_and_resentment_gradually(self):
        engine = EmotionEngine(
            initial_values={Emotion.HURT: 70.0, Emotion.RESENTMENT: 75.0},
            updated_at=BASE_TIME,
        )
        before = engine.snapshot(now=BASE_TIME)
        after = engine.observe(
            EmotionAssessment(
                confidence=1.0,
                salience=1.0,
                repair_quality=0.8,
                cause="A sincere apology with accountability",
            ),
            now=BASE_TIME,
        )
        self.assertLess(after.value(Emotion.HURT), before.value(Emotion.HURT))
        self.assertLess(after.value(Emotion.RESENTMENT), before.value(Emotion.RESENTMENT))
        self.assertGreater(after.value(Emotion.TRUST), before.value(Emotion.TRUST))

    def test_sulking_is_a_relational_mode_with_bounded_teasing(self):
        engine = EmotionEngine(
            initial_values={Emotion.HURT: 65.0, Emotion.RESENTMENT: 80.0},
            updated_at=BASE_TIME,
        )
        snapshot = engine.snapshot(now=BASE_TIME)
        self.assertEqual(snapshot.relational_mode, "sulking")
        self.assertEqual(snapshot.response_profile.tone, "reserved")
        self.assertLessEqual(snapshot.response_profile.teasing, 22.0)
        self.assertGreaterEqual(snapshot.response_profile.brevity, 58.0)

    def test_state_can_be_exported_and_restored(self):
        engine = EmotionEngine(updated_at=BASE_TIME)
        engine.observe(
            EmotionAssessment(
                signals={Emotion.JOY: 0.5, Emotion.AFFECTION: 0.3},
                cause="Positive interaction",
            ),
            now=BASE_TIME,
        )
        restored = EmotionEngine.from_state(engine.export_state())
        self.assertEqual(
            restored.snapshot(now=BASE_TIME).value(Emotion.JOY),
            engine.snapshot(now=BASE_TIME).value(Emotion.JOY),
        )
        self.assertEqual(restored.snapshot(now=BASE_TIME).last_cause, "Positive interaction")


if __name__ == "__main__":
    unittest.main()
