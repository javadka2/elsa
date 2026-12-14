from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path


_ELSA_ROOT = Path(__file__).resolve().parents[2] / "ELSA"
if str(_ELSA_ROOT) not in sys.path:
    sys.path.insert(0, str(_ELSA_ROOT))

from llm.rate_budget import AdmissionDeferred, RateBudget


class GroqBackgroundPriorityTests(unittest.IsolatedAsyncioTestCase):
    async def test_foreground_request_preempts_inflight_background_appraisal(self):
        budget = RateBudget()
        budget.observe_headers(
            "chat-model",
            {
                "x-ratelimit-limit-tokens": "8000",
                "x-ratelimit-remaining-tokens": "7000",
                "x-ratelimit-reset-tokens": "60s",
                "x-ratelimit-remaining-requests": "10",
                "x-ratelimit-reset-requests": "1h",
            },
        )
        messages = [{"role": "user", "content": "compact emotion appraisal"}]
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def background_appraisal():
            try:
                async with budget.slot("chat-model", messages, background=True, preemptible=True):
                    started.set()
                    await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise

        task = asyncio.create_task(background_appraisal())
        await asyncio.wait_for(started.wait(), timeout=1.0)

        async with budget.slot("chat-model", messages):
            self.assertTrue(cancelled.is_set())
            self.assertEqual(budget.active_foreground, 1)

        await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(budget.active_foreground, 0)
        self.assertNotIn("chat-model", budget.background_tasks)
        self.assertEqual(budget.foreground_waiters.get("chat-model", 0), 0)

    async def test_background_appraisal_is_refused_while_foreground_is_active(self):
        budget = RateBudget()
        messages = [{"role": "user", "content": "compact emotion appraisal"}]
        async with budget.slot("chat-model", messages):
            with self.assertRaises(AdmissionDeferred):
                async with budget.slot("chat-model", messages, background=True):
                    self.fail("background appraisal must not enter a foreground slot")


if __name__ == "__main__":
    unittest.main()
