"""Role plan + failover across providers (offline, fake backends)."""
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import ROUTER_MODEL, VISION_MODEL
from llm.groq_provider import (
    GroqAPIError, GroqAuthenticationError, GroqConnectionError, GroqPrivacyError,
    GroqProvider, GroqRateLimitError, _with_status,
)
from llm.cloudflare_provider import CloudflareProvider
from llm.multi_provider import (
    MultiProvider, build_llm, cooldown_seconds, load_plan, parse_chain,
)


class Backend:
    def __init__(self, name, script=None):
        self.name, self.script, self.calls, self.closed = name, list(script or []), [], False

    async def chat(self, model, messages, **kw):
        self.calls.append((model, kw.get("purpose")))
        step = self.script.pop(0) if self.script else f"{self.name}:{model}"
        if isinstance(step, Exception):
            raise step
        return step

    async def chat_stream(self, model, messages, **kw):
        self.calls.append((model, kw.get("purpose")))
        step = self.script.pop(0) if self.script else [f"{self.name}:{model}"]
        for item in step:
            if isinstance(item, Exception):
                raise item
            yield item

    async def close(self):
        self.closed = True


CHAIN = [("cloudflare", "@cf/google/gemma-4-26b-a4b-it"), ("groq", "openai/gpt-oss-20b")]


def make(plan, cf=None, groq=None, now=None):
    tick = [0.0]
    mp = MultiProvider(plan, backends={"cloudflare": cf or Backend("cf"), "groq": groq or Backend("groq")},
                       clock=lambda: tick[0],
                       wall_clock=lambda: now or datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc))
    return mp, tick


def test_plan_parsing_and_default_is_plain_groq():
    assert parse_chain("cloudflare:@cf/x, groq:y ,z") == [("cloudflare", "@cf/x"), ("groq", "y"), ("groq", "z")]
    assert load_plan({"ELSA_CHAIN_ROUTER": "cloudflare:@cf/x", "ELSA_CHAIN_NONSENSE": "a"}) == {"router": [("cloudflare", "@cf/x")]}
    assert type(build_llm(env={})) is GroqProvider                      # nothing configured: unchanged
    assert isinstance(build_llm(env={"ELSA_CHAIN_CHAT": "groq:a"}), GroqProvider)
    assert isinstance(CloudflareProvider(), GroqProvider)


async def test_roles_pick_their_own_models():
    mp, _ = make({"router": CHAIN, "web": [("cloudflare", "@cf/web")]})
    assert await mp.chat(ROUTER_MODEL, [], purpose=None) == "cf:@cf/google/gemma-4-26b-a4b-it"
    assert await mp.chat("anything", [], purpose="web_search") == "cf:@cf/web"
    # a role without a chain passes straight through to Groq with the caller's model
    assert await mp.chat("openai/gpt-oss-120b", [], purpose="expert") == "groq:openai/gpt-oss-120b"
    assert await mp.chat("openai/gpt-oss-120b", []) == "groq:openai/gpt-oss-120b"
    assert mp.role_for(VISION_MODEL, None) == "vision" and mp.role_for("m", "emotion") == "emotion"
    assert mp._backends["groq"].calls[0][1] == "expert"                 # explicit purpose kept for budgeting


async def test_failover_and_cooldown():
    cf = Backend("cf", [GroqRateLimitError("slow", retry_after_seconds=20, code="rate_limit_exceeded")])
    mp, tick = make({"router": CHAIN}, cf=cf)
    assert await mp.chat(ROUTER_MODEL, []) == "groq:openai/gpt-oss-20b"      # fell back
    assert await mp.chat(ROUTER_MODEL, []) == "groq:openai/gpt-oss-20b"      # cf skipped while cooling down
    assert len(cf.calls) == 1
    tick[0] += 21
    assert await mp.chat(ROUTER_MODEL, []) == "cf:@cf/google/gemma-4-26b-a4b-it"   # recovered
    assert len(cf.calls) == 2


async def test_daily_limit_sleeps_until_utc_midnight_and_last_candidate_always_tries():
    daily = GroqRateLimitError("empty", code="daily_limit")
    assert 11.9 * 3600 < cooldown_seconds(daily, datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)) <= 12 * 3600
    assert cooldown_seconds(GroqAuthenticationError("x")) == 3600
    assert cooldown_seconds(_with_status(GroqAPIError("boom"), 503)) == 30
    assert cooldown_seconds(GroqAPIError("bad json")) == 0
    # both candidates fail: the last error is raised, and the last candidate is never skipped later
    cf = Backend("cf", [GroqConnectionError("down"), GroqConnectionError("down")])
    groq = Backend("groq", [GroqRateLimitError("x", retry_after_seconds=60), "ok"])
    mp, _ = make({"router": CHAIN}, cf=cf, groq=groq)
    try:
        await mp.chat(ROUTER_MODEL, [])
        raise AssertionError("must raise when every candidate failed")
    except GroqRateLimitError:
        pass
    assert await mp.chat(ROUTER_MODEL, []) == "ok"                      # groq tried again although cooling


async def test_privacy_and_unexpected_errors_never_fail_over():
    cf = Backend("cf", [GroqPrivacyError("image upload not allowed")])
    mp, _ = make({"vision": [("cloudflare", "@cf/v"), ("groq", "q")]}, cf=cf)
    try:
        await mp.chat("m", [], purpose="vision")
        raise AssertionError
    except GroqPrivacyError:
        pass
    assert not mp._backends["groq"].calls
    cf2 = Backend("cf", [ValueError("programming error")])
    mp2, _ = make({"router": CHAIN}, cf=cf2)
    try:
        await mp2.chat(ROUTER_MODEL, [])
        raise AssertionError
    except ValueError:
        pass


async def collect(mp, **kw):
    return [c async for c in mp.chat_stream("m", [], **kw)]


async def test_stream_fails_over_only_before_the_first_chunk():
    cf = Backend("cf", [[GroqConnectionError("down")]])
    mp, _ = make({"chat": [("cloudflare", "@cf/c"), ("groq", "g")]}, cf=cf)
    assert await collect(mp) == ["groq:g"]
    cf2 = Backend("cf", [["Hel", GroqConnectionError("dropped mid-answer")]])
    mp2, _ = make({"chat": [("cloudflare", "@cf/c"), ("groq", "g")]}, cf=cf2)
    got = []
    try:
        async for chunk in mp2.chat_stream("m", []):
            got.append(chunk)
        raise AssertionError
    except GroqConnectionError:
        pass
    assert got == ["Hel"] and not mp2._backends["groq"].calls           # no spliced second answer


async def test_close_closes_every_backend():
    mp, _ = make({"chat": CHAIN})
    await mp.close()
    assert all(b.closed for b in mp._backends.values())


def test_cloudflare_payload_and_errors():
    cf = CloudflareProvider()
    msgs = [{"role": "user", "content": "hi"}]
    payload = cf._payload("@cf/google/gemma-4-26b-a4b-it", msgs, stream=False, temperature=0.2, json_mode=True, purpose="router")
    assert "max_tokens" in payload and "max_completion_tokens" not in payload
    assert "response_format" not in payload and "reasoning_effort" not in payload
    assert payload["messages"][-1]["role"] == "system" and "JSON" in payload["messages"][-1]["content"]
    daily = CloudflareProvider._error_from_response(
        429, '{"errors":[{"code":4006,"message":"you have used up your daily free allocation of 10,000 neurons"}]}')
    assert isinstance(daily, GroqRateLimitError) and daily.code == "daily_limit"
    assert isinstance(CloudflareProvider._error_from_response(401, "{}"), GroqAuthenticationError)
    assert "Cloudflare" in str(CloudflareProvider._error_from_response(403, "{}"))


async def test_cloudflare_provider_real_request_path():
    """Drive the real provider code through a fake HTTP transport."""
    import json
    import httpx
    import os
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"] = str(request.url), request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{\"ok\": true}"}}],
                                         "usage": {"prompt_tokens": 5, "completion_tokens": 3}})

    os.environ["CLOUDFLARE_ACCOUNT_ID"], os.environ["CLOUDFLARE_API_TOKEN"] = "acct123", "tok456"
    try:
        provider = CloudflareProvider(transport=httpx.MockTransport(handler))
        text = await provider.chat("@cf/google/gemma-4-26b-a4b-it", [{"role": "user", "content": "route this"}],
                                   json_mode=True, purpose="router")
        await provider.close()
    finally:
        del os.environ["CLOUDFLARE_ACCOUNT_ID"], os.environ["CLOUDFLARE_API_TOKEN"]
    assert text == '{"ok": true}'
    assert seen["url"] == "https://api.cloudflare.com/client/v4/accounts/acct123/ai/v1/chat/completions", seen["url"]
    assert seen["auth"] == "Bearer tok456"
    assert seen["body"]["model"] == "@cf/google/gemma-4-26b-a4b-it" and "max_tokens" in seen["body"]
    assert "response_format" not in seen["body"] and "reasoning_effort" not in seen["body"]


async def test_missing_cloudflare_credentials_fall_back_to_groq():
    import os
    for key in ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"):
        os.environ.pop(key, None)
    import llm.cloudflare_provider as cp
    real = cp.get_cloudflare_credentials
    def missing():
        raise cp.CloudflareCredentialError("Cloudflare credentials are missing")
    cp.get_cloudflare_credentials = missing
    try:
        groq = Backend("groq")
        mp = MultiProvider({"router": CHAIN}, backends={"groq": groq}, backend_factory=lambda n: CloudflareProvider(),
                           clock=lambda: 0.0)
        assert await mp.chat(ROUTER_MODEL, []) == "groq:openai/gpt-oss-20b"
    finally:
        cp.get_cloudflare_credentials = real


async def test_only_groq_gets_the_vpn_proxy():
    mp = MultiProvider({"router": CHAIN}, proxy_url="socks5h://127.0.0.1:1080")
    assert mp._backend("groq").proxy_url == "socks5h://127.0.0.1:1080"
    assert mp._backend("cloudflare").proxy_url is None
    assert CloudflareProvider(proxy_url="socks5h://127.0.0.1:1080").proxy_url is None     # even if passed in


async def test_daily_limit_skips_every_model_of_that_provider():
    chain = [("cloudflare", "@cf/a"), ("cloudflare", "@cf/b"), ("groq", "g")]
    cf = Backend("cf", [GroqRateLimitError("empty", code="daily_limit")])
    mp, _ = make({"router": chain}, cf=cf)
    assert await mp.chat(ROUTER_MODEL, []) == "groq:g"
    assert await mp.chat(ROUTER_MODEL, []) == "groq:g"
    assert len(cf.calls) == 1, "the second Cloudflare model must not be tried while the account is empty"


async def main():
    test_plan_parsing_and_default_is_plain_groq()
    test_cloudflare_payload_and_errors()
    for t in (test_roles_pick_their_own_models, test_failover_and_cooldown,
              test_daily_limit_sleeps_until_utc_midnight_and_last_candidate_always_tries,
              test_privacy_and_unexpected_errors_never_fail_over,
              test_stream_fails_over_only_before_the_first_chunk, test_close_closes_every_backend,
              test_cloudflare_provider_real_request_path,
              test_missing_cloudflare_credentials_fall_back_to_groq,
              test_only_groq_gets_the_vpn_proxy,
              test_daily_limit_skips_every_model_of_that_provider):
        await t()
        print("ok", t.__name__)
    print("Multi-provider role plan checks passed.")


if __name__ == "__main__":
    asyncio.run(main())
