"""Offline contracts for the standalone worker. No internet or credentials."""
from __future__ import annotations

import io
import json
import os
import socket
from contextlib import redirect_stdout
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from . import security, providers, service
from .security import WebError


def rejects(fn, code=None):
    try:
        fn()
    except WebError as error:
        assert code is None or str(error) == code, error
    else:
        raise AssertionError("Expected a web security/validation rejection")


def test_public_urls_and_query_privacy():
    assert security.public_url("https://example.com/news#section") == "https://example.com/news"
    assert security.public_url("https://example.com/") == "https://example.com/"
    for value in ("file:///etc/passwd", "http://localhost", "http://127.0.0.1",
                  "http://169.254.169.254/latest/meta-data", "http://[::1]",
                  "https://user:password@example.com/", "http://10.2.3.4",
                  "https://example.com:8443/", "https://example.com/?access_token=test",
                  "https://example.local/", "https://example.com\\@localhost"):
        rejects(lambda: security.public_url(value))
    for query in ("find /Users/demo/Documents/secret.txt online", "api_key=abc",
                  "password: abc", "search for name@example.com", "find ~/private.txt"):
        rejects(lambda: security.safe_query(query), "private_query")
    assert security.safe_query("  current   Python release  ") == "current Python release"


def test_dns_rejects_all_private_and_mixed_answers():
    def row(ip, family=socket.AF_INET):
        return (family, socket.SOCK_STREAM, 6, "", (ip, 443))
    with patch.object(socket, "getaddrinfo", return_value=[row("93.184.216.34")]):
        assert security.resolve_public("example.com", 443) == "93.184.216.34"
    for addresses in ([row("127.0.0.1")], [row("93.184.216.34"), row("192.168.1.2")],
                      [row("::ffff:127.0.0.1", socket.AF_INET6)],
                      [row("64:ff9b::7f00:1", socket.AF_INET6)]):
        with patch.object(socket, "getaddrinfo", return_value=addresses):
            rejects(lambda: security.resolve_public("evil.example.com", 443), "blocked_network")


def test_provider_filters_site_deduplicates_and_keeps_real_source_urls():
    seen = []
    def transport(url, **kw):
        seen.append((url, kw))
        return url, json.dumps({"web":{"results":[
            {"url":"https://example.com/a","title":"A","description":"source A"},
            {"url":"https://example.com/a#other","title":"Duplicate"},
            {"url":"https://blog.example.com/b","title":"B","description":"source B"},
            {"url":"https://example.com.evil.org/a","title":"Wrong site"},
            {"url":"http://127.0.0.1","title":"Private network"},
        ]}}), "application/json"
    with patch.dict(os.environ, {"WEB_SEARCH_PROVIDER":"brave","BRAVE_SEARCH_API_KEY":"fixture-key"}, clear=True):
        rows, provider = providers.search("latest films", site="example.com", transport=transport)
    assert provider == "brave" and len(rows) == 2, rows
    assert [r["url"] for r in rows] == ["https://example.com/a","https://blog.example.com/b"]
    assert parse_qs(urlsplit(seen[0][0]).query)["q"] == ["latest films site:example.com"]
    assert seen[0][1]["headers"]["X-Subscription-Token"] == "fixture-key"
    assert seen[0][1]["redirects"] == 0


def test_searxng_adapter_and_unconfigured_provider():
    def transport(url, **kw):
        assert url.startswith("https://search.example.com/search?")
        assert parse_qs(urlsplit(url).query)["format"] == ["json"]
        assert kw["redirects"] == 0
        return url, '{"results":[{"url":"https://example.com/a","title":"A","content":"Observed"}]}', "application/json"
    with patch.dict(os.environ, {"WEB_SEARCH_PROVIDER":"searxng","SEARXNG_URL":"https://search.example.com"}, clear=True):
        rows, provider = providers.search("query", transport=transport)
        assert provider == "searxng" and rows[0]["snippet"] == "Observed"
    with patch.dict(os.environ, {}, clear=True):
        rejects(lambda: providers.search("query", transport=transport), "provider_not_configured")


def test_page_extraction_and_read_failure():
    body = "<html><title>Example</title><script>SECRET_SCRIPT</script><nav>MENU</nav><article><h1>Title</h1><p>" + ("Real public page evidence " * 20) + "</p></article></html>"
    title, text = service.extract(body, "text/html")
    assert title == "Example" and "Real public page evidence" in text
    assert "SECRET_SCRIPT" not in text and "MENU" not in text
    row = {"url":"https://example.com/a","title":"A","snippet":"Observed snippet"}
    result = service.read_page(row, transport=lambda url, **kw: (url, body, "text/html"))
    assert result["read"] and result["title"] == "Example"
    result = service.read_page(row, transport=lambda url, **kw: ("https://other.example.org", body, "text/html"), site="example.com")
    assert not result["read"] and result["snippet"] == "Observed snippet"
    def fail(url, **kw):
        raise WebError("http_403")
    assert not service.read_page(row, transport=fail)["read"]


def test_retrieval_modes_direct_and_progress():
    called = []
    events = []
    def search(query, site, count):
        called.append(("search", query, site, count))
        return [{"url":f"https://example.com/{i}","title":str(i),"snippet":"Observed","date":"","provider":"fixture"} for i in range(count)], "fixture"
    def reader(row, *, site):
        called.append(("read", row["url"]))
        return {**row, "read":True, "text":"Verified source text"}
    result = service.collect("Search the web: latest films", site="example.com", mode="smart", search_fn=search, reader=reader, progress=lambda **kw: events.append(kw))
    assert called[0] == ("search", "latest films", "example.com", 5)
    assert len(result["sources"]) == 5 and sum(r["read"] for r in result["sources"]) == 3
    assert [e["stage"] for e in events] == ["searching","reading"]
    assert [r["id"] for r in result["sources"]] == list(range(1,6))
    called.clear()
    result = service.collect("latest", mode="quick", search_fn=search, reader=reader)
    assert len(result["sources"]) == 4 and len(called) == 1
    called.clear()
    result = service.collect("read this page", url="https://example.com/a", search_fn=search, reader=reader)
    assert result["provider"] == "direct" and called == [("read","https://example.com/a")]
    rejects(lambda: service.collect("test", mode="unbounded"), "invalid_mode")


def test_multi_query_collect_deduplicates_and_selects_relevant_diverse_sources():
    calls = []
    read = []

    def search(query, site, count):
        calls.append(query)
        if query == "main research query":
            return [
                {"url":"https://alpha.example/a?utm_source=one","title":"Main research query Alpha","snippet":"Main research query facts","date":"","provider":"fixture"},
                {"url":"https://beta.example/b","title":"Main research query Beta","snippet":"Main research query facts","date":"","provider":"fixture"},
            ], "fixture"
        return [
            {"url":"https://www.alpha.example/a#copy","title":"Duplicate Alpha","snippet":"Duplicate","date":"","provider":"fixture"},
            {"url":"https://gamma.example/c","title":"Main research query Gamma","snippet":"Main research query facts","date":"","provider":"fixture"},
            {"url":"https://beta.example/d","title":"Main research query Beta follow-up","snippet":"Main research query facts","date":"","provider":"fixture"},
        ], "fixture"

    def reader(row, *, site):
        read.append(row["url"])
        return {**row, "read":True, "text":("Verified " + row["title"] + " ") * 20}

    result = service.collect(
        "main research query",
        queries=["main research query", "independent research query"],
        mode="smart",
        search_fn=search,
        reader=reader,
    )
    assert calls == ["main research query", "independent research query"]
    assert len(result["sources"]) == 4
    hosts = [urlsplit(row["url"]).hostname.replace("www.", "") for row in result["sources"]]
    assert len(set(hosts)) == 3, hosts
    assert len(read) == 3
    assert all(row["read"] for row in result["sources"][:3])
    assert all("_research_rank" not in row for row in result["sources"])


def test_multi_query_ranks_against_the_primary_topic_not_the_last_variant():
    primary = "football latest news today"
    secondary = "official transfer market announcements"
    def search(query, site, count):
        if query == primary:
            return [{
                "url":"https://sports.example/football",
                "title":"Football latest news",
                "snippet":"Football league officials confirmed a new match schedule and team update.",
                "date":"",
                "provider":"fixture",
            }], "fixture"
        return [{
            "url":"https://policy.example/updates",
            "title":"Official transfer market announcements",
            "snippet":"Official transfer market announcements and administrative updates.",
            "date":"",
            "provider":"fixture",
        }], "fixture"

    result = service.collect(
        primary,
        queries=[primary, secondary],
        mode="quick",
        search_fn=search,
    )
    assert result["sources"][0]["url"] == "https://sports.example/football"


def test_syndicated_near_duplicates_are_not_readded_to_fill_the_source_limit():
    syndicated = (
        "The football federation announced that the national cup final will move to Berlin after "
        "stadium officials completed a safety review. The revised schedule gives both clubs an "
        "additional recovery day, and the federation said ticket holders can use their existing "
        "passes. Organizers will publish travel information before the match and confirm the "
        "broadcast arrangements through the official competition channels."
    )
    independent = (
        "A separate football finance report examines club wage budgets, academy spending and "
        "the effect of European qualification on next season's accounts. The report uses audited "
        "annual statements and does not discuss the national cup final schedule."
    )
    rows = [
        {"url":"https://alpha.example/final","title":"Cup final schedule",
         "snippet":syndicated,"date":"","provider":"fixture"},
        {"url":"https://alpha.example/final-copy","title":"Cup final schedule duplicate",
         "snippet":"Copied page: " + syndicated,"date":"","provider":"fixture"},
        {"url":"https://beta.example/final","title":"Cup final schedule republished",
         "snippet":"Republished: " + syndicated,"date":"","provider":"fixture"},
        {"url":"https://gamma.example/finance","title":"Football finance report",
         "snippet":independent,"date":"","provider":"fixture"},
    ]
    result = service.collect(
        "football national cup final",
        mode="quick",
        search_fn=lambda query, site, count: (rows, "fixture"),
    )
    urls = {row["url"] for row in result["sources"]}
    assert any(url.startswith("https://alpha.example/") for url in urls)
    assert sum(url.startswith("https://alpha.example/") for url in urls) == 1
    assert "https://gamma.example/finance" in urls
    assert "https://beta.example/final" not in urls


def test_multi_query_prefers_non_syndicated_content_when_alternatives_exist():
    syndicated_text = (
        "The space telescope launch has entered its final commissioning stage. Engineers are aligning the mirrors, "
        "testing infrared instruments, and checking communications before science operations begin. The mission team "
        "will publish the first public images after calibration and expects researchers around the world to use the "
        "observatory for a multi-year study of distant galaxies and planetary atmospheres."
    )
    independent_texts = [
        "The space telescope launch schedule was confirmed by the mission office. A separate engineering review "
        "covers ground-station readiness, staffing, and the public science-data release process.",
        "The space telescope launch will be followed by a public education programme. Museums and universities are "
        "preparing exhibits about infrared astronomy, orbital operations, and the observatory's first discoveries.",
        "The space telescope launch is the subject of a new instrument paper. Researchers describe detector cooling, "
        "spectral calibration, and a separate survey of nearby star-forming regions.",
    ]
    rows = [
        {"url":"https://alpha.example/a","title":"Space telescope launch report Alpha",
         "snippet":syndicated_text,"date":"","provider":"fixture"},
        {"url":"https://beta.example/b","title":"Space telescope launch report Beta",
         "snippet":"Republished: " + syndicated_text,"date":"","provider":"fixture"},
        {"url":"https://gamma.example/c","title":"Space telescope launch report Gamma",
         "snippet":independent_texts[0],"date":"","provider":"fixture"},
        {"url":"https://delta.example/d","title":"Space telescope launch report Delta",
         "snippet":independent_texts[1],"date":"","provider":"fixture"},
        {"url":"https://epsilon.example/e","title":"Space telescope launch report Epsilon",
         "snippet":independent_texts[2],"date":"","provider":"fixture"},
    ]

    result = service.collect(
        "space telescope launch",
        mode="quick",
        search_fn=lambda query, site, count: (rows, "fixture"),
    )
    urls = {row["url"] for row in result["sources"]}
    assert len(result["sources"]) == 4
    assert not ({"https://alpha.example/a", "https://beta.example/b"} <= urls)
    assert {
        "https://gamma.example/c",
        "https://delta.example/d",
        "https://epsilon.example/e",
    } <= urls


def test_redirect_policy_and_body_limit():
    class Response:
        def __init__(self, status, headers, body=b""):
            self.status, self.headers, self.body = status, headers, body
        def getheader(self, key, default=None):
            return self.headers.get(key, default)
        def read(self, size):
            return self.body[:size]
    class Connection:
        responses = []
        calls = []
        def __init__(self, host, port, address, timeout):
            self.calls.append((host, address))
        def request(self, *args, **kw):
            pass
        def getresponse(self):
            return self.responses.pop(0)
        def close(self):
            pass
    with patch.object(security, "PinnedHTTPS", Connection), patch.object(security, "resolve_public", return_value="93.184.216.34"):
        Connection.responses = [Response(302, {"Location":"https://127.0.0.1/private"})]
        rejects(lambda: security.get("https://example.com/a"), "blocked_url")
        Connection.responses = [Response(302, {"Location":"https://other.example.org/a"})]
        rejects(lambda: security.get("https://example.com/a", allowed_site="example.com"), "site_redirect")
        Connection.responses = [Response(302, {"Location":"https://other.example.org/a"})]
        rejects(lambda: security.get("https://example.com/a", headers={"X-Subscription-Token":"fixture"}), "redirect_refused")
        Connection.responses = [Response(200, {"Content-Type":"text/html","Content-Length":str(security.MAX_BYTES+1)})]
        rejects(lambda: security.get("https://example.com/a"), "response_too_large")
        Connection.responses = [Response(200, {"Content-Type":"text/html"}, b"public content")]
        assert security.get("https://example.com/a")[1] == "public content"
        assert all(address == "93.184.216.34" for _, address in Connection.calls)


def test_worker_protocol_never_reveals_exception_details():
    from . import __main__ as worker
    out = io.StringIO()
    with patch("sys.stdin", io.StringIO('{"query":"public","mode":"quick"}\n')), patch.object(worker, "collect", side_effect=RuntimeError("secret details")), redirect_stdout(out):
        worker.main()
    assert json.loads(out.getvalue()) == {"type":"error","code":"network_or_provider_error"}
    out = io.StringIO()
    with patch("sys.stdin", io.StringIO('{"query":"public","unexpected":true}\n')), redirect_stdout(out):
        worker.main()
    assert json.loads(out.getvalue()) == {"type":"error","code":"invalid_request"}


def main():
    tests = [fn for name, fn in globals().copy().items() if name.startswith("test_") and callable(fn)]
    for fn in tests:
        fn()
        print("ok", fn.__name__)
    print(f"Web worker offline checks passed ({len(tests)}/{len(tests)})")


if __name__ == "__main__":
    main()
