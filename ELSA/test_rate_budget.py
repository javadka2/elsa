"""Offline admission, retry and usage contracts. No real API calls."""
import asyncio
import httpx
from llm.rate_budget import RateBudget, AdmissionDeferred, duration_seconds
from llm.groq_provider import GroqProvider, GroqRateLimitError
from tools.mac.app_agent import compact_planner_messages
from config import CHAT_MODEL, GROQ_APP_MAX_COMPLETION_TOKENS

async def main():
    assert duration_seconds("2m59.56s") == 179.56
    assert duration_seconds("750ms") == .75
    assert duration_seconds("garbage") is None
    assert duration_seconds("nan") is None
    tick = [100.0]
    waits = []
    async def sleep(seconds):
        waits.append(seconds)
        tick[0] += seconds
    manager = RateBudget(clock=lambda: tick[0], sleep=sleep)
    headers = {"x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "50",
               "x-ratelimit-reset-tokens": "5s", "x-ratelimit-remaining-requests": "5",
               "x-ratelimit-reset-requests": "1h"}
    manager.observe_headers("m", headers)
    async with manager.slot("m", [{"content":"question"}]):
        assert 5 < waits[-1] < 6
        try:
            async with manager.slot("m", [{"content":"summary"}], background=True):
                raise AssertionError("background must defer")
        except AdmissionDeferred:
            pass
    manager.observe_headers("m", {**headers, "x-ratelimit-remaining-requests":"0"})
    try:
        async with manager.slot("m", []):
            raise AssertionError("daily limit must fail before dispatch")
    except AdmissionDeferred as exc:
        assert str(exc) == "daily request limit"
    assert manager.active_foreground == 0
    manager.usage("m","chat",200,{"prompt_tokens":300,"completion_tokens":20})
    manager.usage("m","chat",429)
    report = manager.snapshot()["m:chat"]
    assert report["total_tokens"] == 320 and report["rate_limits"] == 1
    assert report["measured_responses"] == 1

    calls = []
    def handler(request):
        import json
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after":"0"}, json={"error":{"message":"tokens per minute"}})
        return httpx.Response(200, json={"choices":[{"message":{"content":"ok"}}],
                  "usage":{"prompt_tokens":100,"completion_tokens":7,"total_tokens":107}})
    provider = GroqProvider(api_key="offline-test", transport=httpx.MockTransport(handler))
    provider._budget = RateBudget(clock=lambda: tick[0], sleep=sleep)
    answer = await provider.chat(CHAT_MODEL,[{"role":"user","content":"test"}],purpose="app_agent",json_mode=True)
    assert answer == "ok" and len(calls) == 2
    assert calls[-1]["max_completion_tokens"] <= GROQ_APP_MAX_COMPLETION_TOKENS
    assert provider.usage_snapshot()[CHAT_MODEL+":app_agent"]["total_tokens"] == 107
    try:
        await provider.chat(CHAT_MODEL,[{"role":"user","content":"summary"}],purpose="summary")
        raise AssertionError("no known headroom: summary must defer")
    except GroqRateLimitError:
        pass
    assert len(calls) == 2
    await provider.close()

    messages = [{"role":"system","content":"rules"},{"role":"user","content":"Original task"}]
    for i in range(5):
        messages.extend([{"role":"assistant","content":'{"action":"read"}'},
                         {"role":"user","content":f"Observation {i}: " + "x"*3000}])
    shortened = compact_planner_messages(messages)
    assert shortened[1] == messages[1] and shortened[-4:] == messages[-4:]
    assert sum(len(m["content"]) for m in shortened) < sum(len(m["content"]) for m in messages)
    from llm.rate_budget import fit_request, estimate_input
    from llm.groq_provider import GroqRequestBudgetError
    oversized = [{"role":"system","content":"rules"}, {"role":"user","content":"x"*18000},
                 {"role":"assistant","content":"old answer"}, {"role":"user","content":"new task"}]
    fitted, cap = fit_request(oversized,8192,8000,"chat")
    assert fitted[0] == oversized[0] and fitted[-1] == oversized[-1]
    assert estimate_input(fitted)+cap <= 8000
    assert isinstance(GroqProvider._error_from_response(413,
        '{"error":{"message":"Request too large on tokens per minute (TPM): Limit 8000, Requested 8856"}}'),GroqRequestBudgetError)
    # A rejected oversized request is retried once with a smaller payload,
    # even if the limit was already known. No previous task is re-executed.
    import json
    requests = []
    def too_large_once(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return httpx.Response(413, json={"error":{"message":"Request too large on tokens per minute (TPM): Limit 8000, Requested 8856"}})
        return httpx.Response(200, json={"choices":[{"message":{"content":"ok"}}]})
    p = GroqProvider(api_key="offline-test", transport=httpx.MockTransport(too_large_once))
    p._rate_budget().budgets[CHAT_MODEL].limit = 8000
    long_context = [{"role":"system","content":"r"*10000},{"role":"user","content":"current task"}]
    assert await p.chat(CHAT_MODEL,long_context,purpose="chat") == "ok"
    assert len(requests)==2
    assert requests[1]["max_completion_tokens"] < requests[0]["max_completion_tokens"]
    assert requests[1]["messages"][-1]["content"] == "current task"
    await p.close()
    from conversation.prompts import build_router_prompt
    from config import ROUTER_MODEL
    from unittest.mock import patch
    provider = GroqProvider(api_key="offline-test")
    with patch("tools.specs.installed_app_names",return_value=["studio editor"]):
        for task in ("Play jazz on Studio Editor", "Create a document in Studio Editor and export it as PDF",
                     "Analyze project ~/Desktop/python/example", "Find my photos and show them",
                     "با برنامه تدوینگر یک سند بساز و ذخیره کن"):
            messages = [{"role":"system","content":build_router_prompt(task)},
                        {"role":"user","content":task}]
            payload=provider._payload(ROUTER_MODEL,messages,stream=False,temperature=.1,json_mode=True,purpose="router")
            assert payload["messages"][-1]["content"]==task
            assert estimate_input(messages)+payload["max_completion_tokens"] <= 8000
            assert payload["max_completion_tokens"] <= 768
    # Exercise the actual router assembly through a mock HTTP transport,
    # including current wording, long previous turns and execution history.
    from conversation.router import Router
    routed = []
    def route_handler(req):
        payload=json.loads(req.content)
        routed.append(payload)
        return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps({
            "type":"tool","intent":"execute","confidence":.97,"tool":"app_do",
            "arguments":{"request":"Find a jazz playlist in Studio Editor","app":"Studio Editor"}
        })}}]})
    router_provider=GroqProvider(api_key="offline-test",transport=httpx.MockTransport(route_handler))
    task="Find a jazz playlist in Studio Editor"
    history=[{"role":"user","content":"old context "*2000},
             {"role":"assistant","content":"prior answer"},
             {"role":"user","content":task}]
    # The catalog is deliberately unavailable in this fixture: exercise the
    # semantic fallback, not the new exact-installed-app dispatch shortcut.
    with patch("tools.specs.installed_app_names",return_value=["studio editor"]), patch("tools.mac.app_catalog.load_catalog",return_value=[]):
        result=await Router(router_provider).route(task,history)
    assert result["tool"]=="app_do" and result["arguments"]["request"]==task, result
    assert len(routed)==1
    assert routed[0]["messages"][-1]["content"]==task
    assert routed[0]["max_completion_tokens"]<=768
    await router_provider.close()
    await provider.close()
    await test_budget_learns_real_usage_so_short_persian_turns_do_not_wait()
    print("Rate budget regression checks passed.")

async def test_budget_learns_real_usage_so_short_persian_turns_do_not_wait():
    """Regression for 11-14 s waits on tiny messages: the byte-based estimate over-counted
    Persian prompts and a full 2048-token reply was reserved even for replies of ~150 tokens."""
    import sys
    from llm.rate_budget import RateBudget
    tick, slept = [0.0], []

    async def fake_sleep(seconds):
        slept.append(round(seconds, 1))
        tick[0] += seconds

    budget = RateBudget(clock=lambda: tick[0], sleep=fake_sleep)
    headers = {"x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "5400",
               "x-ratelimit-reset-tokens": "11s"}
    messages = [{"role": "system", "content": "سلام دنیا، حالت چطوره؟ " * 300}, {"role": "user", "content": "hi"}]
    budget.observe_headers("m", headers)
    async with budget.slot("m", messages, estimated_output=2048):
        pass
    assert slept and slept[0] >= 10, slept                       # raw estimate + 2048 > what is left: it waits
    budget.usage("m", "chat", 200, {"prompt_tokens": 2300, "completion_tokens": 190,
                                    "prompt_tokens_details": {"cached_tokens": 1800}})
    assert budget.input_ratio["m"] == 0.45 and budget.reserved_output("m", 2048) == 512
    slept.clear()
    budget.observe_headers("m", headers)
    async with budget.slot("m", messages, estimated_output=2048):
        pass
    assert slept == [], slept                                    # same request now starts immediately
    # a very long answer is still allowed and learned from: the reserve grows again
    budget.usage("m", "chat", 200, {"prompt_tokens": 2300, "completion_tokens": 1800})
    assert budget.reserved_output("m", 2048) > 512
    assert budget.reserved_output("other-model", 2048) == 2048   # unknown model: unchanged behaviour


if __name__ == "__main__":
    asyncio.run(main())
