from datetime import datetime, timedelta, timezone
import unittest

from emotion import (
    Emotion,
    EmotionAssessment,
    EmotionEngine,
    EmotionMemoryDraft,
    PersonalityProfile,
    PersonalityTrait,
)


BASE_TIME = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)


class EmotionEngineTests(unittest.TestCase):
    def test_model_selected_change_is_applied_without_fixed_scaling(self):
        engine = EmotionEngine(updated_at=BASE_TIME)
        snapshot = engine.observe(
            EmotionAssessment(
                changes={Emotion.JOY: 10.0, Emotion.AFFECTION: 3.5},
                confidence=0.73,
                cause="A personally meaningful compliment",
            ),
            now=BASE_TIME,
        )
        self.assertEqual(snapshot.value(Emotion.JOY), 62.0)
        self.assertEqual(snapshot.value(Emotion.AFFECTION), 65.5)

    def test_no_change_is_a_valid_appraisal(self):
        engine = EmotionEngine(updated_at=BASE_TIME)
        before = engine.snapshot(now=BASE_TIME)
        after = engine.observe(
            EmotionAssessment(changes={}, cause="An ordinary neutral message"),
            now=BASE_TIME,
        )
        for emotion in Emotion:
            self.assertEqual(after.value(emotion), before.value(emotion))
        self.assertEqual(after.last_cause, "An ordinary neutral message")

    def test_changes_can_be_different_for_each_emotion(self):
        engine = EmotionEngine(updated_at=BASE_TIME)
        snapshot = engine.observe(
            EmotionAssessment(
                changes={
                    Emotion.HURT: 7.0,
                    Emotion.ANGER: 2.5,
                    Emotion.TRUST: -6.0,
                    Emotion.HOPE: 4.0,
                },
                cause="An apology that also felt dismissive",
            ),
            now=BASE_TIME,
        )
        self.assertEqual(snapshot.value(Emotion.HURT), 11.0)
        self.assertEqual(snapshot.value(Emotion.ANGER), 8.5)
        self.assertEqual(snapshot.value(Emotion.TRUST), 52.0)
        self.assertEqual(snapshot.value(Emotion.HOPE), 64.0)

    def test_values_are_bounded_even_for_large_model_selected_change(self):
        engine = EmotionEngine(
            initial_values={Emotion.JOY: 98.0, Emotion.ANGER: 2.0},
            updated_at=BASE_TIME,
        )
        snapshot = engine.observe(
            EmotionAssessment(
                changes={Emotion.JOY: 25.0, Emotion.ANGER: -25.0},
            ),
            now=BASE_TIME,
        )
        self.assertEqual(snapshot.value(Emotion.JOY), 100.0)
        self.assertEqual(snapshot.value(Emotion.ANGER), 0.0)

    def test_decay_moves_mood_toward_baseline(self):
        engine = EmotionEngine(
            initial_values={Emotion.JOY: 88.0},
            updated_at=BASE_TIME,
        )
        snapshot = engine.snapshot(now=BASE_TIME + timedelta(hours=10))
        self.assertAlmostEqual(snapshot.value(Emotion.JOY), 70.0, delta=0.1)

    def test_time_cannot_move_backwards(self):
        engine = EmotionEngine(updated_at=BASE_TIME)
        with self.assertRaises(ValueError):
            engine.snapshot(now=BASE_TIME - timedelta(seconds=1))

    def test_emotional_memory_is_added_only_when_important(self):
        engine = EmotionEngine(updated_at=BASE_TIME)
        engine.observe(
            EmotionAssessment(
                changes={Emotion.HURT: 8.0},
                memory=EmotionMemoryDraft(
                    summary="ALEXA felt dismissed during an important conversation.",
                    importance=0.86,
                    tags=("hurt", "relationship"),
                    event_type="relationship_event",
                ),
                interaction_id="event-001",
            ),
            now=BASE_TIME,
        )
        self.assertEqual(len(engine.memories), 1)
        self.assertEqual(engine.memories[0].memory_id, "event-001")
        self.assertFalse(engine.memories[0].resolved)

        engine.observe(
            EmotionAssessment(resolve_memory_ids=("event-001",)),
            now=BASE_TIME + timedelta(minutes=1),
        )
        self.assertTrue(engine.memories[0].resolved)

    def test_low_importance_memory_is_not_saved(self):
        engine = EmotionEngine(updated_at=BASE_TIME)
        engine.observe(
            EmotionAssessment(
                memory=EmotionMemoryDraft(
                    summary="A routine greeting",
                    importance=0.1,
                )
            ),
            now=BASE_TIME,
        )
        self.assertEqual(engine.memories, ())

    def test_sulking_is_derived_from_related_relationship_emotions(self):
        engine = EmotionEngine(
            initial_values={Emotion.HURT: 65.0, Emotion.RESENTMENT: 80.0},
            updated_at=BASE_TIME,
        )
        snapshot = engine.snapshot(now=BASE_TIME)
        self.assertEqual(snapshot.relational_mode, "sulking")
        self.assertEqual(snapshot.response_profile.tone, "reserved")
        self.assertLessEqual(snapshot.response_profile.teasing, 16.0)
        self.assertTrue(any("pointed remark" in marker for marker in snapshot.response_profile.style_markers))

    def test_intense_anger_overrides_sulking_mode(self):
        engine = EmotionEngine(
            initial_values={
                Emotion.HURT: 70.0,
                Emotion.RESENTMENT: 80.0,
                Emotion.ANGER: 85.0,
            },
            updated_at=BASE_TIME,
        )
        self.assertEqual(engine.snapshot(now=BASE_TIME).relational_mode, "angry")

    def test_personality_is_stable_when_mood_changes(self):
        personality = PersonalityProfile(
            traits={PersonalityTrait.PLAYFULNESS: 82.0, PersonalityTrait.PATIENCE: 71.0}
        )
        engine = EmotionEngine(personality=personality, updated_at=BASE_TIME)
        engine.observe(
            EmotionAssessment(changes={Emotion.ANGER: 30.0, Emotion.JOY: -15.0}),
            now=BASE_TIME,
        )
        self.assertEqual(engine.personality.value(PersonalityTrait.PLAYFULNESS), 82.0)
        self.assertEqual(engine.personality.value(PersonalityTrait.PATIENCE), 71.0)
        self.assertEqual(
            engine.snapshot(now=BASE_TIME).personality.value(PersonalityTrait.PLAYFULNESS),
            82.0,
        )

    def test_state_restores_personality_and_memories(self):
        engine = EmotionEngine(updated_at=BASE_TIME)
        engine.observe(
            EmotionAssessment(
                changes={Emotion.JOY: 12.0, Emotion.AFFECTION: 5.0},
                memory=EmotionMemoryDraft(
                    summary="A meaningful shared success",
                    importance=0.9,
                ),
                interaction_id="shared-success",
            ),
            now=BASE_TIME,
        )
        restored = EmotionEngine.from_state(engine.export_state())
        self.assertEqual(restored.snapshot(now=BASE_TIME).value(Emotion.JOY), 64.0)
        self.assertEqual(len(restored.memories), 1)
        self.assertEqual(restored.memories[0].memory_id, "shared-success")
        self.assertEqual(
            restored.personality.value(PersonalityTrait.WARMTH),
            engine.personality.value(PersonalityTrait.WARMTH),
        )

    def test_invalid_emotion_change_is_rejected(self):
        with self.assertRaises(ValueError):
            EmotionAssessment(changes={"joy": 101.0})

    def test_unknown_emotion_is_rejected(self):
        with self.assertRaises(ValueError):
            EmotionAssessment(changes={"telepathy": 4.0})

    def test_one_damaged_memory_does_not_discard_saved_state(self):
        state = EmotionEngine().export_state()
        state["memories"] = [
            {"memory_id": "ok", "summary": "kept", "importance": 0.5,
             "occurred_at": "2026-12-01T10:00:00+00:00"},
            {"memory_id": "no-date", "summary": "dropped"},
            {"memory_id": "bad-importance", "summary": "dropped", "importance": "high",
             "occurred_at": "2026-12-01T10:00:00+00:00"},
            {"memory_id": "naive", "summary": "kept as UTC", "importance": 0.2,
             "occurred_at": "2026-12-01T11:00:00", "tags": "single-tag"},
        ]
        restored = EmotionEngine.from_state(state)
        self.assertEqual([m.memory_id for m in restored.memories], ["ok", "naive"])
        self.assertEqual(restored.memories[1].occurred_at.tzinfo, timezone.utc)
        self.assertEqual(restored.memories[1].tags, ("single-tag",))

    def test_response_context_tells_the_reply_to_address_the_newest_emotional_message(self):
        from emotion import build_response_context
        context = build_response_context(EmotionEngine().snapshot())
        self.assertIn("predates the user's newest message", context)
        self.assertIn("answer it directly and sincerely", context)


if __name__ == "__main__":
    unittest.main()
