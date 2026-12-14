from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from emotion import Emotion, EmotionRuntime


class FakeLLM:
    def __init__(self, response: dict):
        self.response = response
        self.calls = []

    async def chat(self, **kwargs):
        self.calls.append(kwargs)
        return json.dumps(self.response, ensure_ascii=False)


class EmotionRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_appraisal_updates_state_and_persists_between_restarts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "emotion-state.json"
            llm = FakeLLM({
                "changes": {"joy": 9.0, "affection": 4.0, "trust": 2.0},
                "confidence": 0.91,
                "cause": "A warm, meaningful exchange",
                "memory": {
                    "summary": "A meaningful shared moment",
                    "importance": 0.82,
                    "tags": ["shared", "positive"],
                    "event_type": "relationship_event",
                },
                "resolve_memory_ids": [],
            })
            runtime = EmotionRuntime(llm=llm, model="test-model", state_path=path)
            snapshot = await runtime.process_user_message(
                "That made me genuinely happy.",
                conversation_context=("ALEXA: I was waiting to hear how it went.",),
            )

            self.assertEqual(snapshot.value(Emotion.JOY), 61.0)
            self.assertEqual(snapshot.value(Emotion.AFFECTION), 66.0)
            self.assertEqual(snapshot.value(Emotion.TRUST), 60.0)
            self.assertEqual(len(snapshot.recent_memories), 1)
            self.assertTrue(path.is_file())
            self.assertTrue(llm.calls[0]["json_mode"])
            self.assertEqual(llm.calls[0]["model"], "test-model")
            self.assertIn("CURRENT EMOTIONAL STATE", llm.calls[0]["messages"][1]["content"])
            self.assertIn("new_user_message", llm.calls[0]["messages"][1]["content"])

            restored = EmotionRuntime(
                llm=FakeLLM({"changes": {}}),
                model="test-model",
                state_path=path,
            )
            restored_snapshot = restored.snapshot()
            self.assertAlmostEqual(restored_snapshot.value(Emotion.JOY), 61.0, delta=0.01)
            self.assertEqual(len(restored_snapshot.recent_memories), 1)

    async def test_neutral_appraisal_changes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = EmotionRuntime(
                llm=FakeLLM({"changes": {}, "cause": "No meaningful emotional effect"}),
                model="test-model",
                state_path=Path(directory) / "state.json",
            )
            before = runtime.snapshot()
            after = await runtime.process_user_message("A neutral factual message.")
            for emotion in Emotion:
                self.assertEqual(after.value(emotion), before.value(emotion))

    async def test_response_context_is_available_from_persisted_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = EmotionRuntime(
                llm=FakeLLM({"changes": {}}),
                model="test-model",
                state_path=Path(directory) / "state.json",
            )
            context = runtime.response_context()
            self.assertIn("ALEXA EMOTIONAL PERSONA CONTEXT", context)
            self.assertIn("joy:", context)
            self.assertIn("clear boundaries", context)

    async def test_invalid_emotion_keys_are_ignored_not_applied(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = EmotionRuntime(
                llm=FakeLLM({"changes": {"joy": 5.0, "telepathy": 100.0, "anger": "invalid"}}),
                model="test-model",
                state_path=Path(directory) / "state.json",
            )
            snapshot = await runtime.process_user_message("A message.")
            self.assertEqual(snapshot.value(Emotion.JOY), 57.0)
            self.assertEqual(snapshot.value(Emotion.ANGER), 6.0)


if __name__ == "__main__":
    unittest.main()
