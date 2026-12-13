"""Provider adapters. Only explicitly configured credentials/endpoints are used."""
from __future__ import annotations

import json
import os
import re
from urllib.parse import parse_qsl, urlencode, urlsplit
from .security import WebError, get, public_url, safe_query


def clean(value, size):
    return re.sub(r"\s+", " ", str(value or "")).strip()[:size]


def domain(value):
    if not isinstance(value, str) or len(value) > 253:
        raise WebError("invalid_site")
    host = value.strip().lower().rstrip(".")
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host):
        raise WebError("invalid_site")
    public_url("https://" + host)
    return host


def _canonical_key(url):
    """Collapse tracking-query and fragment variants of the same public page."""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = re.sub(r"/{2,}", "/", parsed.path or "/").rstrip("/") or "/"
    ignored = {"fbclid", "gclid", "ref", "source", "campaign"}
    query = tuple(sorted(
        (key.lower(), value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key.lower() not in ignored and not key.lower().startswith("utm_")
    ))
    return host, path, query


def search(query, site="", count=6, *, transport=get):
    query = safe_query(query)
    if site:
        site = domain(site)
        query = query + " site:" + site
    provider = os.getenv("WEB_SEARCH_PROVIDER", "auto").strip().lower()
    key = os.getenv("BRAVE_SEARCH_API_KEY", "").strip()
    endpoint = os.getenv("SEARXNG_URL", "").strip().rstrip("/")
    if provider == "auto":
        provider = "brave" if key else "searxng" if endpoint else ""
    if provider == "brave" and key:
        url = "https://api.search.brave.com/res/v1/web/search?" + urlencode({"q": query, "count": count})
        _, body, _ = transport(url, headers={"X-Subscription-Token": key, "Accept": "application/json"}, redirects=0, accept=("application/json",))
        rows = json.loads(body).get("web", {}).get("results", [])
    elif provider == "searxng" and endpoint:
        # Public HTTPS instance only in this revision; no automatic probing or
        # randomly selected public instances, and no secret in the URL.
        p = urlsplit(public_url(endpoint))
        if p.scheme != "https" or p.query:
            raise WebError("invalid_provider_config")
        url = endpoint + "/search?" + urlencode({"q": query, "format": "json"})
        _, body, _ = transport(url, headers={"Accept": "application/json"}, redirects=0, accept=("application/json",))
        rows = json.loads(body).get("results", [])
    else:
        raise WebError("provider_not_configured")
    results = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            url = public_url(row.get("url", ""))
            host = urlsplit(url).hostname.lower()
        except (WebError, ValueError):
            continue
        if site and host != site and not host.endswith("." + site):
            continue
        # Google Translate proxy pages duplicate the original site and often
        # have poorer extraction. Prefer the actual public URL when available.
        if host == "translate.google.com" or host.endswith(".translate.goog"):
            continue
        canonical = _canonical_key(url)
        if canonical in seen:
            continue
        seen.add(canonical)
        results.append({"url": url, "title": clean(row.get("title"), 180) or host,
                        "snippet": clean(row.get("description") or row.get("content"), 450),
                        "date": clean(row.get("page_age") or row.get("publishedDate") or row.get("age"), 60),
                        "provider": provider})
        if len(results) >= count:
            break
    return results, provider
