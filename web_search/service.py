"""Collect real sources. No LLM, browser session, cookies, file access or execution."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit
from .providers import search, domain
from .security import WebError, get, public_url, safe_query

_ELSA_ROOT = str(Path(__file__).resolve().parents[1] / "ELSA")
if _ELSA_ROOT not in sys.path:
    sys.path.insert(0, _ELSA_ROOT)
from search.web_sources import rank_and_diversify

MODES = {"quick": (4, 0), "smart": (5, 3), "deep": (8, 5)}


class PageText(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "template"}
    BLOCK = {"p", "article", "section", "h1", "h2", "h3", "li", "tr", "br", "div"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ignored = []
        self.parts = []
        self.title = []
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.ignored.append(tag)
        if tag == "title":
            self.in_title = True
        if not self.ignored and tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.ignored:
            while self.ignored:
                if self.ignored.pop() == tag:
                    break
        if tag == "title":
            self.in_title = False
        if not self.ignored and tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.ignored:
            return
        if self.in_title:
            self.title.append(data)
        else:
            self.parts.append(data)


def extract(raw, content_type):
    if content_type == "text/plain":
        return "", re.sub(r"\s+", " ", raw).strip()
    parser = PageText()
    parser.feed(raw)
    lines = [" ".join(line.split()) for line in "".join(parser.parts).splitlines()]
    return " ".join("".join(parser.title).split())[:180], "\n".join(dict.fromkeys(line for line in lines if line))


def read_page(row, *, transport=get, site=""):
    result = dict(row)
    try:
        final, raw, content_type = transport(row["url"], allowed_site=site)
        if site:
            host = urlsplit(final).hostname.lower()
            if host != site and not host.endswith("." + site):
                raise WebError("site_redirect")
        title, text = extract(raw, content_type)
        if len(text) < 120:
            raise WebError("insufficient_page_text")
        result.update(url=final, title=title or row["title"], text=text[:9000], read=True)
    except (WebError, OSError, ValueError, UnicodeError, HTTPException):
        result.update(read=False, text="")
    return result


def collect(query, *, url="", site="", mode="smart", queries=None, search_fn=search, reader=read_page, progress=lambda **kw: None):
    query = safe_query(query)
    if mode not in MODES:
        raise WebError("invalid_mode")
    if site:
        site = domain(site)
    started = time.monotonic()
    count, pages = MODES[mode]
    if url:
        url = public_url(url)
        rows = [{"url": url, "title": urlsplit(url).hostname, "snippet": "", "date": "", "provider": "direct"}]
        provider = "direct"
        pages = 1
    else:
        # Strip only a known dispatch wrapper; never rewrite names or constraints.
        search_query = re.sub(
            r"^(?:please\s+)?(?:search (?:the )?web|web search|search online)\s*:\s*",
            "", query, flags=re.I,
        )
        if queries is None:
            search_queries = [search_query]
        else:
            if not isinstance(queries, list) or not queries or len(queries) > 3:
                raise WebError("invalid_request")
            search_queries = []
            for item in queries:
                if not isinstance(item, str):
                    raise WebError("invalid_request")
                term = safe_query(item)
                if term and term not in search_queries:
                    search_queries.append(term)
            if search_query not in search_queries:
                search_queries.insert(0, search_query)
            search_queries = search_queries[:3]
        progress(stage="searching", mode=mode, total=len(search_queries))
        all_rows = []
        provider = ""
        for query_index, term in enumerate(search_queries):
            try:
                found, current_provider = search_fn(term, site, count)
            except WebError:
                if not all_rows:
                    raise
                break
            provider = current_provider or provider
            for search_rank, row in enumerate(found or [], start=1):
                if isinstance(row, dict):
                    all_rows.append({
                        **row,
                        "_research_query_index": query_index,
                        "_research_rank": search_rank,
                    })
        # Relevance must be scored against the user's primary topic, not
        # whichever secondary query happened to run last.
        rows = rank_and_diversify(all_rows, search_queries[0], limit=count, site_restricted=bool(site))
        if not rows:
            raise WebError("no_results")
    progress(stage="reading", mode=mode, provider=provider, total=min(len(rows), pages))
    if pages:
        with ThreadPoolExecutor(max_workers=3) as pool:
            selected = list(pool.map(lambda row: reader(row, site=site), rows[:pages]))
        rows = selected + rows[pages:]
    sources = []
    seen = set()
    for row in rows:
        if row["url"] in seen or not (row.get("read") or row.get("snippet")):
            continue
        seen.add(row["url"])
        public_row = {key: value for key, value in row.items() if not key.startswith("_research_")}
        sources.append({**public_row, "id": len(sources) + 1, "read": bool(row.get("read")), "text": row.get("text", "")})
    return {"sources": sources, "provider": provider, "mode": mode, "elapsed_ms": round((time.monotonic()-started)*1000)}
