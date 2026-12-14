"""Offline contracts for the Safari-first browser retrieval adapter."""
from __future__ import annotations

import json
import socket
import subprocess
import threading
from urllib.parse import urlsplit
from unittest.mock import patch

from tools.mac import safari_browser as safari


class FakeRunner:
    def __init__(self, outputs=(), *, running=True):
        self.outputs = list(outputs)
        self.running = running
        self.scripts = []
        self.shell_calls = []

    def shell(self, args, timeout=10, stdin=None):
        self.shell_calls.append((args, timeout))
        if not self.running:
            raise subprocess.CalledProcessError(1, args)
        return "12345\n"

    def osascript(self, script, timeout=25):
        self.scripts.append((script, timeout))
        if not self.outputs:
            raise AssertionError("Unexpected AppleScript call")
        return self.outputs.pop(0)


def dns_public(*args, **kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


def search_response():
    source = """
    <html><body>
      <a href="https://example.com/a">Example A</a>
      <a href="https://example.org/b">Example B</a>
      <a href="https://www.google.com/search?q=another">Next</a>
      <a href="https://support.google.com/websearch/answer/181196">Google Search Help</a>
      <a href="https://accounts.google.com/SignOutOptions?continue=https%3A%2F%2Fwww.google.com%2F">Google account sign out</a>
      <a href="http://127.0.0.1/admin">Private admin</a>
    </body></html>
    """
    return json.dumps({
        "url": "https://www.google.com/search?q=latest",
        "title": "Google Search",
        "text": "Example A\nA current description for source A; public information\nExample B\nA description for source B; public information",
        "source": source,
        "dom": "",
        "session": {
            "window_id": 10, "original_tab_index": 1, "work_tab_index": 2,
            "original_url": "https://example.net/home",
            "expected_url": "https://www.google.com/search?q=latest",
        },
    })


def page_response(url, final_url, title, text, source=""):
    return json.dumps({
        "requested_url": url, "url": final_url,
        "title": title, "text": text, "source": source,
        "session": {
            "window_id": 10, "original_tab_index": 1, "work_tab_index": 2,
            "original_url": "https://example.net/home", "expected_url": final_url,
        },
    })


def test_search_parser_filters_engine_and_private_urls():
    with patch.object(socket, "getaddrinfo", side_effect=dns_public):
        rows = safari._search_links(json.loads(search_response()), "", 5)
    assert [row["url"] for row in rows] == ["https://example.com/a", "https://example.org/b"]
    assert rows[0]["snippet"].startswith("A current description")
    assert all(row["provider"] == "safari" for row in rows)


def test_search_parser_deduplicates_tracking_variants_and_skips_google_translate():
    data = {
        "url": "https://www.google.com/search?q=example",
        "title": "Google Search",
        "text": "",
        "dom": json.dumps({"links": [
            {"href": "https://example.com/story?utm_source=google", "text": "Example story", "snippet": "First copy"},
            {"href": "https://www.example.com/story/", "text": "Example story", "snippet": "Duplicate copy"},
            {"href": "https://example-com.translate.goog/story?_x_tr_sl=en&_x_tr_tl=fa", "text": "Example story", "snippet": "Translated mirror"},
            {"href": "https://example.com/another", "text": "Another story", "snippet": "Different page"},
        ]}),
    }
    with patch.object(socket, "getaddrinfo", side_effect=dns_public):
        rows = safari._search_links(data, "", 8)
    assert len(rows) == 2
    assert rows[0]["url"].startswith("https://example.com/story")
    assert rows[1]["url"] == "https://example.com/another"


def test_google_translate_redirect_is_unwrapped():
    value = "https://translate.google.com/translate?u=https%3A%2F%2Fexample.com%2Fstory&sl=en&tl=fa"
    assert safari._unwrap_search_redirect(value) == "https://example.com/story"


def test_navigation_search_query_is_normalized_without_a_site_whitelist():
    query, site = safari._normalise_search_query("go to Par30Game and search what are newest games")
    assert query == "what are newest games on Par30Game"
    assert site == ""
    query, site = safari._normalise_search_query("visit par30games.net and search latest PC games")
    assert query == "latest PC games on par30games.net"
    assert site == "par30games.net"


def test_safari_query_normalization_is_not_hardcoded_to_imdb():
    query, site = safari._normalise_search_query(
        "Avengers Doomsday overview background facts", "imdb.com"
    )
    assert site == "imdb.com"
    assert query == "Avengers Doomsday overview background facts"


def test_stale_search_engine_titles_are_not_article_evidence():
    assert safari._is_search_engine_title("latest football news - Google Search")
    assert safari._is_search_engine_title("Latest film updates | Bing Search")
    assert not safari._is_search_engine_title("Football latest news - Sky Sports")
    assert not safari._is_search_engine_title("Google Pixel news and reviews")


def test_collect_rejects_stale_google_title_and_uses_the_result_title():
    article_text = (
        "The football federation confirmed that the national cup final will be played in Berlin "
        "after stadium officials approved the revised schedule. Organizers said the match-day "
        "transport plan will be published before tickets go on general sale."
    )
    runner = FakeRunner([
        search_response(),
        page_response(
            "https://example.com/a",
            "https://example.com/a",
            "latest football news - Google Search",
            article_text,
        ),
        page_response(
            "https://example.org/b",
            "https://example.org/b",
            "Example B article",
            article_text,
        ),
        "{}",
    ])
    with patch.object(socket, "getaddrinfo", side_effect=dns_public):
        result = safari.collect("latest football news", mode="smart", runner=runner)
    first, second = result["sources"]
    assert first["title"] == "Example A"
    assert first["read"] is False
    assert first["text"] == ""
    assert second["title"] == "Example B article"
    assert second["read"] is True


def test_search_provider_owned_service_hosts_are_filtered():
    assert safari._is_search_engine_owned_host("support.google.com", "www.google.com")
    assert safari._is_search_engine_owned_host("accounts.google.com", "www.google.com")
    assert safari._is_search_engine_owned_host("www.google.com", "www.google.com")
    # Keep unrelated content properties discoverable rather than blocking
    # every subdomain belonging to the search provider.
    assert not safari._is_search_engine_owned_host("docs.google.com", "www.google.com")
    assert safari._sensitive_url("https://accounts.google.com/SignOutOptions")
    assert safari._sensitive_url("https://example.com/oauth/authorize")


def test_site_scope_and_redirect_unwrap():
    data = {
        "url": "https://www.google.com/search?q=example",
        "title": "Search",
        "text": "",
        "source": '<a href="https://www.google.com/url?q=https%3A%2F%2Fexample.com%2Fstory">Example story</a>'
                  '<a href="https://example.org/outside">Outside story</a>',
        "dom": "",
    }
    with patch.object(socket, "getaddrinfo", side_effect=dns_public):
        rows = safari._search_links(data, "example.com", 5)
    assert len(rows) == 1
    assert rows[0]["url"] == "https://example.com/story"


def test_main_content_extractor_prefers_article_and_removes_page_chrome():
    html = """
    <html><body>
      <header class="site-header"><nav>Global navigation Home News Account</nav></header>
      <main>
        <div class="breadcrumbs">Home / Technology / Python</div>
        <article>
          <header><h1>Python 3.15.3 is now available</h1><p>Published by the Python team.</p></header>
          <div itemprop="articleBody">
            <p>Python 3.15.3 is the latest maintenance release in the Python 3.15 series.</p>
            <p>The release includes important fixes and improvements for developers.</p>
            <h2>Download and installation</h2>
            <p>Installers and source archives are available from the official downloads page.</p>
          </div>
          <aside class="related">Related story: unrelated content</aside>
          <div class="cookie-consent">Accept all cookies</div>
        </article>
      </main>
      <footer>Privacy Terms Contact site footer</footer>
      <script>var privateLookingNoise = "not page text";</script>
    </body></html>
    """
    text, method = safari._extract_main_content_from_html(html)
    assert method == "html-structured"
    assert "Python 3.15.3 is now available" in text
    assert "Published by the Python team" in text
    assert "latest maintenance release" in text
    assert "Global navigation" not in text
    assert "Related story" not in text
    assert "Accept all cookies" not in text
    assert "site footer" not in text
    assert "privateLookingNoise" not in text


def test_main_content_extractor_removes_generic_navigation_link_lists_and_promotions():
    html = """
    <html><body><main>
      <div id="mainnav">
        <a href="#content">Skip to content</a><a href="/about">Python</a>
        <a href="/psf">PSF</a><a href="/docs">Docs</a><a href="/pypi">PyPI</a>
        <a href="/jobs">Jobs</a><a href="/community">Community</a>
      </div>
      <div class="link-strip">
        <a href="/one">A long navigation destination one</a>
        <a href="/two">A long navigation destination two</a>
        <a href="/three">A long navigation destination three</a>
        <a href="/four">A long navigation destination four</a>
      </div>
      <section class="download-content">
        <h1>Download the latest version of Python</h1>
        <p>Download Python 3.15.3 for your operating system from the official release page.</p>
        <p>Looking for Python with a different operating system? Choose the appropriate installer.</p>
        <p>Active Python releases include maintenance updates and security fixes.</p>
      </section>
      <div class="donate-banner">
        <p>Support Python for everyone by grabbing a discount on a developer tool.</p>
        <a href="/sponsor">Get the promotion</a>
      </div>
    </main></body></html>
    """
    text, method = safari._extract_main_content_from_html(html)
    assert method == "html-structured"
    assert "Download the latest version of Python" in text
    assert "Download Python 3.15.3" in text
    assert "Active Python releases" in text
    assert "Skip to content" not in text
    assert "PSF" not in text
    assert "navigation destination" not in text
    assert "developer tool" not in text
    assert "Get the promotion" not in text


def test_python_download_page_filters_nested_site_header_and_sponsor_promo():
    html = """
    <html><body><main>
      <header class="site-header">
        <a class="skip-link" href="#content">Skip to content</a>
        <div class="menu-links">
          <a href="/about">Python</a><a href="/psf">PSF</a><a href="/docs">Docs</a>
          <a href="/pypi">PyPI</a><a href="/jobs">Jobs</a><a href="/community">Community</a>
          <a href="/donate">Donate</a><a href="/news">News</a>
        </div>
      </header>
      <section id="content" class="download-content">
        <h1>Download the latest version of Python</h1>
        <p>Download Python 3.15.3 for your operating system from the official release page.</p>
        <p>Looking for Python with a different operating system? Choose the appropriate installer.</p>
        <h2>Active Python releases</h2>
        <p>Choose a maintained Python release and review its support status before installing.</p>
      </section>
      <div class="campaign">
        <p>Support Python for everyone by grabbing a 30% discount on PyCharm. All proceeds to the Python Software Foundation.</p>
        <a href="/offer">Get 30% off PyCharm</a>
      </div>
    </main></body></html>
    """
    text, method = safari._extract_main_content_from_html(html)
    assert method == "html-structured"
    assert "Download the latest version of Python" in text
    assert "Download Python 3.15.3" in text
    assert "Active Python releases" in text
    assert "Skip to content" not in text
    assert "Community" not in text
    assert "Donate" not in text
    assert "discount on PyCharm" not in text
    assert "Get 30% off PyCharm" not in text


def test_main_content_extractor_uses_main_and_has_plain_html_fallback():
    main_html = """
    <body>
      <div class="top-menu">Home Products Services Contact</div>
      <main role="main">
        <h1>Research overview</h1>
        <p>This is the first paragraph of a public research overview with useful details.</p>
        <p>This is the second paragraph and contains additional evidence for the topic.</p>
      </main>
      <div class="site-footer">Footer links and legal notices</div>
    </body>
    """
    text, method = safari._extract_main_content_from_html(main_html)
    assert method == "html-structured"
    assert "Research overview" in text
    assert "first paragraph" in text
    assert "top-menu" not in text
    assert "Footer links" not in text

    plain_html = "<body><span>Plain public page content with no semantic wrapper. " + ("Useful detail " * 20) + "</span></body>"
    fallback, fallback_method = safari._extract_main_content_from_html(plain_html)
    assert fallback_method == "html-fallback"
    assert "Plain public page content" in fallback



def link_page_html():
    return """
    <html><body>
      <header class="site-header"><a href="/home">Home navigation</a></header>
      <main><article>
        <header><h1>No Heroes Here</h1></header>
        <div itemprop="articleBody">
          <p>No Heroes Here is a cooperative castle-defense game with several stages,
          different enemies, and a set of tools that players use to protect the kingdom.</p>
          <p>The game can be played alone or with friends. Players coordinate their
          actions, prepare equipment, and defend each castle from waves of enemies.</p>
          <div class="download-list">
            <a href="https://cdn.example.net/files/no-heroes-part1.rar">Download part 1</a>
            <a href="https://cdn.example.net/files/no-heroes-part2.rar">Download part 2</a>
            <a href="https://cdn.example.net/files/no-heroes-part3.rar">Download part 3</a>
          </div>
          <a href="https://cdn.example.net/video/no-heroes-trailer.mp4">Game trailer</a>
          <a href="https://cdn.example.net/video/No.Heroes.Here.Trailer.mp4">https://cdn.example.net/video/No.Heroes.Here.Trailer.mp4</a>
          <a href="https://cdn.example.net/images/no-heroes-cover.jpg">Cover image</a>
          <a href="https://example.com/another-game">Another game</a>
          <a href="#download">Jump to downloads</a>
        </div>
        <aside class="related">
          <a href="https://example.com/related-story">Related story</a>
        </aside>
      </article></main>
      <footer><a href="/privacy">Privacy footer</a></footer>
    </body></html>
    """


def test_page_link_extractor_keeps_assets_and_filters_page_chrome():
    links = safari._extract_page_links_from_html(
        link_page_html(), "https://example.com/game"
    )
    by_text = {item["text"]: item for item in links}

    assert len(links) == 7
    assert by_text["No Heroes Here Trailer"]["type"] == "video"
    assert by_text["Download part 1"]["type"] == "download"
    assert by_text["Download part 2"]["type"] == "download"
    assert by_text["Download part 3"]["type"] == "download"
    assert by_text["Game trailer"]["type"] == "video"
    assert by_text["Cover image"]["type"] == "image"
    assert by_text["Another game"]["type"] == "internal"
    assert all("related-story" not in item["url"] for item in links)
    assert all("privacy" not in item["url"] for item in links)
    assert all("Jump to downloads" != item["text"] for item in links)


def test_collect_includes_structured_links_for_direct_page():
    url = "https://example.com/game"
    runner = FakeRunner([
        page_response(
            url, url, "No Heroes Here", "Rendered article text",
            source=link_page_html(),
        ),
        '{"closed":true}',
    ])
    with patch.object(socket, "getaddrinfo", side_effect=dns_public):
        result = safari.collect(
            "Read the No Heroes Here page", url=url, runner=runner
        )

    source = result["sources"][0]
    assert source["read"] is True
    assert len(source["links"]) == 7
    assert source["links"][0]["type"] == "download"
    assert source["links"][4]["text"] == "No Heroes Here Trailer"
    assert source["links"][3]["type"] == "video"
    assert len(runner.scripts) == 2


def test_collect_uses_semantic_html_when_rendered_text_contains_chrome():
    article_html = """
    <html><body>
      <nav>Home Search Account</nav>
      <main><article>
        <header><h1>Article title</h1></header>
        <p>The actual article body contains useful information about the subject.</p>
        <p>A second paragraph adds enough detail to verify the extraction quality.</p>
        <p>A third paragraph explains the practical implications for readers.</p>
      </article></main>
      <footer>Privacy Terms</footer>
    </body></html>
    """
    runner = FakeRunner([
        search_response(),
        page_response(
            "https://example.com/a", "https://example.com/a", "Article title",
            "Home Search Account Article title Privacy Terms",
            source=article_html,
        ),
        page_response("https://example.org/b", "https://example.org/b", "Example B page", "B" * 50),
        '{"closed":true}',
    ])
    with patch.object(socket, "getaddrinfo", side_effect=dns_public):
        result = safari.collect("latest public information", mode="smart", runner=runner)
    first = result["sources"][0]
    assert first["read"] is True
    assert first["extraction"] == "html-structured"
    assert "actual article body" in first["text"]
    assert "Home Search Account" not in first["text"]
    assert "Privacy Terms" not in first["text"]


def test_page_scripts_use_semantic_dom_and_bounded_html_fallback():
    session = {
        "window_id": 10,
        "original_tab_index": 1,
        "work_tab_index": 2,
        "original_url": "https://example.net/home",
        "expected_url": "https://www.google.com/search?q=latest",
    }
    script = safari._read_script(session, "https://example.com/article")
    open_script = safari._open_script("https://example.com/article")
    assert "article,main,[role='main']" in script
    assert "_JS_PAGE_HTML" not in script
    assert 'if domText is "" then' not in script
    assert "document.documentElement.outerHTML" in script
    assert "slice(0, 180000)" in script
    assert "slice(0, 180000)" in open_script
    assert "set pageSource to do JavaScript" in script
    assert "source of workTab" not in script
    assert "isPromoBlock" in script
    assert "skip-link" in script
    assert "180000" in script
    assert "9000" in script
    assert "cloneNode(true)" in script
    assert "aria-hidden" in script
    assert "mainnav" in script
    assert "shouldDropLinkBlock" in script
    assert "bestLinkDensity > 0.48" in script
    assert "donate" in script


def test_public_url_rejects_internal_and_nonstandard_targets():
    for value in (
        "file:///etc/passwd",
        "http://127.0.0.1/admin",
        "http://192.168.1.1/",
        "https://printer.local/",
        "https://example.com:8443/",
        "https://example.com/article?access_token=secret",
        "https://user:pass@example.com/",
    ):
        try:
            safari._validate_public_url(value, resolve=False)
        except safari.SafariError as error:
            assert error.code == "blocked_url"
        else:
            raise AssertionError("Unsafe URL was accepted: " + value)


def test_collect_reuses_one_temporary_tab_and_reads_serially():
    runner = FakeRunner([
        search_response(),
        page_response("https://example.com/a", "https://www.example.com/a", "Example A page", "A" * 250),
        page_response("https://example.org/b", "https://example.org/b", "Example B page", "B" * 50),
        '{"closed":true}',
    ])
    with patch.object(socket, "getaddrinfo", side_effect=dns_public):
        result = safari.collect("latest public information", mode="smart", runner=runner)
    assert result["provider"] == "safari"
    assert len(result["sources"]) == 2
    assert result["sources"][0]["read"] is True
    assert result["sources"][0]["title"] == "Example A page"
    assert result["sources"][0]["url"] == "https://www.example.com/a"
    assert result["sources"][1]["read"] is False
    assert len(runner.scripts) == 4
    search_script, search_timeout = runner.scripts[0]
    first_read_script, first_read_timeout = runner.scripts[1]
    second_read_script, second_read_timeout = runner.scripts[2]
    cleanup_script, cleanup_timeout = runner.scripts[3]
    assert "search the web for" in search_script
    assert "make new tab" in search_script and "return outputJson" in search_script
    assert "make new document" not in search_script and "activate" not in search_script.lower()
    assert "tab 2 of targetWindow" in first_read_script and "https://example.com/a" in first_read_script
    # Guard against the search-results URL; the destination must not replace it
    # until AppleScript has validated the existing temporary tab.
    assert "https://www.google.com/search?q=latest" in first_read_script
    assert "tab 2 of targetWindow" in second_read_script and "https://example.org/b" in second_read_script
    assert "https://www.example.com/a" in second_read_script
    assert "make new tab" not in first_read_script and "make new tab" not in second_read_script
    assert "close workTab" in cleanup_script
    assert search_timeout == 20 and first_read_timeout == 12 and second_read_timeout == 12 and cleanup_timeout == 5
    assert len(runner.shell_calls) == 4
    assert not runner.outputs



def test_collect_runs_multiple_queries_in_one_temporary_tab_and_diversifies_sources():
    second = {
        "url": "https://www.google.com/search?q=second",
        "title": "Google Search",
        "text": "Example C public information C Example D public information D",
        "source": (
            '<a href="https://example.net/c">Example C</a>'
            '<a href="https://example.org/d">Example D</a>'
            '<a href="https://example.com/a?utm_source=second">Duplicate Example A</a>'
        ),
        "dom": "",
        "session": {
            "window_id": 10, "original_tab_index": 1, "work_tab_index": 2,
            "original_url": "https://example.net/home",
            "expected_url": "https://www.google.com/search?q=second",
        },
    }
    runner = FakeRunner([
        search_response(),
        json.dumps(second),
        page_response("https://example.com/a", "https://example.com/a", "Example A", "A page content " * 20),
        page_response("https://example.net/c", "https://example.net/c", "Example C", "C page content " * 20),
        page_response("https://example.org/b", "https://example.org/b", "Example B", "B page content " * 20),
        page_response("https://example.org/d", "https://example.org/d", "Example D", "D page content " * 20),
        '{"closed":true}',
    ])
    with patch.object(socket, "getaddrinfo", side_effect=dns_public):
        result = safari.collect(
            "public information",
            queries=["public information", "independent public information"],
            mode="smart",
            runner=runner,
        )
    assert len(result["sources"]) == 4
    hosts = [urlsplit(row["url"]).hostname for row in result["sources"]]
    assert len(set(hosts)) == 3, hosts
    assert len(runner.scripts) == 7
    second_search_script = runner.scripts[1][0]
    assert "search the web for" in second_search_script
    assert "https://www.google.com/search?q=latest" in second_search_script
    assert "tab 2 of targetWindow" in second_search_script
    assert "set windowId to id of targetWindow" in second_search_script
    assert "make new tab" not in second_search_script
    assert "https://example.com/a" in runner.scripts[2][0]


def test_cleanup_accepts_current_or_pending_page_url():
    session = {
        "window_id": 10,
        "original_tab_index": 1,
        "work_tab_index": 2,
        "original_url": "https://example.net/home",
        "expected_url": "https://www.google.com/search?q=latest",
        "pending_url": "https://example.com/article",
    }
    script = safari._close_script(session)
    assert "https://www.google.com/search?q=latest" in script
    assert "https://example.com/article" in script
    assert "currentWorkURL is not" in script


def test_quick_mode_uses_one_tab_and_does_not_read_pages():
    runner = FakeRunner([search_response(), '{"closed":true}'])
    with patch.object(socket, "getaddrinfo", side_effect=dns_public):
        result = safari.collect("latest public information", mode="quick", runner=runner)
    assert len(result["sources"]) == 2
    assert len(runner.scripts) == 2
    assert "close workTab" in runner.scripts[1][0]
    assert not runner.outputs


def test_direct_url_reads_without_search():
    runner = FakeRunner([
        json.dumps({
            "requested_url": "https://example.com/article",
            "url": "https://example.com/article",
            "title": "Article",
            "text": "Public article text " * 20,
            "session": {
                "window_id": 10, "original_tab_index": 1, "work_tab_index": 2,
                "original_url": "https://example.net/home",
                "expected_url": "https://example.com/article",
            },
        }),
        '{"closed":true}',
    ])
    with patch.object(socket, "getaddrinfo", side_effect=dns_public):
        result = safari.collect(
            "Read https://example.com/article",
            url="https://example.com/article",
            runner=runner,
        )
    assert result["provider"] == "safari"
    assert result["sources"][0]["read"] is True
    assert len(runner.scripts) == 2
    assert "search the web for" not in runner.scripts[0][0]
    assert "close workTab" in runner.scripts[1][0]


def test_never_launches_safari_when_it_is_not_running():
    runner = FakeRunner(running=False)
    try:
        safari.collect("latest news", runner=runner)
    except safari.SafariError as error:
        assert error.code == "browser_not_running"
    else:
        raise AssertionError("Expected Safari not running to fail closed")
    assert not runner.scripts


def test_no_window_is_reported_without_opening_a_new_window():
    runner = FakeRunner(['{"error":"no_window"}'])
    try:
        safari.SafariBrowser(runner).search_page("latest news")
    except safari.SafariError as error:
        assert error.code == "browser_no_window"
    else:
        raise AssertionError("Expected no-window failure")
    assert "make new document" not in runner.scripts[0][0]


def test_cancelled_request_stops_before_touching_safari():
    event = threading.Event()
    event.set()
    runner = FakeRunner()
    try:
        safari.collect("latest news", runner=runner, cancel_event=event)
    except safari.SafariError as error:
        assert error.code == "cancelled"
    else:
        raise AssertionError("Expected cancelled request to stop")
    assert not runner.shell_calls and not runner.scripts


def test_open_link_uses_new_safari_tab_and_keeps_it_open():
    url = "https://example.com/trailer.mp4"
    runner = FakeRunner([json.dumps({"url": url, "title": "Trailer"})])
    with patch.object(socket, "getaddrinfo", side_effect=dns_public):
        result = safari.open_link(url, runner=runner)
    assert result["url"] == url
    assert result["title"] == "Trailer"
    assert len(runner.scripts) == 1
    script = runner.scripts[0][0]
    assert "make new tab at end of tabs" in script
    assert "set URL of workTab to" in script
    assert "close workTab" not in script


def test_open_link_fails_closed_for_private_urls_and_when_safari_is_closed():
    runner = FakeRunner(running=False)
    try:
        safari.open_link("http://127.0.0.1/admin", runner=runner)
    except safari.SafariError as error:
        assert error.code == "blocked_url"
    else:
        raise AssertionError("Expected private URL to be rejected")
    assert not runner.shell_calls and not runner.scripts

    with patch.object(socket, "getaddrinfo", side_effect=dns_public):
        try:
            safari.open_link("https://example.com/article", runner=runner)
        except safari.SafariError as error:
            assert error.code == "browser_not_running"
        else:
            raise AssertionError("Expected Safari-not-running failure")
    assert not runner.scripts


def main():
    test_search_parser_filters_engine_and_private_urls()
    test_safari_query_normalization_is_not_hardcoded_to_imdb()
    test_stale_search_engine_titles_are_not_article_evidence()
    test_collect_rejects_stale_google_title_and_uses_the_result_title()
    test_search_provider_owned_service_hosts_are_filtered()
    test_site_scope_and_redirect_unwrap()
    test_page_scripts_use_semantic_dom_and_bounded_html_fallback()
    test_main_content_extractor_prefers_article_and_removes_page_chrome()
    test_main_content_extractor_removes_generic_navigation_link_lists_and_promotions()
    test_python_download_page_filters_nested_site_header_and_sponsor_promo()
    test_main_content_extractor_uses_main_and_has_plain_html_fallback()
    test_page_link_extractor_keeps_assets_and_filters_page_chrome()
    test_collect_includes_structured_links_for_direct_page()
    test_collect_uses_semantic_html_when_rendered_text_contains_chrome()
    test_public_url_rejects_internal_and_nonstandard_targets()
    test_collect_reuses_one_temporary_tab_and_reads_serially()
    test_collect_runs_multiple_queries_in_one_temporary_tab_and_diversifies_sources()
    test_cleanup_accepts_current_or_pending_page_url()
    test_quick_mode_uses_one_tab_and_does_not_read_pages()
    test_direct_url_reads_without_search()
    test_never_launches_safari_when_it_is_not_running()
    test_no_window_is_reported_without_opening_a_new_window()
    test_cancelled_request_stops_before_touching_safari()
    test_open_link_uses_new_safari_tab_and_keeps_it_open()
    test_open_link_fails_closed_for_private_urls_and_when_safari_is_closed()
    print("Safari browser adapter offline checks passed (24/24)")


if __name__ == "__main__":
    main()
