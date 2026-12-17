"""Regressions from a real chat session (offline, no network).

1. "can you open folder named python on Desktop" was read as the question
   "is the app 'can you' running?".
2. An English message got a Persian navigation reply (router prompt is Persian).
3. A 5-second Groq rate limit made the user resend the message by hand.
"""
from __future__ import annotations

import asyncio
import sys
import types


async def _empty(*a, **k):
    return []


async def _noop(*a, **k):
    return None


mem = types.ModuleType("memory.service")
for name in ("get_memory_records", "get_memory_embeddings", "get_recent_messages",
             "get_recent_messages_timed", "get_memories", "search_messages"):
    setattr(mem, name, _empty)
for name in ("save_memory_embeddings", "save_message", "save_memory", "delete_message"):
    setattr(mem, name, _noop)
sys.modules["memory.service"] = mem
rem = types.ModuleType("reminders.service")
for name in ("create_recurring", "delete_recurring", "list_recurring", "upcoming_today",
             "get_due_recurring", "get_due_reminders", "mark_recurring_fired",
             "mark_reminder_done", "create_reminder"):
    setattr(rem, name, _empty)
sys.modules["reminders.service"] = rem

import llm.groq_provider as gp
from conversation.engine import ConversationEngine
from conversation.router import Router


def _status_name(text):
    result = Router._deterministic_app_query(text)
    if result is None:
        return None
    args = result["arguments"]
    return "LIST" if args["action"] == "list" else args["app_name"].lower()


def test_open_requests_are_not_app_status_questions():
    for text in (
        "can you open folder named python on Desktop",
        "could you open the python folder",
        "please open python folder",
        "open python folder",
    ):
        assert _status_name(text) is None, text
    # genuine status questions keep working
    assert _status_name("is Safari running?") == "safari"
    assert _status_name("safari open?") == "safari"
    assert _status_name("what apps are running") == "LIST"
    assert _status_name("برنامه IINA باز هست؟") == "iina"


def test_reply_language_guard():
    ok = ConversationEngine._router_reply_language_ok
    persian = "باشه، وارد پوشهٔ python می‌شم."
    # the bug: English message, Persian router reply -> must be rejected
    assert not ok(persian, "open python folder")
    assert ok("Sure, I'm in the python folder.", "open python folder")
    # Persian users keep the router's Persian reply, even with an English folder name
    assert ok(persian, "برو python")
    assert ok("باشه، رفتم توی Downloads.", "برو Downloads")
    # never touch an English reply to a Persian user
    assert ok("Okay.", "برو Downloads")


def _provider(slept=None):
    """Provider whose shared RateBudget waits through a fake, recorded sleep.

    Rate-limit waiting lives in RateBudget.slot (one wait, not two), so the
    sleep must be injected there rather than patched on groq_provider.asyncio.
    """
    from llm.rate_budget import RateBudget

    async def fake_sleep(seconds):
        if slept is not None:
            slept.append(seconds)

    provider = gp.GroqProvider.__new__(gp.GroqProvider)
    provider._budget = RateBudget(sleep=fake_sleep)
    return provider


def test_short_rate_limit_is_retried_once():
    calls, slept = {"n": 0}, []

    async def once(self, model, messages, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise gp.GroqRateLimitError("slow", retry_after_seconds=5)
        return "hello"

    real_once = gp.GroqProvider._chat_once
    gp.GroqProvider._chat_once = once
    try:
        assert asyncio.run(_provider(slept).chat("m", [])) == "hello"
    finally:
        gp.GroqProvider._chat_once = real_once
    # exactly one retry, and exactly one wait (the advisory 5s plus a small margin)
    assert calls["n"] == 2 and len(slept) == 1 and 5 <= slept[0] < 6, (calls, slept)


def test_long_rate_limit_is_not_waited_out():
    async def once(self, model, messages, **kw):
        raise gp.GroqRateLimitError("daily limit", retry_after_seconds=3600)

    real_once = gp.GroqProvider._chat_once
    gp.GroqProvider._chat_once = once
    try:
        asyncio.run(_provider().chat("m", []))
    except gp.GroqRateLimitError:
        return
    finally:
        gp.GroqProvider._chat_once = real_once
    raise AssertionError("long limits must be reported, not slept on")


def test_stream_retry_only_before_first_chunk():
    state = {"n": 0}

    async def stream_once(self, model, messages, **kw):
        state["n"] += 1
        if state["n"] == 1:
            raise gp.GroqRateLimitError("slow", retry_after_seconds=2)
        yield "ok"

    async def fake_sleep(seconds):
        pass

    async def collect():
        return [c async for c in _provider().chat_stream("m", [])]

    real_once = gp.GroqProvider._chat_stream_once
    gp.GroqProvider._chat_stream_once = stream_once
    try:
        assert asyncio.run(collect()) == ["ok"] and state["n"] == 2
        # a limit hit AFTER text was already streamed must surface, not replay the answer
        state["n"] = 0

        async def mid_stream(self, model, messages, **kw):
            yield "partial"
            raise gp.GroqRateLimitError("slow", retry_after_seconds=2)

        gp.GroqProvider._chat_stream_once = mid_stream
        try:
            asyncio.run(collect())
        except gp.GroqRateLimitError:
            pass
        else:
            raise AssertionError("mid-stream limit must not be retried")
    finally:
        gp.GroqProvider._chat_stream_once = real_once


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"Chat-session regression tests passed ({len(tests)}/{len(tests)})")
