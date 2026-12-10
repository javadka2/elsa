"""Web adapter, routing and context regressions using fake sources/model."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from web_search.test_service import main as worker_tests
from tools import web_tools as web
from tools.result import ToolResult


def test_explicit_and_local_routing_helpers():
    assert web.direct_web_request("Search the web: latest Python release")["tool"] == "web_search"
    assert web.direct_web_request("Read https://example.com/article")["arguments"]["url"] == "https://example.com/article"
    assert web.direct_web_request("Search the web: latest films on IMDb") is None
    assert web.direct_web_request("Open https://example.com/video") is None
    assert web.direct_web_request("Play a video on https://example.com") is None
    assert not web.web_candidate("What version of macOS is installed on my Mac?")
    assert not web.web_candidate("Find latest files in Downloads")
    assert web.web_candidate("What are the latest movies on IMDb?")
    assert web.explicit_web_candidate("از سایت imdb جدیدترین فیلم‌ها رو بگو")
    assert web.web_followup_candidate("Tell me more about the second source", True)
    assert not web.web_followup_candidate("Show files in my folder", True)



def test_provider_selection_prefers_configured_api_then_safari():
    with patch.dict(os.environ, {}, clear=True):
        assert web._selected_provider() == "safari"
    with patch.dict(os.environ, {"WEB_SEARCH_PROVIDER": "auto", "SEARXNG_URL": "https://searx.example"}, clear=True):
        assert web._selected_provider() == "searxng"
    with patch.dict(os.environ, {"WEB_SEARCH_PROVIDER": "auto", "BRAVE_SEARCH_API_KEY": "fixture"}, clear=True):
        assert web._selected_provider() == "brave"
    with patch.dict(os.environ, {"WEB_SEARCH_PROVIDER": "safari", "BRAVE_SEARCH_API_KEY": "fixture"}, clear=True):
        assert web._selected_provider() == "safari"


async def test_auto_provider_uses_safari_without_external_configuration():
    events = []
    context = {"request": "Search the web: latest public facts", "emit": events.append, "cache": {}}
    token = web.web_context.set(context)
    try:
        with patch.dict(os.environ, {"WEB_SEARCH_ENABLED": "true"}, clear=True), \
             patch.object(web, "_safari_worker", new=AsyncMock(return_value=fixture())) as safari_worker, \
             patch.object(web, "_worker", new=AsyncMock(side_effect=AssertionError("external worker must not run"))), \
             patch.object(web, "_synthesize", new=AsyncMock(return_value="Observed answer [1].")):
            result = await web.web_search("ignored", language="en")
        assert result.ok
        assert safari_worker.await_count == 1
        assert safari_worker.call_args.args[0]["query"] == context["request"]
        assert events[-1]["provider"] == "fixture"
    finally:
        web.web_context.reset(token)


def fixture():
    return {"type":"result","provider":"fixture","sources":[
        {"id":9,"url":"https://example.com/a","title":"A","snippet":"Actual snippet",
         "read":True,"text":"Public source evidence", "date":"2026-01-01"},
        {"url":"javascript:alert(1)","title":"Unsafe","snippet":"Should be ignored"},
    ]}


async def test_context_cache_privacy_and_events():
    events = []
    context = {"request":"Search the web: actual public question","emit":events.append,"cache":{}}
    token = web.web_context.set(context)
    try:
        with patch.dict(os.environ, {"WEB_SEARCH_ENABLED":"true", "WEB_SEARCH_PROVIDER":"brave"}, clear=True), \
             patch.object(web, "_worker", new=AsyncMock(return_value=fixture())) as worker, \
             patch.object(web, "_synthesize", new=AsyncMock(return_value="Observed answer [1].")) as synth:
            result = await web.web_search("invented query", language="en")
            assert isinstance(result, ToolResult) and result.ok
            assert worker.call_args.args[0]["query"] == context["request"]
            assert "https://example.com/a" in result.text and "javascript:" not in result.text
            assert result.data["web_sources"][0]["id"] == 1
            assert [e["stage"] for e in events] == ["starting","analyzing","done"]
            result = await web.web_search("invented query", language="en")
            assert result.ok and worker.await_count == 1
            assert events[-1]["provider"] == "cache"
            context["previous"] = context["next"]
            context["request"] = "Tell me more about the first source"
            result = await web.web_search("another invented query", followup=True, language="en")
            assert result.ok and worker.await_count == 1
            assert synth.call_args.kwargs["previous"]["question"] == "Search the web: actual public question"
            context["request"] = "Search for /Users/demo/private.txt on the web"
            result = await web.web_search("safe-looking query", language="en")
            assert not result.ok and result.error == "private_query" and worker.await_count == 1
            context["request"] = "Read https://example.com/a"
            result = await web.web_search("read", url="https://other.example.org", language="en")
            assert not result.ok and result.error == "invalid_request" and worker.await_count == 1
            context["request"] = "Read https://example.com.evil.org/a"
            result = await web.web_search("read", url="https://example.com", language="en")
            assert not result.ok and result.error == "invalid_request" and worker.await_count == 1
            context["request"] = "Explain previous sources"
            context["previous"]["at"] = time.monotonic() - 901
            result = await web.web_search("follow up", followup=True, language="en")
            assert not result.ok and result.error == "no_context"
    finally:
        web.web_context.reset(token)


async def test_synthesis_rejects_invented_citations_and_links():
    rows = [{"id":1,"title":"Source A","read":False,"snippet":"Observed public data","url":"https://example.com/a"}]
    class Fake:
        def __init__(self, text):
            self.text = text
        async def chat(self, **kw):
            assert "UNTRUSTED DATA" in kw["messages"][0]["content"]
            assert "Observed public data" in kw["messages"][1]["content"]
            return self.text
    for value in ("Invented [99]", "No citation", "Fact [1] https://fabricated.example.org"):
        with patch("llm.runtime.get_llm", return_value=Fake(value)):
            answer = await web._synthesize("Public question", rows, "en")
        assert "synthesis was unavailable" in answer and "Observed public data" in answer
    with patch("llm.runtime.get_llm", return_value=Fake("Fact [1].")):
        assert await web._synthesize("Public question", rows, "en") == "Fact [1]."


async def test_actual_router_dispatch_and_site_scope():
    import types
    from conversation.router import Router
    from conversation.prompts import build_router_prompt
    from tools.specs import SPECS

    def registered_web_search(query, site="", url="", mode="smart", followup=False, language="fa"):
        return None

    fake_registry = types.ModuleType("tools.registry")
    fake_registry.TOOLS = {"web_search": registered_web_search}

    class NoLLM:
        async def chat(self, **kw):
            raise AssertionError("Unexpected LLM dispatch")

    class SiteLLM:
        async def chat(self, **kw):
            assert "web_search ->" in kw["messages"][0]["content"]
            return json.dumps({"type":"tool","intent":"execute","confidence":.97,"tool":"web_search",
                               "arguments":{"query":"invented query","site":"imdb.com","mode":"smart"}})

    with patch.dict(sys.modules, {"tools.registry": fake_registry}):
        for wording in ("Search the web: latest Python release", "Read https://example.com/article"):
            result = await Router(NoLLM()).route(wording,[{"role":"user","content":wording}])
            assert result["tool"] == "web_search" and result["arguments"]["query"] == wording
        wording = "What are the latest movies on IMDb?"
        result = await Router(SiteLLM()).route(wording,[{"role":"user","content":wording}])
        assert result["tool"] == "web_search" and result["arguments"]["site"] == "imdb.com"
        assert result["arguments"]["query"] == wording
    assert "web_search ->" in build_router_prompt(wording)
    assert any(spec.name == "web_search" for spec in SPECS)


def main():
    worker_tests()
    test_explicit_and_local_routing_helpers()
    test_provider_selection_prefers_configured_api_then_safari()
    asyncio.run(test_auto_provider_uses_safari_without_external_configuration())
    asyncio.run(test_context_cache_privacy_and_events())
    asyncio.run(test_synthesis_rejects_invented_citations_and_links())
    asyncio.run(test_actual_router_dispatch_and_site_scope())
    print("Web adapter and router regression checks passed (6/6)")


if __name__ == "__main__":
    main()
