from __future__ import annotations

import asyncio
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


class RateLimitOnceLLM:
    def __init__(self):
        self.calls = 0

    async def chat(self, **kwargs):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("429 rate limit exceeded")
        return json.dumps({"changes": {"joy": 2.0}, "cause": "A hopeful moment"})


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
                "I feel genuinely happy about this.",
                conversation_context=("ALEXA: I was waiting to hear how it went.",),
            )

            self.assertEqual(snapshot.value(Emotion.JOY), 61.0)
            self.assertEqual(snapshot.value(Emotion.AFFECTION), 66.0)
            self.assertEqual(snapshot.value(Emotion.TRUST), 60.0)
            self.assertEqual(len(snapshot.recent_memories), 1)
            self.assertTrue(path.is_file())
            self.assertTrue(llm.calls[0]["json_mode"])
            self.assertEqual(llm.calls[0]["model"], "test-model")
            self.assertEqual(llm.calls[0]["purpose"], "emotion")
            request = json.loads(llm.calls[0]["messages"][1]["content"])
            self.assertIn("context", request)
            self.assertIn("message", request)
            self.assertIn("recent", request)
            self.assertLess(len(llm.calls[0]["messages"][1]["content"]), 4200)
            self.assertIn("COMPACT EMOTIONAL CONTEXT", request["context"])

            restored = EmotionRuntime(
                llm=FakeLLM({"changes": {}}),
                model="test-model",
                state_path=path,
            )
            restored_snapshot = restored.snapshot()
            self.assertAlmostEqual(restored_snapshot.value(Emotion.JOY), 61.0, delta=0.01)
            self.assertEqual(len(restored_snapshot.recent_memories), 1)

    async def test_neutral_message_is_still_appraised_and_can_make_no_change(self):
        with tempfile.TemporaryDirectory() as directory:
            llm = FakeLLM({"changes": {}, "cause": "No meaningful emotional effect"})
            runtime = EmotionRuntime(
                llm=llm,
                model="test-model",
                state_path=Path(directory) / "state.json",
            )
            before = runtime.snapshot()
            after = await runtime.process_user_message("A neutral factual message.")
            for emotion in Emotion:
                self.assertEqual(after.value(emotion), before.value(emotion))
            self.assertEqual(len(llm.calls), 1)
            self.assertEqual(llm.calls[0]["purpose"], "emotion")

    async def test_cancelled_appraisal_requeues_messages_for_the_next_turn(self):
        class BlockingLLM:
            def __init__(self):
                self.started = asyncio.Event()

            async def chat(self, **kwargs):
                self.started.set()
                await asyncio.Event().wait()

        with tempfile.TemporaryDirectory() as directory:
            blocking = BlockingLLM()
            runtime = EmotionRuntime(
                llm=blocking,
                model="test-model",
                state_path=Path(directory) / "state.json",
                max_appraisals_per_minute=5,
                min_appraisal_interval_seconds=0,
            )
            before_curiosity = runtime.snapshot().value(Emotion.CURIOSITY)
            task = asyncio.create_task(
                runtime.process_user_message("A neutral ordinary question.")
            )
            await blocking.started.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

            self.assertEqual(
                list(runtime._pending_messages),
                ["A neutral ordinary question."],
            )

            replacement = FakeLLM({"changes": {"curiosity": 2.0}})
            runtime.appraiser.llm = replacement
            snapshot = await runtime.process_user_message("What does that mean?")
            self.assertEqual(snapshot.value(Emotion.CURIOSITY), before_curiosity + 2.0)
            request = json.loads(replacement.calls[0]["messages"][1]["content"])
            self.assertIn("A neutral ordinary question.", request["message"])
            self.assertIn("What does that mean?", request["message"])

    async def test_response_context_is_compact_and_available_from_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = EmotionRuntime(
                llm=FakeLLM({"changes": {}}),
                model="test-model",
                state_path=Path(directory) / "state.json",
            )
            context = runtime.response_context()
            self.assertIn("ALEXA EMOTIONAL STYLE", context)
            self.assertIn('"tone"', context)
            self.assertIn("Never manipulate", context)
            self.assertNotIn('"emotions"', context)
            self.assertLess(len(context), 900)

    async def test_invalid_emotion_keys_are_ignored_not_applied(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = EmotionRuntime(
                llm=FakeLLM({"changes": {"joy": 5.0, "telepathy": 100.0, "anger": "invalid"}}),
                model="test-model",
                state_path=Path(directory) / "state.json",
            )
            snapshot = await runtime.process_user_message("I feel happy about this message.")
            self.assertEqual(snapshot.value(Emotion.JOY), 57.0)
            self.assertEqual(snapshot.value(Emotion.ANGER), 6.0)

    async def test_significant_messages_are_coalesced_when_request_budget_is_exhausted(self):
        with tempfile.TemporaryDirectory() as directory:
            llm = FakeLLM({"changes": {"joy": 3.0}})
            runtime = EmotionRuntime(
                llm=llm,
                model="test-model",
                state_path=Path(directory) / "state.json",
                max_appraisals_per_minute=1,
                min_appraisal_interval_seconds=0,
            )
            clock = [100.0]
            runtime._clock = lambda: clock[0]

            await runtime.process_user_message("I feel happy about the result.")
            await runtime.process_user_message("I feel appreciated by you.")
            self.assertEqual(len(llm.calls), 1)

            clock[0] += 61.0
            await runtime.process_user_message("I feel grateful for your help.")
            self.assertEqual(len(llm.calls), 2)
            request = json.loads(llm.calls[1]["messages"][1]["content"])
            self.assertIn("I feel appreciated by you.", request["message"])
            self.assertIn("I feel grateful for your help.", request["message"])

    async def test_rate_limit_uses_exponential_backoff_and_keeps_pending_event(self):
        with tempfile.TemporaryDirectory() as directory:
            llm = RateLimitOnceLLM()
            runtime = EmotionRuntime(
                llm=llm,
                model="test-model",
                state_path=Path(directory) / "state.json",
                max_appraisals_per_minute=5,
                min_appraisal_interval_seconds=0,
            )
            clock = [10.0]
            runtime._clock = lambda: clock[0]

            with self.assertRaisesRegex(RuntimeError, "429"):
                await runtime.process_user_message("I feel worried today.")
            self.assertEqual(runtime._rate_limit_until, 40.0)

            await runtime.process_user_message("I feel relieved now.")
            self.assertEqual(llm.calls, 1)

            clock[0] = 41.0
            await runtime.process_user_message("I feel hopeful now.")
            self.assertEqual(llm.calls, 2)
            self.assertEqual(runtime._rate_limit_streak, 0)

    async def test_unreadable_saved_state_is_backed_up_before_it_can_be_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            path.write_text('{"version": 99, "values": {}}', encoding="utf-8")
            runtime = EmotionRuntime(llm=FakeLLM({"changes": {}}), model="test", state_path=path)
            runtime.snapshot()
            backups = list(Path(directory).glob("state.json.corrupt-*"))
            self.assertEqual(len(backups), 1)
            self.assertIn('"version": 99', backups[0].read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
