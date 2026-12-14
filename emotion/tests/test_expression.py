from datetime import datetime, timezone
import unittest

from emotion import (
    Emotion,
    EmotionAssessment,
    EmotionEngine,
    EmotionMemoryDraft,
    build_response_context,
)


NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)


class ResponseContextTests(unittest.TestCase):
    def test_response_context_uses_derived_style_instead_of_full_emotion_vector(self):
        engine = EmotionEngine(
            initial_values={
                Emotion.JEALOUSY: 72.0,
                Emotion.LONELINESS: 66.0,
                Emotion.GRATITUDE: 81.0,
            },
            updated_at=NOW,
        )
        context = build_response_context(engine.snapshot(now=NOW))
        self.assertIn('"tone"', context)
        self.assertIn('"active"', context)
        self.assertNotIn('"emotions"', context)
        self.assertNotIn("jealousy:", context)
        self.assertLess(len(context), 900)

    def test_response_context_uses_derived_personality_style_controls(self):
        engine = EmotionEngine(updated_at=NOW)
        context = build_response_context(engine.snapshot(now=NOW))
        self.assertIn('"warmth"', context)
        self.assertIn('"playfulness"', context)
        self.assertNotIn('"forgiveness"', context)

    def test_response_context_carries_recent_unresolved_relationship_memory(self):
        engine = EmotionEngine(updated_at=NOW)
        engine.observe(
            EmotionAssessment(
                memory=EmotionMemoryDraft(
                    summary="A meaningful unresolved disagreement",
                    importance=0.9,
                )
            ),
            now=NOW,
        )
        context = build_response_context(engine.snapshot(now=NOW))
        self.assertIn("A meaningful unresolved disagreement", context)
        self.assertIn('"status":"unresolved"', context)


if __name__ == "__main__":
    unittest.main()
