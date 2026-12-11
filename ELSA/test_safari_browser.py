"""Offline contracts for the Safari-first browser retrieval adapter."""
from __future__ import annotations

import json
import socket
import subprocess
import threading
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
        "text": "Example A\nA current description for source A\nExample B\nA description for source B",
        "source": source,
        "dom": "",
        "session": {
            "window_id": 10, "original_tab_index": 1, "work_tab_index": 2,
            "original_url": "https://example.net/home",
            "expected_url": "https://www.google.com/search?q=latest",
        },
    })


def page_response(url, final_url, title, text):
    return json.dumps({
        "requested_url": url, "url": final_url,
        "title": title, "text": text,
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


def main():
    test_search_parser_filters_engine_and_private_urls()
    test_search_provider_owned_service_hosts_are_filtered()
    test_site_scope_and_redirect_unwrap()
    test_public_url_rejects_internal_and_nonstandard_targets()
    test_collect_reuses_one_temporary_tab_and_reads_serially()
    test_cleanup_accepts_current_or_pending_page_url()
    test_quick_mode_uses_one_tab_and_does_not_read_pages()
    test_direct_url_reads_without_search()
    test_never_launches_safari_when_it_is_not_running()
    test_no_window_is_reported_without_opening_a_new_window()
    test_cancelled_request_stops_before_touching_safari()
    print("Safari browser adapter offline checks passed (11/11)")


if __name__ == "__main__":
    main()
