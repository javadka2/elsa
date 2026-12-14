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
    def test_response_context_contains_all_emotion_dimensions(self):
        engine = EmotionEngine(
            initial_values={
                Emotion.JEALOUSY: 72.0,
                Emotion.LONELINESS: 66.0,
                Emotion.GRATITUDE: 81.0,
            },
            updated_at=NOW,
        )
        context = build_response_context(engine.snapshot(now=NOW))
        self.assertIn("- jealousy: 72.0/100", context)
        self.assertIn("- loneliness: 66.0/100", context)
        self.assertIn("- gratitude: 81.0/100", context)

    def test_response_context_contains_personality_traits(self):
        engine = EmotionEngine(updated_at=NOW)
        context = build_response_context(engine.snapshot(now=NOW))
        self.assertIn("- warmth: 78.0/100", context)
        self.assertIn("- forgiveness: 60.0/100", context)

    def test_response_context_carries_recent_relationship_memory(self):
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
        self.assertIn("[unresolved]", context)


if __name__ == "__main__":
    unittest.main()
