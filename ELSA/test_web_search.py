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
from search.web_sources import (
    authority_profile, rank_and_diversify, source_content_similarity,
    source_independence_profiles, source_relationship, topic_authority_profile,
)
from tools.result import ToolResult
from test_cross_source import main as cross_source_tests


def test_explicit_and_local_routing_helpers():
    assert web.direct_web_request("Search the web: latest Python release")["tool"] == "web_search"
    assert web.direct_web_request("Read https://example.com/article")["arguments"]["url"] == "https://example.com/article"
    natural_imdb = "elsa what are newest movies in IMDB?"
    natural_route = web.direct_web_request(natural_imdb)
    assert natural_route["tool"] == "web_search"
    assert natural_route["arguments"]["query"] == natural_imdb
    assert natural_route["arguments"]["site"] == "imdb.com"
    for query in ("What are newest games in Steam?", "What are newest games in Par30Game?", "what are newst games in steam?"):
        assert web.direct_web_request(query)["tool"] == "web_search"
        assert web.web_candidate(query)
    go_to_search = "go to par30game and search what are newest games"
    assert web.direct_web_request(go_to_search)["tool"] == "web_search"
    assert web.web_candidate(go_to_search)
    explicit_imdb = "Search the web: elsa what are newest movies in IMDB?"
    explicit_route = web.direct_web_request(explicit_imdb)
    assert explicit_route["tool"] == "web_search"
    assert explicit_route["arguments"]["query"] == explicit_imdb
    assert explicit_route["arguments"]["site"] == "imdb.com"
    assert web.web_candidate(natural_imdb)
    assert web.direct_web_request("Search the web: latest films on IMDb")["arguments"]["site"] == "imdb.com"
    assert web.direct_web_request("Who is Robert Downey Jr?")["tool"] == "web_search"
    assert web.direct_web_request("Tell me about quantum computing")["tool"] == "web_search"
    assert web.direct_web_request("پرفروش ترین فیلم های تاریخ سینما")["tool"] == "web_search"
    assert web.direct_web_request("Tell me about Interstellar in IMDb")["arguments"]["site"] == "imdb.com"
    assert web.direct_web_request("Who is my manager?") is None
    assert web.direct_web_request("Open https://example.com/video") is None
    assert web.direct_web_request("Play a video on https://example.com") is None
    assert not web.web_candidate("What version of macOS is installed on my Mac?")
    assert not web.web_candidate("Find latest files in Downloads")
    assert web.web_candidate("What are the latest movies on IMDb?")
    assert web.web_candidate("Open YouTube")
    assert web.web_candidate("Open par30games.net")
    persian_site_task = "برو تو یوتیوب و یه ویدیو پلی کن"
    assert web.web_candidate(persian_site_task)
    assert web.direct_web_link_action(persian_site_task, True) is None
    from conversation.prompts import build_router_prompt
    site_prompt = build_router_prompt(persian_site_task)
    assert "app_do ->" in site_prompt and 'app="Safari"' in site_prompt
    read_prompt = build_router_prompt("جدیدترین فیلم‌های IMDb رو بگو")
    assert "web_search ->" in read_prompt and "app_do ->" not in read_prompt
    assert web.direct_web_link_action("Open YouTube", True) is None
    assert web.direct_web_link_action("Open YouTube and play a video", True) is None
    assert web.direct_web_link_action("باز کن یوتیوب و یه ویدیو پلی کن", True) is None
    assert web.direct_web_link_action("Play a video on YouTube", True) is None
    assert web.direct_web_link_action("Play the trailer on YouTube", True)["arguments"]["action"] == "play"
    assert not web.web_candidate("Open Spotify")
    assert web.explicit_web_candidate("از سایت imdb جدیدترین فیلم‌ها رو بگو")
    assert web.web_followup_candidate("Tell me more about the second source", True)
    assert not web.web_followup_candidate("Show files in my folder", True)
    download = web.direct_web_link_action("Open the download link", True)
    assert download["tool"] == "web_link_action"
    assert download["arguments"]["action"] == "open"
    assert download["arguments"]["kind"] == "download"
    explicit_download = web.direct_web_link_action("Download the game", True)
    assert explicit_download["arguments"]["action"] == "download"
    listed_download = web.direct_web_link_action("Show me the download link", True)
    assert listed_download["arguments"]["action"] == "list"
    video = web.direct_web_link_action("Play the trailer", True)
    assert video["arguments"]["action"] == "play" and video["arguments"]["kind"] == "video"
    assert web.direct_web_link_action("Open the download link", False) is None
    assert web.direct_web_link_action("Tell me more about the trailer", True) is None
    fa_download = web.direct_web_link_action("لینک دانلود رو باز کن", True)
    assert fa_download["arguments"]["action"] == "open" and fa_download["arguments"]["kind"] == "download"
    fa_play = web.direct_web_link_action("تریلرش رو پلی کن", True)
    assert fa_play["arguments"]["action"] == "play" and fa_play["arguments"]["kind"] == "video"
    fa_list = web.direct_web_link_action("لینک دانلود رو نشون بده", True)
    assert fa_list["arguments"]["action"] == "list" and fa_list["arguments"]["kind"] == "download"





def test_explicit_hybrid_scope_and_topic_extraction():
    english = "Search my files and the web for Docker migration"
    persian = "فایل‌های من و اینترنت رو برای Docker migration جست‌وجو کن"
    assert web.hybrid_search_candidate(english)
    assert web.hybrid_search_candidate(persian)
    assert web._hybrid_topic_query(english) == "Docker migration"
    assert web._hybrid_topic_query(persian) == "Docker migration"
    assert web._hybrid_topic_query("Search for Docker migration in my files and on the web") == "Docker migration"
    assert web._hybrid_topic_query("Docker migration رو هم تو فایل‌هام هم اینترنت جست‌وجو کن") == "Docker migration"
    assert web.direct_hybrid_request(english)["tool"] == "hybrid_search"
    assert web.direct_hybrid_request(english)["arguments"]["mode"] == "smart"
    assert web.direct_hybrid_request("Deep search my files and the web for Docker")["arguments"]["mode"] == "deep"
    assert not web.hybrid_search_candidate("Search my files for Docker migration")
    assert not web.hybrid_search_candidate("Search the web for Docker migration")
    assert not web.hybrid_search_candidate("What is the difference between my files and the web?")


async def test_hybrid_search_keeps_local_and_remote_evidence_separate():
    query = "Search my files and the web for Docker migration"
    local_result = ToolResult(
        text="LOCAL_ONLY_SENTINEL: private draft found.",
        data={"items":[{"path":"/tmp/private-draft.txt","name":"private-draft.txt","kind":"text"}],"count":1},
    )
    web_result = ToolResult(
        text="Public web answer with source citations.",
        data={"web_sources":[{"title":"Public Docker guide","url":"https://example.org/docker"}],
              "evidence_audit":{"verification_status":"completed"}},
    )
    captured = {}
    parent = {"request":query,"cache":{},"emit":lambda event: None}
    token = web.web_context.set(parent)
    try:
        async def fake_web_search(public_query, **kwargs):
            child = web.web_context.get()
            captured.update({
                "query":public_query,
                "context_request":child.get("request"),
                "context_keys":sorted(child.keys()),
            })
            assert "LOCAL_ONLY_SENTINEL" not in repr(child)
            child["next"] = {"at":123.0,"sources":[{"title":"Public Docker guide","url":"https://example.org/docker"}]}
            return web_result

        with patch("tools.file_query_tools.deep_search", new=AsyncMock(return_value=local_result)) as local_search, \
             patch.object(web, "web_search", new=AsyncMock(side_effect=fake_web_search)) as remote_search:
            result = await web.hybrid_search(query, language="en")

        assert result.ok
        assert local_search.await_args.args[0] == "Docker migration"
        assert remote_search.await_args.args[0] == "Docker migration"
        assert captured["query"] == captured["context_request"] == "Docker migration"
        assert "LOCAL_ONLY_SENTINEL" not in repr(captured)
        assert parent["next"]["sources"][0]["title"] == "Public Docker guide"
        assert parent["next"]["hybrid"]["local_items"][0]["name"] == "private-draft.txt"
        assert result.data["hybrid"]["privacy"]["local_file_content_sent_to_web"] is False
        assert result.data["hybrid"]["privacy"]["local_file_paths_sent_to_web"] is False
        assert result.data["items"][0]["name"] == "private-draft.txt"
        assert "LOCAL_ONLY_SENTINEL" in result.text
        assert "Public web answer" in result.text
    finally:
        web.web_context.reset(token)


async def test_hybrid_search_fails_closed_for_private_identifiers_and_requires_both_scopes():
    private_query = "Search my files and the web for /Users/alex/private.txt"
    with patch("tools.file_query_tools.deep_search", new=AsyncMock()) as local_search, \
         patch.object(web, "web_search", new=AsyncMock()) as remote_search:
        private = await web.hybrid_search(private_query, language="en")
        assert not private.ok and private.error == "private_query"
        assert local_search.await_count == 0 and remote_search.await_count == 0

        denied = await web.hybrid_search("Search my files for Docker migration", language="en")
        assert not denied.ok and denied.error == "consent_required"
        assert local_search.await_count == 0 and remote_search.await_count == 0

def test_provider_selection_prefers_configured_api_then_safari():
    with patch.dict(os.environ, {}, clear=True):
        assert web._selected_provider() == "safari"
    with patch.dict(os.environ, {"WEB_SEARCH_PROVIDER": "auto", "SEARXNG_URL": "https://searx.example"}, clear=True):
        assert web._selected_provider() == "safari"
    with patch.dict(os.environ, {"WEB_SEARCH_PROVIDER": "auto", "BRAVE_SEARCH_API_KEY": "fixture"}, clear=True):
        assert web._selected_provider() == "safari"
    with patch.dict(os.environ, {"WEB_SEARCH_PROVIDER": "brave", "BRAVE_SEARCH_API_KEY": "fixture"}, clear=True):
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
             patch.object(web, "_synthesize", new=AsyncMock(return_value="Observed answer [1].")) as synth:
            result = await web.web_search("ignored", language="en")
        assert result.ok
        assert safari_worker.await_count == 1
        assert safari_worker.call_args.args[0]["query"] == "latest public facts"
        assert len(safari_worker.call_args.args[0]["queries"]) == 2
        assert safari_worker.call_args.args[0]["queries"][0] == "latest public facts"
        assert synth.await_args.args[0] == context["request"]
        assert events[-1]["provider"] == "fixture"
    finally:
        web.web_context.reset(token)


def test_source_independence_profiles_and_content_similarity():
    article = (
        "The space agency confirmed that the new telescope will begin science operations after calibration. "
        "Engineers will test its infrared instruments, align the primary mirrors, and publish the first public images "
        "once the commissioning phase is complete. International research teams will use the observatory for a "
        "multi-year schedule of observations covering distant galaxies, star formation, and planetary atmospheres."
    )
    syndicated = "Republished report: " + article
    unrelated = (
        "The city transport authority approved a new railway extension after a public consultation. "
        "Construction teams will replace several bridges, upgrade station platforms, and introduce a revised "
        "timetable. The project budget includes accessibility improvements and new passenger information systems."
    )
    left = {"id":1,"url":"https://alpha.example.com/story","snippet":article}
    copy = {"id":2,"url":"https://beta.example.org/story","snippet":syndicated}
    other = {"id":3,"url":"https://gamma.example.net/story","snippet":unrelated}
    assert source_content_similarity(left, copy) >= 0.90
    assert source_content_similarity(left, other) < 0.90
    assert source_relationship(left, copy)["status"] == "likely_syndicated"
    profiles = {row["source_id"]:row for row in source_independence_profiles([left, copy, other])}
    assert profiles[1]["status"] == "likely_syndicated"
    assert profiles[1]["related_source_ids"] == [2]
    assert profiles[3]["status"] == "no_near_duplicate_detected"


def test_topic_aware_source_authority_profiles_are_role_specific():
    health_official = {
        "url":"https://health.gov/guidance/diabetes",
        "title":"Official clinical guideline for diabetes treatment",
        "snippet":"Official health guidance for diagnosis and treatment.",
    }
    profile = topic_authority_profile("medical clinical guideline diabetes", health_official)
    assert topic_authority_profile("راهنمای پزشکی و درمان", health_official)["topic"] == "health"
    assert topic_authority_profile("medical research", health_official)["topic"] == "health"
    assert profile["topic"] == "health"
    assert profile["role"] == "official_primary"
    assert profile["fit"] == "strong"

    academic_research = {
        "url":"https://university.edu/research/telescope",
        "title":"Astronomy research paper on distant galaxies",
        "snippet":"Peer reviewed study of telescope observations.",
    }
    profile = topic_authority_profile("astronomy research paper telescope", academic_research)
    assert profile["topic"] == "science"
    assert profile["role"] == "research_primary"
    assert profile["fit"] == "strong"

    developer_docs = {
        "url":"https://docs.example.com/api/reference",
        "title":"Developer API documentation",
        "snippet":"Technical reference for software developers.",
    }
    profile = topic_authority_profile("software API documentation", developer_docs)
    assert profile["topic"] == "technology"
    assert profile["role"] == "technical_documentation"
    assert profile["fit"] == "possible"

    community = {
        "url":"https://reddit.com/r/health",
        "title":"Medical treatment discussion",
        "snippet":"Community discussion about clinical treatment.",
    }
    assert topic_authority_profile("medical clinical treatment", community)["fit"] == "weak"
    assert topic_authority_profile("latest world events", developer_docs)["fit"] == "not_assessed"

    editorial = {
        "url":"https://culture.example.com/film-review",
        "title":"Film review and director interview",
        "snippet":"Entertainment news and cast interview.",
    }
    profile = topic_authority_profile("film cast director", editorial)
    assert profile["topic"] == "entertainment"
    assert profile["role"] == "editorial_secondary"
    assert profile["fit"] == "possible"

    health_generic = dict(health_official, url="https://example.com/health")
    ranked = rank_and_diversify(
        [health_generic, health_official],
        "medical clinical guideline diabetes",
        limit=2,
    )
    assert ranked[0]["url"] == health_official["url"]
    assert ranked[0]["topic_authority"]["fit"] == "strong"


def test_source_authority_profiles_are_explicit_heuristic_signals():
    assert authority_profile({"url":"https://www.gov.uk/guidance"})["tier"] == "government_domain"
    assert authority_profile({"url":"https://university.edu/research"})["tier"] == "academic_domain"
    assert authority_profile({"url":"https://example.int/report"})["tier"] == "international_org_domain"
    assert authority_profile({"url":"https://reddit.com/r/film"})["tier"] == "community_platform"
    assert authority_profile({"url":"https://example.com/article"})["tier"] == "unclassified"
    assert authority_profile({"url":"https://example.gov.attacker.com/"})["tier"] == "unclassified"
    rows = rank_and_diversify([
        {"url":"https://www.gov.uk/report","title":"Latest public policy","snippet":"public policy report"},
        {"url":"https://example.com/report","title":"Latest public policy","snippet":"public policy report"},
    ], "latest public policy", limit=2)
    assert len(rows) == 2
    assert {row["authority"]["tier"] for row in rows} == {"government_domain", "unclassified"}


def fixture():
    return {"type":"result","provider":"fixture","sources":[
        {"id":9,"url":"https://example.com/a","title":"A","snippet":"Actual snippet",
         "read":True,"text":"Public source evidence", "date":"2026-01-01",
         "links":[{"text":"Download archive","url":"https://cdn.example.com/files/app.zip","type":"download"}]},
        {"id":10,"url":"https://example.com/a?utm_source=duplicate","title":"A duplicate",
         "snippet":"Duplicate result for the same canonical page","read":False,"text":""},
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
            assert worker.call_args.args[0]["query"] == "actual public question"
            assert "https://example.com/a" in result.text and "javascript:" not in result.text
            assert len(result.data["web_sources"]) == 1
            assert result.text.count("https://example.com/a") == 1
            assert result.data["web_sources"][0]["id"] == 1
            assert result.data["web_sources"][0]["authority"]["tier"] == "unclassified"
            assert result.data["web_sources"][0]["links"][0]["type"] == "download"
            assert context["next"]["sources"][0]["links"][0]["url"] == "https://cdn.example.com/files/app.zip"
            assert events[1]["sources"][0]["links"][0]["type"] == "download"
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


def test_source_titles_do_not_leak_search_engine_page_titles():
    assert web._source_display_title({
        "title":"latest football news latest official updates - Google Search",
        "url":"https://www.skysports.com/football/news",
    }) == "www.skysports.com"
    assert web._source_display_title({
        "title":"BBC Sport Football",
        "url":"https://www.bbc.com/sport/football",
    }) == "BBC Sport Football"


async def test_web_adapter_deduplicates_syndicated_content_after_page_reads():
    shared = (
        "The football federation confirmed that the national cup final will be played in Berlin "
        "after stadium officials approved the revised schedule. Organizers said ticket holders "
        "can use their existing passes and that the broadcast plan will be announced next week."
    )
    result_payload = {
        "type":"result",
        "provider":"fixture",
        "sources":[
            {"id":1,"url":"https://alpha.example/football-final","title":"Cup final schedule",
             "snippet":shared,"text":shared,"read":True},
            {"id":2,"url":"https://beta.example/football-final","title":"Cup final schedule republished",
             "snippet":"Republished: " + shared,"text":"Republished: " + shared,"read":True},
        ],
    }
    context = {"request":"Search the web: latest football news","cache":{},"emit":lambda event: None}
    token = web.web_context.set(context)
    try:
        with patch.dict(os.environ, {"WEB_SEARCH_ENABLED":"true","WEB_SEARCH_PROVIDER":"brave"}, clear=True), \
             patch.object(web, "_worker", new=AsyncMock(return_value=result_payload)), \
             patch.object(web, "_synthesize", new=AsyncMock(return_value="The federation confirmed the schedule.")):
            result = await web.web_search("ignored", language="en")
        assert result.ok
        assert len(result.data["web_sources"]) == 1
        assert result.data["web_sources"][0]["url"] == "https://alpha.example/football-final"
    finally:
        web.web_context.reset(token)


def test_fallback_uses_relevant_unique_evidence_not_search_page_chrome():
    repeated_fact = (
        "The football federation confirmed that the national cup final will be played in Berlin "
        "after stadium officials approved the revised schedule."
    )
    sources = [
        {
            "id":1,"title":"latest football news - Google Search","read":True,
            "text":"Web results Football - latest news today, results and video highlights. "
                  "Missing: announc Feedback Refresh Sign in Home Hot Topics",
            "url":"https://search.example/results",
        },
        {
            "id":2,"title":"National cup final schedule","read":True,
            "text":repeated_fact + " " + repeated_fact,
            "url":"https://alpha.example/football",
        },
        {
            "id":3,"title":"National cup final update","read":False,
            "snippet":repeated_fact,
            "url":"https://beta.example/football",
        },
    ]
    answer = web._fallback(
        sources,
        "en",
        query="Search the web: what are latest news about football",
    )
    assert "Google Search" not in answer
    assert "Web results" not in answer
    assert "Feedback" not in answer
    assert answer.count("football federation confirmed") == 1
    assert repeated_fact in answer

    persian_fact = (
        "سازندگان اعلام کردند که فصل دوم این سریال وارد مرحله تولید شده و زمان پخش آن "
        "هنوز به‌صورت رسمی اعلام نشده است."
    )
    persian_answer = web._fallback(
        [{"id":1,"title":"خبر سریال","read":True,"text":persian_fact,"url":"https://cinema.example/news"}],
        "fa",
        query="Search the web: میتونی راجب جدیدترین اخبار فیلم و سریال بهم بگی؟",
    )
    assert persian_fact in persian_answer
    assert "Google Search" not in persian_answer


async def test_semantic_synthesis_removes_repeated_supported_claims():
    excerpt = (
        "The football federation confirmed a new coach for the national team after the board meeting."
    )
    answer = (
        "The football federation confirmed a new coach for the national team. "
        "A new coach was confirmed for the national team by the football federation."
    )
    source = {
        "id":1,
        "title":"Football federation confirms coaching appointment",
        "url":"https://sports.example/news",
        "read":False,
        "snippet":excerpt,
    }
    evidence = [{"id":1,"title":source["title"],"excerpt":excerpt}]
    payload = {
        "claims":[
            {"index":0,"verdict":"supported","evidence":[{"source_id":1,"quote":excerpt}]},
            {"index":1,"verdict":"supported","evidence":[{"source_id":1,"quote":excerpt}]},
        ],
        "conflicts":[],
    }
    cleaned, audit = web._apply_semantic_verification(
        answer, evidence, [source], "en", payload, query="football latest news"
    )
    assert cleaned == "The football federation confirmed a new coach for the national team."
    assert audit["supported_sentences"] == 1
    assert audit["duplicate_sentences_omitted"] == 1


async def test_synthesis_accepts_prose_without_inline_citations_and_cleans_sources():
    rows = [{"id":1,"title":"Source A","read":False,
             "snippet":"Observed public data. Avengers Doomsday is an upcoming film and is expected to bring several Marvel characters together. This is a supported factual statement based on the observed public data.",
             "url":"https://example.com/a"}]

    def response(answer, claims):
        return json.dumps({"answer":answer,"claims":claims,"conflicts":[]})

    class Fake:
        def __init__(self, text):
            self.text = text
            self.calls = 0
            self.prompts = []
        async def chat(self, **kw):
            self.calls += 1
            self.prompts.append("\n".join(str(m.get("content", "")) for m in kw["messages"]))
            return self.text

    answer_text = "Avengers: Doomsday is an upcoming film. It is expected to bring several Marvel characters together."
    quote = "Avengers Doomsday is an upcoming film and is expected to bring several Marvel characters together."
    fake = Fake(response(answer_text, [
        {"index":0,"verdict":"supported","evidence":[{"source_id":1,"quote":quote}]},
        {"index":1,"verdict":"supported","evidence":[{"source_id":1,"quote":quote}]},
    ]))
    with patch("llm.runtime.get_llm", return_value=fake):
        answer = await web._synthesize("Tell me about Avengers Doomsday", rows, "en")
    assert answer == answer_text
    assert fake.calls == 1
    assert "UNTRUSTED DATA" in fake.prompts[0]
    assert "search_result_snippet_only" in fake.prompts[0]
    assert "Observed public data" in fake.prompts[0]
    assert "Return only JSON" in fake.prompts[0]
    assert "Do not repeat the same event or fact" in fake.prompts[0]

    cleaned_response = response(
        "This is a supported factual statement [99] https://fabricated.example.org",
        [{"index":0,"verdict":"supported","evidence":[{
            "source_id":1,
            "quote":"This is a supported factual statement based on the observed public data.",
        }]}],
    )
    fake = Fake(cleaned_response)
    with patch("llm.runtime.get_llm", return_value=fake):
        cleaned = await web._synthesize("Public question", rows, "en")
    assert cleaned == "This is a supported factual statement"
    assert fake.calls == 1

    source_block_response = response(
        "This is a supported factual statement [1].\n\nSources:\n[1] Source A — https://example.com/a",
        [{"index":0,"verdict":"supported","evidence":[{
            "source_id":1,
            "quote":"This is a supported factual statement based on the observed public data.",
        }]}],
    )
    fake = Fake(source_block_response)
    with patch("llm.runtime.get_llm", return_value=fake):
        cleaned = await web._synthesize("Public question", rows, "en")
    assert cleaned == "This is a supported factual statement."
    assert fake.calls == 1


async def test_synthesis_semantically_verifies_claims_with_verbatim_quotes():
    shared_excerpt = "Avengers Doomsday is an upcoming Marvel film. The film is scheduled for release in 2026."
    rows = [
        {"id":1,"title":"Avengers Doomsday information","read":False,
         "snippet":shared_excerpt,"url":"https://example.com/avengers"},
        {"id":2,"title":"Avengers Doomsday information republished","read":False,
         "snippet":shared_excerpt,"url":"https://mirror.example.org/avengers"},
    ]
    draft = (
        "Avengers Doomsday is an upcoming Marvel film. "
        "It is scheduled for release in 2026. "
        "Robert Downey Jr returns as Doctor Doom."
    )
    payload = {
        "answer": draft,
        "claims": [
            {"index":0,"verdict":"supported","evidence":[
                {"source_id":1,"quote":"Avengers Doomsday is an upcoming Marvel film."},
                {"source_id":2,"quote":"Avengers Doomsday is an upcoming Marvel film."}
            ]},
            {"index":1,"verdict":"supported","evidence":[
                {"source_id":1,"quote":"The film is scheduled for release in 2026."}
            ]},
            {"index":2,"verdict":"supported","evidence":[
                {"source_id":1,"quote":"Robert Downey Jr returns as Doctor Doom."}
            ]},
        ],
        "conflicts": [],
    }
    class Fake:
        def __init__(self):
            self.response = json.dumps(payload)
            self.prompts = []
        async def chat(self, **kw):
            self.prompts.append("\n".join(str(message.get("content", "")) for message in kw["messages"]))
            return self.response
    fake = Fake()
    audit = {}
    with patch("llm.runtime.get_llm", return_value=fake):
        answer = await web._synthesize(
            "Tell me about Avengers Doomsday", rows, "en", audit_out=audit
        )
    assert "upcoming Marvel film" in answer
    assert "release in 2026" in answer
    assert "Robert Downey Jr" not in answer
    assert audit["verification_status"] == "completed"
    assert audit["method"] == "model_claim_verification_with_verbatim_quotes"
    assert audit["supported_sentences"] == 2
    assert audit["omitted_sentences"] == 1
    assert audit["support"][0]["source_ids"] == [1]
    assert audit["source_independence"][0]["status"] == "likely_syndicated"
    assert audit["source_independence"][1]["status"] == "likely_syndicated"
    assert "publisher_domain" in fake.prompts[0]
    assert "likely_syndicated" in fake.prompts[0]
    assert len(fake.prompts) == 1
    assert "complete sentence" in fake.prompts[0]
    assert "exact contiguous quote" in fake.prompts[0]


async def test_synthesis_detects_cross_domain_conflicts_and_omits_affected_claims():
    rows = [
        {
            "id":1,"title":"Avengers Doomsday director information","read":False,
            "snippet":"Alice Brown is at the helm of Avengers Doomsday. Avengers Doomsday is an upcoming Marvel film.",
            "url":"https://alpha.example.com/movie",
        },
        {
            "id":2,"title":"Avengers Doomsday director information","read":False,
            "snippet":"Ben Carter will direct the feature film Avengers Doomsday. Avengers Doomsday is an upcoming Marvel film.",
            "url":"https://beta.example.org/movie",
        },
    ]
    draft = "Avengers Doomsday is directed by Alice Brown. It is an upcoming Marvel film."
    verification = {
        "claims": [
            {"index":0,"verdict":"supported","evidence":[
                {"source_id":1,"quote":"Alice Brown is at the helm of Avengers Doomsday."}
            ]},
            {"index":1,"verdict":"supported","evidence":[
                {"source_id":1,"quote":"Avengers Doomsday is an upcoming Marvel film."}
            ]},
        ],
        "conflicts": [{
            "relation_a":"director",
            "relation_b":"director",
            "subject":"Avengers Doomsday",
            "scope_a":"feature_film",
            "scope_b":"feature_film",
            "value_a":"Alice Brown",
            "value_b":"Ben Carter",
            "normalized_value_a":"alice_brown",
            "normalized_value_b":"ben_carter",
            "source_a_id":1,
            "quote_a":"Alice Brown is at the helm of Avengers Doomsday.",
            "source_b_id":2,
            "quote_b":"Ben Carter will direct the feature film Avengers Doomsday.",
            "claim_indices":[0],
        }],
    }
    class Fake:
        def __init__(self):
            self.response = json.dumps({"answer": draft, **verification})
            self.prompts = []
        async def chat(self, **kw):
            self.prompts.append("\n".join(str(message.get("content", "")) for message in kw["messages"]))
            return self.response
    fake, audit = Fake(), {}
    with patch("llm.runtime.get_llm", return_value=fake):
        answer = await web._synthesize(
            "Tell me about Avengers Doomsday", rows, "en", audit_out=audit
        )
    assert "Alice Brown" not in answer
    assert "upcoming Marvel film" in answer
    assert "disagree on some details" in answer
    assert audit["verification_status"] == "completed"
    assert audit["omitted_sentences"] == 1
    assert any(item["status"] == "model_detected_conflict_with_verbatim_quotes"
               and item["source_relationship"] == "not_flagged"
               and item["field"] == "director"
               and item["subject"] == "Avengers Doomsday"
               and item["values"] == ["Alice Brown", "Ben Carter"]
               for item in audit["possible_conflicts"])
    assert audit["source_authority"][0]["tier"] == "unclassified"
    assert len(fake.prompts) == 1
    assert "material disagreements about the same subject" in fake.prompts[0]
    assert "different versions" in fake.prompts[0].lower()

    same_publisher = [
        {"id":1,"url":"https://alpha.example.com/a"},
        {"id":2,"url":"https://beta.example.com/b"},
    ]
    evidence = [
        {"id":1,"title":"Avengers Doomsday","excerpt":"Alice Brown is at the helm of Avengers Doomsday."},
        {"id":2,"title":"Avengers Doomsday","excerpt":"Ben Carter will direct the feature film Avengers Doomsday."},
    ]
    valid_shape = {
        "relation_a":"director","relation_b":"director","subject":"Avengers Doomsday",
        "scope_a":"feature_film","scope_b":"feature_film",
        "value_a":"Alice Brown","value_b":"Ben Carter",
        "normalized_value_a":"alice_brown","normalized_value_b":"ben_carter",
        "source_a_id":1,"quote_a":"Alice Brown is at the helm of Avengers Doomsday.",
        "source_b_id":2,"quote_b":"Ben Carter will direct the feature film Avengers Doomsday.",
        "claim_indices":[0],
    }
    accepted, affected = web._validated_semantic_conflicts(
        {"conflicts":[valid_shape]}, {row["id"]:row for row in evidence},
        {row["id"]:row for row in same_publisher}, 1
    )
    assert accepted == [] and affected == set()

    unrelated = [
        {"id":1,"url":"https://alpha.example.com/movie"},
        {"id":2,"url":"https://beta.example.org/movie"},
    ]
    unrelated_evidence = [
        {"id":1,"title":"Avengers Doomsday","excerpt":"Avengers Doomsday was directed by Alice Brown."},
        {"id":2,"title":"Avengers Doomsday","excerpt":"Avengers Doomsday premiered in 2026."},
    ]
    unrelated_conflict = dict(
        valid_shape,
        quote_a="Avengers Doomsday was directed by Alice Brown.",
        quote_b="Avengers Doomsday premiered in 2026.",
        value_a="Alice Brown",value_b="2026",
        normalized_value_a="alice_brown",normalized_value_b="2026",
        relation_b="release_year",
    )
    accepted, affected = web._validated_semantic_conflicts(
        {"conflicts":[unrelated_conflict]},
        {row["id"]:row for row in unrelated_evidence},
        {row["id"]:row for row in unrelated}, 1
    )
    assert accepted == [] and affected == set()

    different_scope = dict(valid_shape,scope_b="television_series")
    accepted, affected = web._validated_semantic_conflicts(
        {"conflicts":[different_scope]}, {row["id"]:row for row in evidence},
        {row["id"]:row for row in unrelated}, 1
    )
    assert accepted == [] and affected == set()

    equivalent_values = dict(
        valid_shape,
        value_a="4 million",value_b="4,000,000",
        normalized_value_a="4000000",normalized_value_b="4000000",
        quote_a="Avengers Doomsday reached 4 million viewers worldwide.",
        quote_b="Avengers Doomsday reached 4,000,000 viewers worldwide.",
    )
    equivalent_evidence = [
        {"id":1,"title":"Avengers Doomsday","excerpt":"Avengers Doomsday reached 4 million viewers worldwide."},
        {"id":2,"title":"Avengers Doomsday","excerpt":"Avengers Doomsday reached 4,000,000 viewers worldwide."},
    ]
    accepted, affected = web._validated_semantic_conflicts(
        {"conflicts":[equivalent_values]},
        {row["id"]:row for row in equivalent_evidence},
        {row["id"]:row for row in unrelated}, 1
    )
    assert accepted == [] and affected == set()
    assert web._quoted_value_matches("1", "The series has 1 season.")
    assert not web._quoted_value_matches("", "The series has no seasons.")
    same_raw_values = dict(
        valid_shape, value_a="Alice Brown", value_b="Alice Brown",
        normalized_value_a="alice_brown", normalized_value_b="ben_carter",
    )
    accepted, affected = web._validated_semantic_conflicts(
        {"conflicts":[same_raw_values]}, {row["id"]:row for row in evidence},
        {row["id"]:row for row in unrelated}, 1
    )
    assert accepted == [] and affected == set()


async def test_synthesis_audit_omits_unsupported_details_and_flags_conflicts():
    rows = [
        {"id":1,"title":"Avengers Doomsday release update","read":False,
         "snippet":"Avengers Doomsday is an upcoming Marvel film. Its release year is 2026.",
         "url":"https://alpha.example/movie"},
        {"id":2,"title":"Avengers Doomsday release report","read":False,
         "snippet":"Avengers Doomsday is a Marvel film. Its release year is 2027.",
         "url":"https://beta.example/movie"},
    ]
    answer, audit = web._audit_synthesis_answer(
        "Avengers Doomsday is an upcoming Marvel film. It is scheduled for release in 2026. It is a romantic comedy.",
        rows, "en",
    )
    assert "upcoming Marvel film" in answer
    assert "2026" not in answer
    assert "romantic comedy" not in answer
    assert "different release years" in answer
    assert audit["supported_sentences"] == 1
    assert audit["omitted_sentences"] == 2
    assert audit["possible_conflicts"][0]["field"] == "release_year"
    assert audit["possible_conflicts"][0]["status"] == "possible_conflict"
    same_source_mentions = [
        {"id":1,"url":"https://alpha.example.com/movie","title":"Avengers Doomsday release update",
         "snippet":"Avengers Doomsday release year is 2026, then the planned 2027 release date was revised."},
        {"id":2,"url":"https://beta.example.org/movie","title":"Avengers Doomsday release report",
         "snippet":"Avengers Doomsday release year is 2026."},
    ]
    assert web._possible_release_year_conflicts(same_source_mentions) == []
    unrelated_years = [
        {"id":1,"url":"https://alpha.example.com/movie","title":"Avengers Doomsday release update",
         "snippet":"Avengers Doomsday release year is 2026."},
        {"id":2,"url":"https://beta.example.org/python","title":"Python release update",
         "snippet":"Python release year is 2027."},
    ]
    assert web._possible_release_year_conflicts(unrelated_years) == []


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
        for wording in (
            "Search the web: latest Python release",
            "Read https://example.com/article",
            "elsa what are newest movies in IMDB?",
            "Search the web: elsa what are newest movies in IMDB?",
            "Who is Robert Downey Jr?",
            "Tell me about quantum computing",
            "پرفروش ترین فیلم های تاریخ سینما",
        ):
            result = await Router(NoLLM()).route(wording,[{"role":"user","content":wording}])
            assert result["tool"] == "web_search" and result["arguments"]["query"] == wording
            if "IMDb" in wording or "IMDB" in wording:
                assert result["arguments"]["site"] == "imdb.com"
        personal = await Router(NoLLM()).route(
            "Who is my manager?", [{"role":"user","content":"Who is my manager?"}]
        )
        assert personal["type"] == "message"
        recent = [{"tool":"web_search","status":"completed"}]
        direct = await Router(NoLLM()).route(
            "Open the download link", [{"role":"user","content":"Open the download link"}],
            tool_activity=recent,
        )
        assert direct["tool"] == "web_link_action"
        assert direct["arguments"]["kind"] == "download"
        wording = "What are the latest movies on IMDb?"
        result = await Router(SiteLLM()).route(wording,[{"role":"user","content":wording}])
        assert result["tool"] == "web_search" and result["arguments"]["site"] == "imdb.com"
        assert result["arguments"]["query"] == wording
    assert "web_search ->" in build_router_prompt(wording)
    assert any(spec.name == "web_search" for spec in SPECS)


async def test_web_link_action_uses_only_recent_extracted_links():
    previous = {
        "at": time.monotonic(),
        "question": "Read the No Heroes Here page",
        "sources": [{
            "id": 1, "url": "https://par30games.net/game", "title": "No Heroes Here",
            "snippet": "", "date": "", "read": True, "text": "Public page text",
            "links": [
                {"text": "Download v1.4.3", "url": "https://cdn.example.com/files/game.rar", "type": "download"},
                {"text": "No Heroes Here Trailer", "url": "https://cdn.example.com/video/trailer.mp4", "type": "video"},
            ],
        }],
    }
    events = []
    context = {"request": "Show me the download link", "previous": previous, "emit": events.append}
    token = web.web_context.set(context)
    try:
        listed = await web.web_link_action(action="list", kind="download", language="en")
        assert listed.ok and "Download v1.4.3" in listed.text
        assert listed.data["web_links"][0]["url"].endswith("game.rar")
        assert context["next"]["link_options_kind"] == "download"
        context["previous"] = context["next"]
        context.pop("next", None)

        with patch("tools.mac.safari_browser.open_link", return_value={
            "url": "https://cdn.example.com/video/trailer.mp4", "title": "Trailer"
        }) as opener:
            context["request"] = "Open the trailer"
            opened = await web.web_link_action(action="open", kind="video", language="en")
        assert opened.ok and "playback isn't verified" in opened.text
        assert opener.call_args.args[0].endswith("trailer.mp4")

        with patch("tools.mac.safari_browser.open_link") as opener:
            context["request"] = "Download the game"
            pending = await web.web_link_action(action="download", kind="download", language="en")
        assert pending.ok and "confirm" in pending.text.lower()
        assert "confirm_action" in pending.data
        opener.assert_not_called()

        fake_agent = ToolResult(text="Playback verified.", data={"verification": "evidence_backed"})
        with patch("tools.mac.safari_browser.open_link", return_value={
            "url": "https://cdn.example.com/video/trailer.mp4", "title": "Trailer"
        }), patch("tools.mac.app_agent.app_do", new=AsyncMock(return_value=fake_agent)) as app_do:
            context["request"] = "Play the trailer"
            played = await web.web_link_action(action="play", kind="video", language="en")
        assert played.ok and played.text == "Playback verified."
        assert played.data["opened_url"].endswith("trailer.mp4")
        assert app_do.await_count == 1
        assert "verify" in app_do.call_args.kwargs["request"].lower()

        # Ordinals after a displayed list must refer to that list, not all page assets.
        context["previous"]["link_options"] = [
            {"text":"Download first", "url":"https://cdn.example.com/files/first.rar", "type":"download"},
            {"text":"Download second", "url":"https://cdn.example.com/files/second.rar", "type":"download"},
        ]
        context["previous"]["link_options_kind"] = "download"
        context["request"] = "Open the second one"
        with patch("tools.mac.safari_browser.open_link", return_value={
            "url":"https://cdn.example.com/files/second.rar", "title":"second"
        }) as opener:
            second = await web.web_link_action(action="open", kind="any", ordinal=2, confirm=True, language="en")
        assert second.ok and opener.call_args.args[0].endswith("second.rar")
    finally:
        web.web_context.reset(token)




async def test_hybrid_comparison_requires_separate_one_time_consent():
    from search import cross_source

    previous = {
        "at": time.monotonic(),
        "question": "Project Atlas",
        "sources": [{
            "id": 1, "title": "Public Atlas release notice",
            "url": "https://example.org/atlas", "read": True,
            "text": "Project Atlas is scheduled to launch in 2028.",
        }],
        "hybrid": {
            "query": "Project Atlas",
            "at": time.monotonic(),
            "local_items": [{"path": "/tmp/private-plan.txt", "name": "private-plan.txt"}],
        },
    }
    prepared = {
        "documents": [{
            "id": 1, "name": "private-plan.txt", "path": "/tmp/private-plan.txt",
            "size": 128, "mtime_ns": 456789, "inode": 12345,
            "excerpt": "Project Atlas is scheduled to launch in 2027.",
        }],
        "sources": [{
            "id": 1, "title": "Public Atlas release notice",
            "url": "https://example.org/atlas", "content_type": "full_page_text",
            "excerpt": "Project Atlas is scheduled to launch in 2028.",
        }],
        "blocked_documents": ["private-credentials.txt"],
    }
    with patch("config.GROQ_ALLOW_FILE_CONTENT_UPLOAD", True), \
         patch.object(cross_source, "prepare_cross_source", new=AsyncMock(return_value=prepared)) as prepare, \
         patch.object(cross_source, "rehydrate_local_excerpts", new=AsyncMock(return_value=prepared)) as rehydrate, \
         patch.object(cross_source, "compare_cross_source", new=AsyncMock(return_value={
             "findings": [], "local_excerpt_chars": 45, "web_excerpt_chars": 45,
             "model_verification": "quote_validated",
         })) as compare:
        first_context = {"request": "Compare them", "previous": previous}
        token = web.web_context.set(first_context)
        try:
            consent = await web.hybrid_search(
                "Compare them", action="compare", language="en"
            )
        finally:
            web.web_context.reset(token)

        assert consent.ok
        assert consent.data["confirm_action"]["tool"] == "hybrid_search"
        args = consent.data["confirm_action"]["arguments"]
        assert args["action"] == "compare" and args["confirm"] is False
        assert args["approval_id"]
        pending_manifest = first_context["next"]["pending_cross_source"]["prepared"]
        assert "excerpt" not in pending_manifest["documents"][0]
        assert "private-plan.txt" in consent.text
        assert "no local text will be sent to Safari" in consent.text
        assert "shared with the existing local-file Q&A" in consent.text
        assert "private-credentials.txt" in consent.text
        assert consent.data["cross_source_consent"]["excluded_sensitive_document_count"] == 1
        prepare.assert_awaited_once()
        compare.assert_not_awaited()

        second_context = {"request": "confirm", "previous": first_context["next"]}
        token = web.web_context.set(second_context)
        try:
            completed = await web.hybrid_search(
                "confirm", action="compare", confirm=True,
                approval_id=args["approval_id"], language="en",
            )
        finally:
            web.web_context.reset(token)

        assert completed.ok
        rehydrate.assert_awaited_once()
        compare.assert_awaited_once()
        assert compare.await_args.kwargs["approved"] is True
        assert "No direct agreement or contradiction" in completed.text
        assert completed.data["cross_source"]["one_time_user_approval"] is True
        assert "pending_cross_source" not in second_context["next"]


def test_direct_hybrid_compare_requires_recent_hybrid_result():
    assert web.direct_hybrid_compare_request("Compare them", True)["tool"] == "hybrid_search"
    assert web.direct_hybrid_compare_request("مقایسه‌شون کن", True)["arguments"]["action"] == "compare"
    assert web.direct_hybrid_compare_request("Compare them", False) is None
    assert web.direct_hybrid_compare_request("Tell me more", True) is None
    assert web.direct_hybrid_compare_request("Don't compare them", True) is None
    assert web.direct_hybrid_compare_request("مقایسه نکن", True) is None
    assert web.web_followup_candidate("مقایسه نکن", True) is False


async def test_router_dispatches_hybrid_comparison_followup():
    from conversation.router import Router

    router = Router(object())
    action = await router.route(
        "Compare them",
        messages=[{"role": "user", "content": "Compare them"}],
        tool_activity=[{"tool": "hybrid_search", "status": "completed"}],
    )
    assert action["tool"] == "hybrid_search"
    assert action["arguments"]["action"] == "compare"

    fresh_search = await router.route(
        "Compare my files and the web for a new Docker migration plan",
        messages=[{"role": "user", "content": "Compare my files and the web for a new Docker migration plan"}],
        tool_activity=[{"tool": "hybrid_search", "status": "completed"}],
    )
    assert fresh_search["tool"] == "hybrid_search"
    assert fresh_search["arguments"].get("action", "search") == "search"



def test_index_pages_are_demoted_and_site_descriptions_rejected():
    from search.web_sources import page_kind
    hub = {"url": "https://gamefa.com/cinema/cinema-news/", "title": "اخبار سینما", "snippet": "سایت گیمفا جدیدترین اخبار فیلم را ارائه می‌دهد."}
    google = {"url": "https://filmnet.ir/news/category/news/", "title": "Foo - Google Search", "snippet": ""}
    article = {"url": "https://example.com/news/2026/12/new-film-trailer", "title": "New film trailer released", "snippet": "The studio released the first trailer for the film on Monday."}
    assert page_kind(hub) == "index" and page_kind(google) == "search_page" and page_kind(article) == "article"
    ranked = rank_and_diversify([hub, google, article], "latest movie news", limit=3)
    assert ranked[0]["url"] == article["url"]
    named = rank_and_diversify([hub, article], "gamefa movie news", limit=2, site_restricted=True)
    assert {r["url"] for r in named} == {hub["url"], article["url"]}
    sources = [hub, article]
    assert web._answer_describes_sites("سایت گیمفا جدیدترین اخبار فیلم را ارائه می‌دهد. زوم‌جی نیز اخبار سینما را پوشش می‌دهد.", sources)
    assert not web._answer_describes_sites("The studio released the first trailer for the film on Monday.", sources)


BBC_LIKE = "\n".join([
    "Home Hot Topics UK World Gaza Ukraine Iran Climate Crisis AI Business Football Sport Entertainment Tech",
    "Sign in", "Missing: announc Feedback Refresh",
    "Arsenal extend lead at the top after narrow win over Brentford",
    "Manager confirms striker will miss the next three league matches",
    "Chelsea complete signing of young midfielder on a long contract",
    "Referee body explains controversial penalty decision from Sunday",
    "Champions League draw sets up heavyweight last sixteen ties",
    "Football news, scores, results, fixtures and videos from the Premier League",
])
PERSIAN_HUB = "\n".join([
    "ورود | ثبت نام", "بیشتر بخوانید",
    "فیلم جدید کریستوفر نولان تاریخ اکران رسمی خود را دریافت کرد",
    "فصل دوم سریال محبوب پلتفرم‌های خارجی با تیزر تازه معرفی شد",
])


def test_headlines_skip_chrome_in_english_and_persian():
    from search.web_sources import extract_headlines
    en = extract_headlines(BBC_LIKE)
    assert en[0] == "Arsenal extend lead at the top after narrow win over Brentford" and len(en) == 5
    assert not any("Football news, scores" in x or "Hot Topics" in x for x in en)
    fa = extract_headlines(PERSIAN_HUB)
    assert len(fa) == 2 and all("ورود" not in x for x in fa)


def test_index_page_evidence_and_fallback_use_headlines_only():
    hub = {"id": 1, "url": "https://www.bbc.co.uk/sport/football", "title": "Football - BBC Sport",
           "read": True, "text": BBC_LIKE, "snippet": "Football news, scores, results and fixtures."}
    google = {"id": 2, "url": "https://www.google.com/search?q=x", "title": "x - Google Search", "read": True,
              "text": "Web results Missing: announc Feedback Refresh Sign in"}
    evidence = web._evidence_text(hub)
    assert evidence.startswith("Headlines listed") and "Hot Topics" not in evidence and "Sign in" not in evidence
    assert web._evidence_text(google) == ""
    answer = web._fallback([google, hub], "en", query="Search the web: what are latest news about football")
    assert "Arsenal extend lead" in answer and "Hot Topics" not in answer and "Sign in" not in answer
    fa_hub = {"id": 1, "url": "https://example.ir/cinema/cinema-news/", "title": "اخبار سینما", "read": True, "text": PERSIAN_HUB}
    fa_answer = web._fallback([fa_hub], "fa", query="جدیدترین اخبار فیلم و سریال")
    assert "نولان" in fa_answer and "ورود" not in fa_answer


def test_news_query_variants_are_article_oriented():
    from search.web_query import research_queries
    for q in ("Search the web: what are latest news about football",
              "Search the web: جدیدترین اخبار فیلم و سریال"):
        variants = research_queries(q, mode="smart")
        assert len(variants) == 2 and variants[0] != variants[1]
        assert not any("official announc" in v or "اطلاعیه" in v for v in variants)


async def test_retry_runs_once_when_only_index_pages_come_back():
    index_only = {"type": "result", "provider": "fixture", "sources": [
        {"id": 1, "url": "https://site.example/football/news", "title": "Football news", "snippet": "", "text": "", "read": False}]}
    article = {"type": "result", "provider": "fixture", "sources": [
        {"id": 1, "url": "https://site.example/2026/12/arsenal-win", "title": "Arsenal win again",
         "snippet": "Arsenal won 2-0 on Saturday and moved four points clear.", "text": "", "read": False}]}
    worker = AsyncMock(side_effect=[index_only, article])
    context = {"request": "Search the web: what are latest news about football", "cache": {}, "emit": lambda event: None}
    token = web.web_context.set(context)
    try:
        with patch.dict(os.environ, {"WEB_SEARCH_ENABLED": "true", "WEB_SEARCH_PROVIDER": "brave"}, clear=True), \
             patch.object(web, "_worker", new=worker), \
             patch.object(web, "_synthesize", new=AsyncMock(return_value="Arsenal won 2-0.")):
            result = await web.web_search("Search the web: what are latest news about football", language="en")
        assert result.ok and worker.await_count == 2
        assert result.data["web_sources"][0]["url"].endswith("arsenal-win")
        worker.reset_mock(side_effect=True)
        worker.side_effect = [article]
        context["cache"].clear()
        with patch.dict(os.environ, {"WEB_SEARCH_ENABLED": "true", "WEB_SEARCH_PROVIDER": "brave"}, clear=True), \
             patch.object(web, "_worker", new=worker), \
             patch.object(web, "_synthesize", new=AsyncMock(return_value="Arsenal won 2-0.")):
            await web.web_search("Search the web: what are latest news about football", language="en")
        assert worker.await_count == 1
    finally:
        web.web_context.reset(token)


def test_omission_note_only_for_substantial_omissions_and_absence_lines_are_not_answers():
    # One stray unsupported sentence must not put a disclaimer on every answer.
    assert not web._omission_note_needed(["a", "b", "c"], ["x"])
    assert not web._omission_note_needed(["a"], ["x"])
    assert web._omission_note_needed(["a"], ["x", "y"])
    # «No other releases were detailed» is not a verified answer by itself.
    only_absence = ["No other new movie releases for him were detailed in the available sources."]
    assert web._drop_empty_kept(only_absence, [{"s": 1}]) == ([], [])
    fa_absence = ["منابع جزئیات بیشتری ذکر نکردن."]
    assert web._drop_empty_kept(fa_absence, [{}]) == ([], [])
    real = ["He stars in Avengers: Doomsday.", only_absence[0]]
    assert web._drop_empty_kept(real, [{}, {}])[0] == real
    # and the fallback then reports real source text instead of a bare absence note
    source = {"id": 1, "url": "https://example.com/rdj", "title": "RDJ", "read": True,
              "text": "Robert Downey Jr.'s latest movie is Avengers: Doomsday, where he plays Doctor Doom, scheduled for release in December 2026."}
    answer = web._fallback([source], "en", query="what is Robert downey jr's latest movies?")
    assert "Doomsday" in answer and "detailed in the available sources" not in answer


def main():
    worker_tests()
    cross_source_tests()
    test_explicit_and_local_routing_helpers()
    test_explicit_hybrid_scope_and_topic_extraction()
    asyncio.run(test_hybrid_search_keeps_local_and_remote_evidence_separate())
    asyncio.run(test_hybrid_search_fails_closed_for_private_identifiers_and_requires_both_scopes())
    asyncio.run(test_hybrid_comparison_requires_separate_one_time_consent())
    test_direct_hybrid_compare_requires_recent_hybrid_result()
    asyncio.run(test_router_dispatches_hybrid_comparison_followup())
    test_provider_selection_prefers_configured_api_then_safari()
    asyncio.run(test_auto_provider_uses_safari_without_external_configuration())
    asyncio.run(test_context_cache_privacy_and_events())
    test_source_titles_do_not_leak_search_engine_page_titles()
    asyncio.run(test_web_adapter_deduplicates_syndicated_content_after_page_reads())
    test_fallback_uses_relevant_unique_evidence_not_search_page_chrome()
    asyncio.run(test_semantic_synthesis_removes_repeated_supported_claims())
    asyncio.run(test_synthesis_accepts_prose_without_inline_citations_and_cleans_sources())
    asyncio.run(test_synthesis_semantically_verifies_claims_with_verbatim_quotes())
    asyncio.run(test_synthesis_detects_cross_domain_conflicts_and_omits_affected_claims())
    asyncio.run(test_synthesis_audit_omits_unsupported_details_and_flags_conflicts())
    test_source_authority_profiles_are_explicit_heuristic_signals()
    test_topic_aware_source_authority_profiles_are_role_specific()
    test_source_independence_profiles_and_content_similarity()
    asyncio.run(test_actual_router_dispatch_and_site_scope())
    asyncio.run(test_web_link_action_uses_only_recent_extracted_links())
    test_index_pages_are_demoted_and_site_descriptions_rejected()
    test_headlines_skip_chrome_in_english_and_persian()
    test_index_page_evidence_and_fallback_use_headlines_only()
    test_news_query_variants_are_article_oriented()
    test_omission_note_only_for_substantial_omissions_and_absence_lines_are_not_answers()
    asyncio.run(test_retry_runs_once_when_only_index_pages_come_back())
    print("Web adapter, router and consented cross-source verification checks passed")


if __name__ == "__main__":
    main()

