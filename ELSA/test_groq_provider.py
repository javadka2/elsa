"""Offline tests for GroqProvider; no API key or network access required."""
import asyncio
import json
from unittest.mock import patch

import httpx

from llm.groq_provider import (
    GroqAPIError,
    GroqAuthenticationError,
    GroqContextLengthError,
    GroqToolCallError,
    GroqInvalidJSONError,
    GroqPrivacyError,
    GroqProvider,
    GroqQuotaError,
    GroqRateLimitError,
)
from conversation.router import Router
from config import CHAT_MODEL, ROUTER_MODEL, VISION_MODEL


def response_handler(payloads, *, status=200, body=None, headers=None):
    def handle(request):
        payloads.append((request, json.loads(request.content)))
        content = body if body is not None else {
            "choices": [{"message": {"content": "سلام جواد"}}]
        }
        return httpx.Response(status, json=content, headers=headers)
    return handle


async def main():
    captured = []
    transport = httpx.MockTransport(response_handler(captured))
    provider = GroqProvider(api_key="test-secret-not-real", transport=transport, allow_image_upload=False)
    answer = await provider.chat(
        model=CHAT_MODEL,
        messages=[{"role": "user", "content": "سلام"}],
        temperature=0.3,
    )
    assert answer == "سلام جواد"
    request, payload = captured[-1]
    assert request.url.path == "/openai/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer test-secret-not-real"
    assert payload["model"] == CHAT_MODEL
    assert payload["max_completion_tokens"] > 0
    assert payload["reasoning_effort"] == "medium"

    # Router JSON mode is explicit and uses the faster router model.
    await provider.chat(
        model=ROUTER_MODEL,
        messages=[{"role": "user", "content": "فایل‌ها رو فهرست کن"}],
        json_mode=True,
        temperature=0.1,
    )
    _, router_payload = captured[-1]
    assert router_payload["response_format"] == {"type": "json_object"}
    assert router_payload["reasoning_effort"] == "low"

    # Private images are blocked unless the user explicitly opts in.
    try:
        await provider.chat(
            model=VISION_MODEL,
            messages=[{"role": "user", "content": "چی توی عکسه؟", "images": ["YWJj"]}],
        )
    except GroqPrivacyError:
        pass
    else:
        raise AssertionError("image upload should be disabled by default")

    image_provider = GroqProvider(
        api_key="test-secret-not-real",
        transport=httpx.MockTransport(response_handler(captured)),
        allow_image_upload=True,
    )
    await image_provider.chat(
        model=VISION_MODEL,
        messages=[{"role": "user", "content": "Describe", "images": ["YWJj"]}],
    )
    _, vision_payload = captured[-1]
    image_part = vision_payload["messages"][0]["content"][1]
    assert image_part["type"] == "image_url"
    assert image_part["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert vision_payload["model"] == VISION_MODEL

    # Streaming parser consumes server-sent events in order.
    stream_body = (
        'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"world"}}]}\n\n'
        'data: [DONE]\n\n'
    )
    stream_transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, headers={"content-type": "text/event-stream"}, content=stream_body
        )
    )
    stream_provider = GroqProvider(api_key="test-secret-not-real", transport=stream_transport)
    chunks = [
        chunk async for chunk in stream_provider.chat_stream(
            model=CHAT_MODEL,
            messages=[{"role": "user", "content": "Say hello"}],
        )
    ]
    assert chunks == ["Hello ", "world"]

    # API failures are typed and do not trigger a local fallback.
    for status, body, expected in [
        (401, {"error": {"message": "invalid key"}}, GroqAuthenticationError),
        (429, {"error": {"message": "rate limit"}}, GroqRateLimitError),
        (400, {"error": {"message": "maximum context length exceeded"}}, GroqContextLengthError),
        (500, {"error": {"message": "temporary server issue"}}, GroqAPIError),
    ]:
        error_transport = httpx.MockTransport(
            lambda request, status=status, body=body: httpx.Response(status, json=body)
        )
        error_provider = GroqProvider(api_key="test-secret-not-real", transport=error_transport)
        try:
            await error_provider.chat(
                model=CHAT_MODEL, messages=[{"role": "user", "content": "test"}]
            )
        except expected:
            pass
        else:
            raise AssertionError(f"expected {expected.__name__} for HTTP {status}")

    # HTTP 429 is not one single condition: distinguish a temporary throttle
    # (with Retry-After) from account quota exhaustion (which won't clear by waiting).
    rate_error = GroqProvider._error_from_response(
        429,
        json.dumps({"error": {"message": "Too many requests", "type": "rate_limit_error", "code": "rate_limit_exceeded"}}),
        {"retry-after": "14"},
    )
    assert isinstance(rate_error, GroqRateLimitError)
    assert rate_error.retry_after_seconds == 14.0
    quota_error = GroqProvider._error_from_response(
        429,
        json.dumps({"error": {"message": "You exceeded your current quota", "type": "insufficient_quota", "code": "insufficient_quota"}}),
        {"retry-after": "14"},
    )
    assert isinstance(quota_error, GroqQuotaError)
    assert not isinstance(quota_error, GroqRateLimitError)

    # Router transport/quota failures must propagate; they must not silently
    # fall through to a second cloud chat request or imply routing succeeded.
    class FailingRouterLLM:
        async def chat(self, **kwargs):
            raise GroqRateLimitError("simulated quota limit")

    router = Router(FailingRouterLLM())
    try:
        with patch("tools.mac.app_catalog.load_catalog", return_value=[]):
            await router.route(
                text="Find a jazz playlist in Spotify and play the first track",
                messages=[{"role": "user", "content": "Find a jazz playlist in Spotify and play the first track"}],
                tool_activity=[],
            )
    except GroqRateLimitError:
        pass
    else:
        raise AssertionError("router must surface Groq quota failures")

    # Repeated tool-call errors in planning should make at most one retry.
    for purpose, model in (("router", ROUTER_MODEL), ("app_agent", CHAT_MODEL)):
        failed = []
        failed_provider = GroqProvider(api_key="offline-test", transport=httpx.MockTransport(
            response_handler(failed, status=400, body={"error":{"code":"tool_use_failed","message":"Tool choice is none, but model called a tool"}})
        ))
        try:
            await failed_provider.chat(model=model, messages=[{"role":"user","content":"plan"}], purpose=purpose, json_mode=True)
        except GroqToolCallError:
            pass
        else:
            raise AssertionError("tool-call failure should be surfaced")
        assert len(failed) == 2, (purpose, len(failed))
        await failed_provider.close()

    class InvalidRouterLLM:
        async def chat(self, **kwargs):
            raise GroqInvalidJSONError("simulated invalid output")
    wording = "Find a jazz playlist in Spotify and play the first track"
    with patch("tools.mac.app_catalog.load_catalog", return_value=[]):
        result = await Router(InvalidRouterLLM()).route(wording, [{"role":"user","content":wording}])
    assert result["type"] == "answer" and "haven't performed" in result["response"], result

    # The optional SOCKS proxy is attached only to this Groq client. It does
    # not mutate process-wide proxy environment variables.
    captured_options = {}

    class CapturingClient:
        async def aclose(self):
            return None

    def fake_async_client(**kwargs):
        captured_options.update(kwargs)
        return CapturingClient()

    with patch("llm.groq_provider.httpx.AsyncClient", side_effect=fake_async_client):
        proxied = GroqProvider(
            api_key="test-secret-not-real",
            proxy_url="socks5h://127.0.0.1:10980",
        )
        proxied._get_client()
        assert captured_options["proxy"] == "socks5h://127.0.0.1:10980"
        assert captured_options["trust_env"] is False
        await proxied.close()

    await provider.close()
    await image_provider.close()
    await stream_provider.close()
    print("Groq provider offline tests passed (10 checks) ✅")


if __name__ == "__main__":
    asyncio.run(main())
