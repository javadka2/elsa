"""Regression: Groq HTTP 400 `json_validate_failed` must not break a chat turn.

The gpt-oss router model intermittently makes Groq reject its JSON-mode output.
That used to surface as "Groq service error" for the user's message. Now the
error is classified and retried once. If both attempts fail, the router
returns an honest local answer without another model call or tool execution.
Offline: no network, no real Groq, no database.
"""
from __future__ import annotations

import asyncio
import json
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

from conversation.router import Router
from llm.groq_provider import (
    GroqProvider, GroqInvalidJSONError, GroqContextLengthError, GroqAPIError,
)

BODY = json.dumps({"error": {
    "message": "Failed to generate JSON. Please adjust your prompt.",
    "type": "invalid_request_error",
    "code": "json_validate_failed",
    "failed_generation": "{}",
}})
# A tool request the router must send to the LLM (same text the live tests use).
TEXT = "Analyze project ~/Desktop/python/bookstoreV2_api"


def test_error_classification():
    err = GroqProvider._error_from_response(400, BODY, {})
    assert isinstance(err, GroqInvalidJSONError), err
    assert isinstance(err, GroqAPIError)
    # real context-length errors still map correctly
    ctx = GroqProvider._error_from_response(
        400, json.dumps({"error": {"message": "maximum context length exceeded"}}), {})
    assert isinstance(ctx, GroqContextLengthError)
    # an unrelated 400 that merely mentions "tokens" is NOT a context error any more
    other = GroqProvider._error_from_response(
        400, json.dumps({"error": {"message": "max_completion_tokens must be at least 1"}}), {})
    assert not isinstance(other, GroqContextLengthError), other
    # "too large" 413 (TPM limits) is still treated as a size problem
    big = GroqProvider._error_from_response(
        413, json.dumps({"error": {"message": "Request too large for model"}}), {})
    assert isinstance(big, GroqContextLengthError)


def test_router_retries_once_then_succeeds():
    calls = {"n": 0}

    class FlakyLLM:
        async def chat(self, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise GroqProvider._error_from_response(400, BODY, {})
            return '{"type":"message","intent":"conversation","confidence":0.99}'

    action = asyncio.run(Router(FlakyLLM()).route(TEXT, [{"role": "user", "content": TEXT}], []))
    assert calls["n"] == 2, calls
    assert action["type"] == "message", action


def test_router_reports_failure_without_chat_fallback():
    calls = {"n": 0}

    class BrokenJSONLLM:
        async def chat(self, **kwargs):
            calls["n"] += 1
            raise GroqProvider._error_from_response(400, BODY, {})

    action = asyncio.run(Router(BrokenJSONLLM()).route(TEXT, [{"role": "user", "content": TEXT}], []))
    assert calls["n"] == 2, calls
    assert action == {
        "type": "answer",
        "response": "I couldn't safely interpret that request. I haven't performed any action.",
    }, action


def test_other_groq_errors_still_surface():
    from llm.groq_provider import GroqRateLimitError

    class RateLimitedLLM:
        async def chat(self, **kwargs):
            raise GroqRateLimitError("slow down")

    try:
        asyncio.run(Router(RateLimitedLLM()).route(TEXT, [{"role": "user", "content": TEXT}], []))
    except GroqRateLimitError:
        return
    raise AssertionError("rate-limit errors must still reach the user")


if __name__ == "__main__":
    for t in (test_error_classification, test_router_retries_once_then_succeeds,
              test_router_reports_failure_without_chat_fallback,
              test_other_groq_errors_still_surface):
        t()
        print("ok", t.__name__)
    print("Groq invalid-JSON regression tests passed (4/4)")
