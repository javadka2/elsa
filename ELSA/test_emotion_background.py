"""Background emotion appraisal must actually run (offline, no real API calls).

Regression for «emotion numbers never change»: Groq background admission treated
an elapsed rate window as unknown and refused forever, a refused attempt used up
the appraisal allowance, and nothing retried it until the next user message.
"""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from conversation.engine import ConversationEngine
from emotion import EmotionRuntime
from llm.groq_provider import GroqRateLimitError
from llm.rate_budget import AdmissionDeferred, RateBudget

HEADERS = {"x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "100",
           "x-ratelimit-reset-tokens": "5s"}
MESSAGES = [{"content": "appraise this"}]


async def test_background_is_admitted_once_the_window_has_refilled():
    tick = [100.0]
    budget = RateBudget(clock=lambda: tick[0])
    budget.observe_headers("m", HEADERS)           # almost empty, resets in 5s
    try:
        async with budget.slot("m", MESSAGES, background=True):
            raise AssertionError("must defer while the window is nearly empty")
    except AdmissionDeferred as error:
        assert error.retry_after and 5 <= error.retry_after < 6.5, error.retry_after
    tick[0] += 6.0                                  # window elapsed: budget is full again
    async with budget.slot("m", MESSAGES, background=True):
        pass


class Appraiser:
    """Defers like the provider does, then succeeds."""
    def __init__(self, deferrals):
        self.deferrals, self.calls = deferrals, 0

    async def chat(self, **kwargs):
        self.calls += 1
        if self.calls <= self.deferrals:
            raise GroqRateLimitError("background deferred", retry_after_seconds=3, code="admission_deferred")
        return json.dumps({"changes": {"hurt": 6.0, "affection": 3.0}, "cause": "felt unwanted"})


async def test_deferred_attempts_do_not_use_up_the_appraisal_allowance():
    with tempfile.TemporaryDirectory() as directory:
        llm = Appraiser(deferrals=5)
        runtime = EmotionRuntime(llm=llm, model="m", state_path=Path(directory) / "s.json",
                                 max_appraisals_per_minute=1, min_appraisal_interval_seconds=30)
        for turn in range(5):
            try:
                await runtime.process_user_message(f"message {turn}")
            except GroqRateLimitError:
                pass
        assert llm.calls == 5, "every deferred attempt must be allowed to try again"
        before = runtime.snapshot().values["hurt"]
        after = (await runtime.process_user_message("last")).values["hurt"]
        assert after > before, (before, after)


async def test_retry_pending_appraises_without_a_new_message():
    with tempfile.TemporaryDirectory() as directory:
        llm = Appraiser(deferrals=1)
        runtime = EmotionRuntime(llm=llm, model="m", state_path=Path(directory) / "s.json")
        before = runtime.snapshot().values["hurt"]
        try:
            await runtime.process_user_message("I feel you don't like talking to me")
        except GroqRateLimitError:
            pass
        assert runtime.snapshot().values["hurt"] == before
        after = (await runtime.retry_pending()).values["hurt"]
        assert after > before and not runtime._pending_messages


async def test_engine_retries_a_deferred_appraisal_by_itself():
    with tempfile.TemporaryDirectory() as directory:
        runtime = EmotionRuntime(llm=Appraiser(deferrals=2), model="m", state_path=Path(directory) / "s.json",
                                 min_appraisal_interval_seconds=0, max_appraisals_per_minute=10)
        engine = ConversationEngine.__new__(ConversationEngine)
        engine.emotion_runtime, engine._background, events = runtime, set(), []
        engine._emit = events.append
        before = runtime.snapshot().values["hurt"]
        real_sleep, delays = asyncio.sleep, []

        async def fast_sleep(seconds, *a, **k):
            delays.append(seconds)
            await real_sleep(0)
        asyncio.sleep = fast_sleep
        try:
            await engine._update_emotion_state("you don't like talking to me", [])
            while engine._background:
                await asyncio.gather(*list(engine._background))
                await asyncio.sleep(0)   # let finished tasks leave the set
        finally:
            asyncio.sleep = real_sleep
        emotion_events = [e for e in events if e.get("type") == "emotion"]
        assert len(emotion_events) == 1 and emotion_events[0]["snapshot"]["values"]["hurt"] > before
        retry_delays = [d for d in delays if d]          # ignore the test loop's own sleep(0)
        assert retry_delays == [3.0, 3.0], delays


async def test_retry_stops_for_errors_that_retrying_cannot_fix():
    deferral = GroqRateLimitError("x", retry_after_seconds=4, code="admission_deferred")
    assert ConversationEngine._emotion_retry_delay(deferral, 0) == 4
    assert ConversationEngine._emotion_retry_delay(deferral, ConversationEngine.EMOTION_RETRY_LIMIT) is None
    assert ConversationEngine._emotion_retry_delay(GroqRateLimitError("d", retry_after_seconds=3600, code="daily_limit"), 0) is None
    assert ConversationEngine._emotion_retry_delay(RuntimeError("boom"), 0) is None


async def test_real_provider_path_defers_then_appraises_after_the_window_resets():
    """Real GroqProvider + RateBudget, HTTP mocked: low budget defers, the retry succeeds."""
    import time
    import httpx
    from config import CHAT_MODEL
    from llm.groq_provider import GroqProvider
    started = time.monotonic()
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        refilled = time.monotonic() - started > 1.2
        sent.append(refilled)
        headers = {"x-ratelimit-limit-tokens": "8000", "x-ratelimit-reset-tokens": "1s",
                   "x-ratelimit-remaining-tokens": "6500" if refilled else "900"}
        content = json.dumps({"changes": {"hurt": 7.0, "affection": 4.0}, "cause": "doubts she likes talking"})
        return httpx.Response(200, headers=headers, json={"choices": [{"message": {"content": content}}],
                                                         "usage": {"prompt_tokens": 1200, "completion_tokens": 60}})

    llm = GroqProvider(api_key="test", transport=httpx.MockTransport(handler))
    llm._rate_budget().observe_headers(CHAT_MODEL, {"x-ratelimit-limit-tokens": "8000",
                                                    "x-ratelimit-remaining-tokens": "900", "x-ratelimit-reset-tokens": "1s"})
    with tempfile.TemporaryDirectory() as directory:
        runtime = EmotionRuntime(llm=llm, model=CHAT_MODEL, state_path=Path(directory) / "s.json")
        engine = ConversationEngine.__new__(ConversationEngine)
        engine.emotion_runtime, engine._background, events = runtime, set(), []
        engine._emit = events.append
        before = runtime.snapshot().values["hurt"]
        await engine._update_emotion_state("I feel you don't like talking to me", [])
        for _ in range(60):
            if not engine._background:
                break
            await asyncio.sleep(0.1)
        after = runtime.snapshot().values["hurt"]
    await llm.close()
    assert after > before and sent == [True], (before, after, sent)       # one request, sent only after the refill
    assert [e["type"] for e in events if e["type"] == "emotion"] == ["emotion"]


async def main():
    for test in (test_background_is_admitted_once_the_window_has_refilled,
                 test_deferred_attempts_do_not_use_up_the_appraisal_allowance,
                 test_retry_pending_appraises_without_a_new_message,
                 test_engine_retries_a_deferred_appraisal_by_itself,
                 test_retry_stops_for_errors_that_retrying_cannot_fix,
                 test_real_provider_path_defers_then_appraises_after_the_window_resets):
        await test()
        print("ok", test.__name__)
    print("Background emotion appraisal checks passed.")


if __name__ == "__main__":
    asyncio.run(main())
