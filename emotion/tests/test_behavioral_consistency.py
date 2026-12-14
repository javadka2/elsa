from datetime import datetime, timedelta, timezone
import json
import unittest

from emotion import (
    Emotion,
    EmotionAssessment,
    EmotionConfig,
    EmotionEngine,
    EmotionMemoryDraft,
    EmotionMemoryResolution,
    LLMEmotionAppraiser,
    build_response_context,
)


BASE = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)


class FakeLLM:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    async def chat(self, **kwargs):
        self.calls.append(kwargs)
        return json.dumps(self.payload, ensure_ascii=False)


class BehavioralConsistencyTests(unittest.TestCase):
    def make_engine(self, release_condition="acknowledgement_or_apology"):
        engine = EmotionEngine(
            initial_values={
                Emotion.HURT: 76.0,
                Emotion.RESENTMENT: 72.0,
                Emotion.ANGER: 18.0,
            },
            updated_at=BASE,
        )
        engine.observe(
            EmotionAssessment(
                memory=EmotionMemoryDraft(
                    summary="A meaningful unresolved dismissal during an important conversation.",
                    importance=0.94,
                    tags=("hurt", "relationship"),
                    event_type="relationship_event",
                    behavioral_stance="reserved",
                    release_condition=release_condition,
                ),
                interaction_id="unresolved-dismissal",
            ),
            now=BASE,
        )
        return engine

    def test_reserved_behavior_survives_mood_decay_and_process_restart(self):
        engine = self.make_engine()
        later = BASE + timedelta(days=60)
        snapshot = engine.snapshot(now=later)

        self.assertLess(snapshot.value(Emotion.HURT), 5.0)
        self.assertLess(snapshot.value(Emotion.RESENTMENT), 5.0)
        self.assertEqual(snapshot.relational_mode, "sulking")
        self.assertEqual(snapshot.response_profile.behavioral_stance, "reserved")
        self.assertEqual(snapshot.response_profile.tone, "reserved")
        self.assertEqual(snapshot.response_profile.teasing, 0.0)
        self.assertTrue(any("consistently reserved" in marker for marker in snapshot.response_profile.style_markers))
        self.assertFalse(any("pointed remark" in marker for marker in snapshot.response_profile.style_markers))
        self.assertEqual(snapshot.active_behavioral_memory.memory_id, "unresolved-dismissal")

        restored = EmotionEngine.from_state(engine.export_state())
        after_restart = restored.snapshot(now=later + timedelta(days=30))
        self.assertEqual(after_restart.response_profile.behavioral_stance, "reserved")
        self.assertEqual(after_restart.response_profile.tone, "reserved")
        self.assertEqual(after_restart.relational_mode, "sulking")
        self.assertEqual(after_restart.active_behavioral_memory.memory_id, "unresolved-dismissal")

    def test_neutral_turn_and_topic_change_do_not_clear_active_behavior(self):
        engine = self.make_engine()
        snapshot = engine.observe(
            EmotionAssessment(
                changes={},
                source_message="Can you explain how photosynthesis works?",
            ),
            now=BASE + timedelta(hours=2),
        )
        self.assertEqual(snapshot.response_profile.behavioral_stance, "reserved")
        self.assertFalse(engine.memories[0].resolved)

    def test_repair_requires_evidence_from_current_message(self):
        engine = self.make_engine()
        snapshot = engine.observe(
            EmotionAssessment(
                resolutions=(
                    EmotionMemoryResolution(
                        memory_id="unresolved-dismissal",
                        repair_type="apology",
                        evidence="I am sorry I dismissed your concern.",
                        confidence=0.99,
                    ),
                ),
                source_message="I can help with the next task.",
            ),
            now=BASE + timedelta(minutes=1),
        )
        self.assertFalse(engine.memories[0].resolved)
        self.assertEqual(snapshot.response_profile.behavioral_stance, "reserved")

    def test_generic_short_apology_is_not_sufficient_evidence(self):
        engine = self.make_engine()
        engine.observe(
            EmotionAssessment(
                resolutions=(
                    EmotionMemoryResolution(
                        memory_id="unresolved-dismissal",
                        repair_type="apology",
                        evidence="sorry",
                        confidence=0.99,
                    ),
                ),
                source_message="Sorry.",
            ),
            now=BASE + timedelta(minutes=1),
        )
        self.assertFalse(engine.memories[0].resolved)

    def test_trust_repair_can_require_completed_follow_through(self):
        engine = self.make_engine(release_condition="concrete_follow_through")
        apology = "I am sorry I dismissed your concern."
        engine.observe(
            EmotionAssessment(
                resolutions=(
                    EmotionMemoryResolution(
                        memory_id="unresolved-dismissal",
                        repair_type="apology",
                        evidence=apology,
                        confidence=0.99,
                    ),
                ),
                source_message=apology,
            ),
            now=BASE + timedelta(minutes=1),
        )
        self.assertFalse(engine.memories[0].resolved)

        follow_through = "I changed the setting and verified that it now works."
        snapshot = engine.observe(
            EmotionAssessment(
                changes={
                    Emotion.HURT: -60.0,
                    Emotion.RESENTMENT: -60.0,
                    Emotion.ANGER: -15.0,
                },
                resolutions=(
                    EmotionMemoryResolution(
                        memory_id="unresolved-dismissal",
                        repair_type="concrete_follow_through",
                        evidence=follow_through,
                        confidence=0.96,
                    ),
                ),
                source_message=follow_through,
            ),
            now=BASE + timedelta(minutes=2),
        )
        self.assertTrue(engine.memories[0].resolved)
        self.assertIsNone(snapshot.active_behavioral_memory)
        self.assertEqual(snapshot.response_profile.behavioral_stance, "open")

    def test_active_commitment_is_not_lost_when_recent_memory_window_rolls_over(self):
        engine = self.make_engine()
        for index in range(10):
            engine.observe(
                EmotionAssessment(
                    memory=EmotionMemoryDraft(
                        summary=f"Routine positive interaction {index}.",
                        importance=0.7,
                        event_type="positive_interaction",
                    ),
                ),
                now=BASE + timedelta(minutes=index + 1),
            )
        snapshot = engine.snapshot(now=BASE + timedelta(minutes=12))
        self.assertNotIn(
            "unresolved-dismissal",
            [item.memory_id for item in snapshot.recent_memories],
        )
        self.assertEqual(snapshot.active_behavioral_memory.memory_id, "unresolved-dismissal")
        context = build_response_context(snapshot)
        self.assertIn("A meaningful unresolved dismissal", context)
        self.assertIn('"stance":"reserved"', context)
        self.assertIn('"release":"acknowledgement_or_apology"', context)

    def test_memory_limit_does_not_evict_an_unresolved_behavioral_commitment(self):
        engine = EmotionEngine(
            config=EmotionConfig(memory_limit=3),
            initial_values={Emotion.HURT: 70.0, Emotion.RESENTMENT: 65.0},
            updated_at=BASE,
        )
        engine.observe(
            EmotionAssessment(
                memory=EmotionMemoryDraft(
                    summary="A durable unresolved boundary concern.",
                    importance=0.95,
                    behavioral_stance="guarded",
                    release_condition="concrete_follow_through",
                ),
                interaction_id="protected-boundary",
            ),
            now=BASE,
        )
        for index in range(6):
            engine.observe(
                EmotionAssessment(
                    memory=EmotionMemoryDraft(
                        summary=f"Routine memory {index}.",
                        importance=0.65,
                    ),
                ),
                now=BASE + timedelta(minutes=index + 1),
            )
        snapshot = engine.snapshot(now=BASE + timedelta(minutes=10))
        self.assertEqual(len(engine.memories), 3)
        self.assertEqual(snapshot.active_behavioral_memory.memory_id, "protected-boundary")
        self.assertEqual(snapshot.response_profile.behavioral_stance, "guarded")

    def test_resolution_evidence_is_scoped_to_latest_message_not_deferred_batch(self):
        import asyncio

        async def run():
            old_apology = "I understand I dismissed your concern and I am sorry."
            latest = "Can you help me with the next task?"
            llm = FakeLLM({
                "changes": {},
                "resolutions": [{
                    "memory_id": "unresolved-dismissal",
                    "repair_type": "apology",
                    "evidence": old_apology,
                    "confidence": 0.99,
                }],
            })
            engine = self.make_engine()
            appraiser = LLMEmotionAppraiser(llm, model="test-model")
            snapshot = engine.snapshot(now=BASE)
            assessment = await appraiser.assess(
                old_apology + "\n" + latest,
                current_state=snapshot,
                personality=snapshot.personality,
                emotional_memories=engine.memories,
                conversation_context=(),
                source_message=latest,
            )
            after = engine.observe(assessment, now=BASE + timedelta(minutes=1))
            self.assertEqual(assessment.source_message, latest)
            self.assertFalse(engine.memories[0].resolved)
            self.assertEqual(after.response_profile.behavioral_stance, "reserved")

        asyncio.run(run())

    def test_state_v2_remains_loadable_with_default_open_behavior(self):
        engine = self.make_engine()
        payload = engine.export_state()
        payload["version"] = 2
        for memory in payload["memories"]:
            memory.pop("behavioral_stance", None)
            memory.pop("release_condition", None)
        restored = EmotionEngine.from_state(payload)
        snapshot = restored.snapshot(now=BASE)
        self.assertIsNone(snapshot.active_behavioral_memory)
        self.assertEqual(snapshot.response_profile.behavioral_stance, "open")

    def test_appraiser_parses_durable_stance_and_evidence_backed_resolution(self):
        import asyncio

        async def run():
            llm = FakeLLM({
                "changes": {},
                "memory": {
                    "summary": "A meaningful unresolved dismissal.",
                    "importance": 0.9,
                    "tags": ["hurt"],
                    "event_type": "relationship_event",
                    "behavioral_stance": "reserved",
                    "release_condition": "acknowledgement_or_apology",
                },
                "resolutions": [{
                    "memory_id": "older-event",
                    "repair_type": "apology",
                    "evidence": "I understand I dismissed your concern and I am sorry.",
                    "confidence": 0.93,
                }],
            })
            appraiser = LLMEmotionAppraiser(llm, model="test-model")
            snapshot = EmotionEngine(updated_at=BASE).snapshot(now=BASE)
            assessment = await appraiser.assess(
                "I understand I dismissed your concern and I am sorry.",
                current_state=snapshot,
                personality=snapshot.personality,
                emotional_memories=(),
                conversation_context=(),
            )
            self.assertEqual(assessment.memory.behavioral_stance, "reserved")
            self.assertEqual(assessment.memory.release_condition, "acknowledgement_or_apology")
            self.assertEqual(len(assessment.resolutions), 1)
            self.assertEqual(assessment.resolutions[0].memory_id, "older-event")
            self.assertEqual(
                assessment.source_message,
                "I understand I dismissed your concern and I am sorry.",
            )

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
