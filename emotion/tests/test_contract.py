from datetime import datetime, timezone
import unittest

from emotion import (
    Emotion,
    EmotionAssessment,
    EmotionEngine,
    EmotionMemoryDraft,
    PersonalityTrait,
)
from emotion.integration import EmotionAdapter


NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)


class ContextAwareAppraiser:
    def __init__(self):
        self.received_state = None
        self.received_personality = None
        self.received_memories = ()
        self.received_context = ()

    def assess(
        self,
        message,
        *,
        current_state,
        personality,
        emotional_memories=(),
        conversation_context=(),
    ):
        self.received_state = current_state
        self.received_personality = personality
        self.received_memories = tuple(emotional_memories)
        self.received_context = tuple(conversation_context)

        if message == "ordinary":
            return EmotionAssessment(changes={}, cause="No emotional effect")

        if message == "reconcile":
            # The same words can be appraised differently in a hurt relationship.
            if current_state.value(Emotion.RESENTMENT) >= 50.0:
                return EmotionAssessment(
                    changes={
                        Emotion.HURT: 5.0,
                        Emotion.ANGER: 4.0,
                        Emotion.TRUST: -3.0,
                    },
                    cause="The attempted reconciliation sounded dismissive.",
                )
            return EmotionAssessment(
                changes={
                    Emotion.HURT: -6.0,
                    Emotion.TRUST: 7.0,
                    Emotion.AFFECTION: 3.0,
                },
                cause="A sincere reconciliation attempt.",
            )

        return EmotionAssessment(
            changes={Emotion.CURIOSITY: 4.0},
            memory=EmotionMemoryDraft(
                summary="A notable interaction worth remembering",
                importance=0.8,
            ),
            cause="A meaningful interaction",
        )


class EmotionContractTests(unittest.TestCase):
    def test_adapter_passes_state_personality_and_memory_to_appraiser(self):
        appraiser = ContextAwareAppraiser()
        engine = EmotionEngine(
            initial_values={Emotion.HURT: 60.0, Emotion.RESENTMENT: 65.0},
            updated_at=NOW,
        )
        adapter = EmotionAdapter(engine, appraiser)

        snapshot = adapter.process_user_message(
            "reconcile",
            conversation_context=("Earlier disagreement",),
            now=NOW,
        )

        self.assertEqual(appraiser.received_state.relational_mode, "sulking")
        self.assertEqual(appraiser.received_personality.value(PersonalityTrait.WARMTH), 78.0)
        self.assertEqual(appraiser.received_context, ("Earlier disagreement",))
        self.assertEqual(snapshot.value(Emotion.HURT), 65.0)
        self.assertEqual(snapshot.value(Emotion.ANGER), 10.0)
        self.assertEqual(snapshot.value(Emotion.TRUST), 55.0)

    def test_same_message_can_have_different_effect_in_different_states(self):
        appraiser = ContextAwareAppraiser()
        engine = EmotionEngine(updated_at=NOW)
        adapter = EmotionAdapter(engine, appraiser)

        snapshot = adapter.process_user_message("reconcile", now=NOW)
        self.assertLess(snapshot.value(Emotion.HURT), 5.0)
        self.assertGreater(snapshot.value(Emotion.TRUST), 55.0)

    def test_neutral_message_can_leave_every_emotion_unchanged(self):
        appraiser = ContextAwareAppraiser()
        engine = EmotionEngine(updated_at=NOW)
        adapter = EmotionAdapter(engine, appraiser)

        before = engine.snapshot(now=NOW)
        after = adapter.process_user_message("ordinary", now=NOW)
        for emotion in Emotion:
            self.assertEqual(after.value(emotion), before.value(emotion))

    def test_adapter_exposes_compact_response_context(self):
        adapter = EmotionAdapter(EmotionEngine(updated_at=NOW), ContextAwareAppraiser())
        context = adapter.response_context(now=NOW)
        self.assertIn("ALEXA EMOTIONAL STYLE", context)
        self.assertIn("not consciousness", context)
        self.assertIn("Never manipulate", context)

    def test_adapter_rejects_empty_message(self):
        adapter = EmotionAdapter(EmotionEngine(), ContextAwareAppraiser())
        with self.assertRaises(ValueError):
            adapter.process_user_message("   ")

    def test_appraiser_memory_is_persisted(self):
        appraiser = ContextAwareAppraiser()
        adapter = EmotionAdapter(EmotionEngine(updated_at=NOW), appraiser)
        snapshot = adapter.process_user_message("important", now=NOW)
        self.assertEqual(len(snapshot.recent_memories), 1)
        self.assertEqual(snapshot.recent_memories[0].summary, "A notable interaction worth remembering")


if __name__ == "__main__":
    unittest.main()
