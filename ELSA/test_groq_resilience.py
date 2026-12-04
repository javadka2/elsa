"""Groq failures must be classified correctly, retried when transient, and never become
a silent "empty response". Offline: a fake HTTP client plays Groq's side."""
from __future__ import annotations

import asyncio
import json

import llm.groq_provider as gp


class FakeResponse:
    def __init__(self, status=200, lines=(), body=""):
        self.status_code, self._lines, self._body, self.headers = status, list(lines), body, {}

    async def aread(self):
        return self._body.encode()

    async def aiter_lines(self):
        for line in self._lines:
            yield line


class FakeStream:
    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self.response

    async def __aexit__(self, *a):
        return False


class FakeClient:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), 0

    def stream(self, method, path, json=None):
        self.calls += 1
        return FakeStream(self.responses.pop(0))


def sse(obj):
    return "data: " + json.dumps(obj)


def chunk(text, finish=None):
    return sse({"choices": [{"delta": {"content": text}, "finish_reason": finish}]})


OK = FakeResponse(lines=[chunk("Hi"), chunk(" there", "stop"), "data: [DONE]"])
EMPTY = FakeResponse(lines=[sse({"choices": [{"delta": {"reasoning": "thinking..."}, "finish_reason": "length"}]}), "data: [DONE]"])


def provider(responses):
    p = gp.GroqProvider.__new__(gp.GroqProvider)
    client = FakeClient(responses)
    p._payload = lambda *a, **k: {}
    p._get_client = lambda: client
    return p, client


def collect(p):
    async def go():
        return "".join([c async for c in p.chat_stream("m", [])])
    return asyncio.run(go())


class Sleeps:
    def __enter__(self):
        self.real, self.delays = gp.asyncio.sleep, []

        async def fake(seconds):
            self.delays.append(seconds)
        gp.asyncio.sleep = fake
        return self

    def __exit__(self, *a):
        gp.asyncio.sleep = self.real


def raises(fn, error_type):
    try:
        fn()
    except error_type as e:
        return e
    raise AssertionError(f"expected {error_type.__name__}")


def test_normal_stream():
    p, client = provider([OK])
    assert collect(p) == "Hi there" and client.calls == 1


def test_error_event_inside_the_stream_is_a_real_error_not_an_empty_reply():
    event = sse({"error": {"message": "Rate limit reached for model on tokens per minute", "type": "tokens", "code": "rate_limit_exceeded"}})
    p, client = provider([FakeResponse(lines=[event, "data: [DONE]"])])
    with Sleeps():
        raises(lambda: collect(p), gp.GroqRateLimitError)     # classified, friendly message downstream
    assert client.calls == 1                                   # unknown wait: reported, not guessed
    other = sse({"error": {"message": "internal failure", "type": "server_error"}})
    p, client = provider([FakeResponse(lines=[other]), OK])
    with Sleeps():
        assert collect(p) == "Hi there" and client.calls == 2  # a 5xx-style event is retried


def test_empty_streams_are_retried_then_reported_with_the_reason():
    p, client = provider([EMPTY, EMPTY, EMPTY])
    with Sleeps() as sleeps:
        err = raises(lambda: collect(p), gp.GroqEmptyResponseError)
    assert client.calls == 3 and sleeps.delays == [0.8, 2.0] and "finish_reason=length" in str(err)
    p, client = provider([EMPTY, OK])
    with Sleeps():
        assert collect(p) == "Hi there" and client.calls == 2


def test_transient_http_errors_retry_but_bad_requests_do_not():
    p, client = provider([FakeResponse(503, body=json.dumps({"error": {"message": "over capacity"}})), OK])
    with Sleeps():
        assert collect(p) == "Hi there" and client.calls == 2
    p, client = provider([FakeResponse(400, body=json.dumps({"error": {"message": "invalid parameter"}}))])
    with Sleeps():
        err = raises(lambda: collect(p), gp.GroqAPIError)
    assert client.calls == 1 and err.status_code == 400
    p, client = provider([FakeResponse(401, body="{}")])
    with Sleeps():
        raises(lambda: collect(p), gp.GroqAuthenticationError)
    assert client.calls == 1


def test_failure_after_text_started_is_never_replayed():
    broken = FakeResponse(lines=[chunk("Partial "), sse({"error": {"message": "boom", "type": "server_error"}})])
    p, client = provider([broken, OK])
    with Sleeps():
        raises(lambda: collect(p), gp.GroqAPIError)
    assert client.calls == 1


def test_non_stream_chat_retries_transient_failures_only():
    p = gp.GroqProvider.__new__(gp.GroqProvider)
    state = {"n": 0}

    async def once(self, model, messages, **kw):
        state["n"] += 1
        if state["n"] == 1:
            raise gp.GroqProvider._error_from_response(502, "{}", None)
        return "fine"
    real = gp.GroqProvider._chat_once
    gp.GroqProvider._chat_once = once
    try:
        with Sleeps():
            assert asyncio.run(p.chat("m", [])) == "fine" and state["n"] == 2
            state["n"] = 0

            async def auth(self, model, messages, **kw):
                state["n"] += 1
                raise gp.GroqAuthenticationError("bad key")
            gp.GroqProvider._chat_once = auth
            raises(lambda: asyncio.run(p.chat("m", [])), gp.GroqAuthenticationError)
            assert state["n"] == 1
    finally:
        gp.GroqProvider._chat_once = real


TOOL_BODY = json.dumps({"error": {
    "message": "Tool choice is none, but model called a tool",
    "type": "invalid_request_error", "code": "tool_use_failed", "failed_generation": "<tool_call>",
}})


def provider_recording(responses):
    p, client = provider(responses)
    seen = []
    p._payload = lambda model, messages, **k: seen.append(messages) or {}
    return p, client, seen


def test_tool_call_error_is_classified():
    err = gp.GroqProvider._error_from_response(400, TOOL_BODY, None)
    assert isinstance(err, gp.GroqToolCallError) and isinstance(err, gp.GroqAPIError)
    plain = gp.GroqProvider._error_from_response(
        400, json.dumps({"error": {"message": "Tool choice is none, but model called a tool"}}), None)
    assert isinstance(plain, gp.GroqToolCallError)            # also without the error code


def test_tool_call_error_is_retried_with_a_no_tools_note_and_then_succeeds():
    user = [{"role": "user", "content": "Where is the deployment guide for my project?"}]
    p, client, seen = provider_recording([FakeResponse(400, body=TOOL_BODY), OK])

    async def go():
        return "".join([c async for c in p.chat_stream("m", user)])
    with Sleeps():
        assert asyncio.run(go()) == "Hi there"
    assert client.calls == 2
    assert seen[0] == user                                       # first try is untouched
    assert seen[1][-1]["role"] == "system" and "no tools" in seen[1][-1]["content"].lower()
    assert seen[1][:-1] == user                                  # nothing else was changed


def test_tool_call_error_gives_up_after_two_retries_with_a_specific_error():
    p, client, seen = provider_recording([FakeResponse(400, body=TOOL_BODY)] * 3)
    with Sleeps():
        raises(lambda: collect(p), gp.GroqToolCallError)
    assert client.calls == 3
    notes = [m for m in seen[2] if m.get("content") == gp.GroqProvider.NO_TOOLS_NOTE]
    assert len(notes) == 1                                       # the note is added once, not stacked


def test_non_stream_chat_handles_tool_call_error_too():
    p = gp.GroqProvider.__new__(gp.GroqProvider)
    sent = []

    async def once(self, model, messages, **kw):
        sent.append(messages)
        if len(sent) == 1:
            raise gp.GroqProvider._error_from_response(400, TOOL_BODY, None)
        return '{"type":"message"}'
    real = gp.GroqProvider._chat_once
    gp.GroqProvider._chat_once = once
    try:
        with Sleeps():
            assert asyncio.run(p.chat("m", [{"role": "user", "content": "hi"}], json_mode=True)) == '{"type":"message"}'
    finally:
        gp.GroqProvider._chat_once = real
    assert len(sent) == 2 and "JSON" in sent[1][-1]["content"]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"Groq resilience tests passed ({len(tests)}/{len(tests)})")
