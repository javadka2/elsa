from datetime import datetime, timezone
import unittest

from emotion import Emotion, EmotionAssessment, EmotionEngine
from emotion.integration import EmotionAdapter


class FakeAppraiser:
    def assess(self, message, *, conversation_context=()):
        self.message = message
        self.context = tuple(conversation_context)
        return EmotionAssessment(
            signals={Emotion.JOY: 0.4},
            confidence=0.9,
            salience=0.8,
            cause="A positive message",
        )


class EmotionContractTests(unittest.TestCase):
    def test_adapter_keeps_host_boundary_narrow(self):
        appraiser = FakeAppraiser()
        engine = EmotionEngine(updated_at=datetime(2026, 12, 14, tzinfo=timezone.utc))
        adapter = EmotionAdapter(engine, appraiser)

        snapshot = adapter.process_user_message(
            "That was helpful",
            conversation_context=("Earlier context",),
            now=datetime(2026, 12, 14, tzinfo=timezone.utc),
        )

        self.assertEqual(appraiser.message, "That was helpful")
        self.assertEqual(appraiser.context, ("Earlier context",))
        self.assertGreater(snapshot.value(Emotion.JOY), 50.0)
        self.assertIn("وضعیت شبیه‌سازی‌شده", adapter.response_context(
            now=datetime(2026, 12, 14, tzinfo=timezone.utc)
        ))

    def test_adapter_rejects_empty_message(self):
        adapter = EmotionAdapter(EmotionEngine(), FakeAppraiser())
        with self.assertRaises(ValueError):
            adapter.process_user_message("   ")

    def test_assessment_rejects_out_of_range_signal(self):
        with self.assertRaises(ValueError):
            EmotionAssessment(signals={"joy": 1.1})

    def test_assessment_rejects_unknown_dimension(self):
        with self.assertRaises(ValueError):
            EmotionAssessment(signals={"jealousy": 0.5})


if __name__ == "__main__":
    unittest.main()
