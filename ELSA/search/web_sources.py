"""Shared source deduplication, relevance ranking and domain diversification."""
from __future__ import annotations

import math
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TRACKING_KEYS = {"fbclid", "gclid", "dclid", "mc_cid", "mc_eid", "ref_src", "igshid"}
_MULTI_LABEL_SUFFIXES = {
    "ac.uk", "co.uk", "gov.uk", "org.uk", "com.au", "net.au", "org.au",
    "edu.au", "gov.au", "co.nz", "org.nz", "com.br", "com.mx", "com.ar",
    "co.jp", "or.jp", "ne.jp", "co.in", "net.in", "org.in", "com.sg",
    "com.tr", "com.tw", "com.cn", "com.hk", "com.my", "co.za",
}
_STOP = set("""
a an the and or but if then than of to in on at for from by with about into
is are was were be been being it its this that these those as we you your i
me my our their they them he she his her who what which where when why how
can could would should do does did have has had not no yes all any some most
more latest newest current new recent world worldwide ever history year years
best top highest ranked ranking popular
از به در تو روی برای با و یا که این اون آن هست است هستند بود بودند چیست چیه
چه کدام درباره راجع راجب جهان جهانی تاریخ سال سالها ترین
""".split())


def canonical_url(value: str) -> str:
    """Strip fragments and common tracking parameters for identity/dedup only."""
    try:
        parts = urlsplit(str(value or ""))
        if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
            return str(value or "")
        host = parts.hostname.lower().rstrip(".").removeprefix("www.")
        port = parts.port
        netloc = host
        if port and not ((parts.scheme.lower() == "https" and port == 443) or
                         (parts.scheme.lower() == "http" and port == 80)):
            netloc = f"{host}:{port}"
        query = sorted(
            (key, item) for key, item in parse_qsl(parts.query, keep_blank_values=False, max_num_fields=100)
            if not key.lower().startswith("utm_") and key.lower() not in _TRACKING_KEYS
        )
        path = re.sub(r"/{2,}", "/", parts.path or "/")
        if path != "/":
            path = path.rstrip("/")
        return urlunsplit((parts.scheme.lower(), netloc, path or "/", urlencode(query), ""))
    except (TypeError, ValueError):
        return str(value or "")


def domain_key(value: str) -> str:
    """Approximate registrable domain without a third-party public-suffix database."""
    try:
        host = (urlsplit(str(value or "")).hostname or "").lower().rstrip(".").removeprefix("www.")
    except ValueError:
        return ""
    if not host:
        return ""
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    suffix2 = ".".join(labels[-2:])
    if suffix2 in _MULTI_LABEL_SUFFIXES and len(labels) >= 3:
        return ".".join(labels[-3:])
    return suffix2


_AUTHORITY_DOMAIN_GROUPS = (
    ("government_domain", (".gov", ".gov.uk", ".gov.au", ".govt.nz", ".gc.ca", ".gouv.fr")),
    ("academic_domain", (".edu", ".edu.au", ".ac.uk", ".ac.nz", ".ac.jp", ".edu.cn", ".edu.in")),
    ("international_org_domain", (".int",)),
    ("military_domain", (".mil",)),
)
_COMMUNITY_DOMAINS = ("reddit.com", "quora.com", "stackoverflow.com", "stackexchange.com")


def authority_profile(row: dict) -> dict:
    """Return transparent domain signals, not a universal source-credibility verdict."""
    try:
        host = (urlsplit(str(row.get("url") or "")).hostname or "").lower().rstrip(".").removeprefix("www.")
    except ValueError:
        host = ""
    if not host:
        return {"tier": "unclassified", "signal": "none", "basis": "domain_only"}
    for tier, suffixes in _AUTHORITY_DOMAIN_GROUPS:
        if any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in suffixes):
            return {"tier": tier, "signal": "institutional_domain_suffix", "basis": "heuristic"}
    if any(host == domain or host.endswith("." + domain) for domain in _COMMUNITY_DOMAINS):
        return {"tier": "community_platform", "signal": "user_generated_platform", "basis": "heuristic"}
    return {"tier": "unclassified", "signal": "none", "basis": "domain_only"}


def _authority_tiebreaker(row: dict) -> float:
    """Small relevance tie-breaker for institutional domain signals only."""
    tier = authority_profile(row)["tier"]
    return {
        "government_domain": 0.035,
        "academic_domain": 0.030,
        "international_org_domain": 0.025,
        "military_domain": 0.020,
    }.get(tier, 0.0)


def _tokens(value: str) -> set[str]:
    return {
        token for token in re.findall(r"[a-z0-9\u0600-\u06ff]{2,}", str(value or "").casefold())
        if token not in _STOP
    }


def _coverage(query_tokens: set[str], value: str) -> float:
    return len(query_tokens & _tokens(value)) / len(query_tokens) if query_tokens else 0.0


def relevance_score(query: str, row: dict) -> float:
    """Relevance heuristic with a small institutional-domain tie-breaker, not a trust score."""
    query_tokens = _tokens(query)
    if not query_tokens:
        return 0.0
    title = str(row.get("title") or "")
    snippet = str(row.get("snippet") or "")
    body = str(row.get("text") or "")
    score = (
        0.52 * _coverage(query_tokens, title)
        + 0.28 * _coverage(query_tokens, snippet)
        + 0.20 * _coverage(query_tokens, body)
    )
    phrase = " ".join(query.casefold().split())
    if phrase and phrase in " ".join(title.casefold().split()):
        score += 0.16
    if row.get("read") is True and len(body) >= 120:
        score += 0.10
    score += _authority_tiebreaker(row)
    try:
        rank = max(1, int(row.get("_research_rank", row.get("search_rank", 10))))
    except (TypeError, ValueError):
        rank = 10
    return score + 0.08 / rank


def rank_and_diversify(rows: list[dict], query: str, *, limit: int = 8, site_restricted: bool = False) -> list[dict]:
    """Deduplicate URL variants, rank relevance, then spread results across domains.

    An explicit single-site request disables domain diversification so the user's
    site constraint is respected instead of silently replaced by other websites.
    """
    if not isinstance(rows, list) or limit <= 0:
        return []
    unique: dict[str, dict] = {}
    scores: dict[str, float] = {}
    for original in rows:
        if not isinstance(original, dict):
            continue
        url = str(original.get("url") or "")
        parts = urlsplit(url)
        if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
            continue
        key = canonical_url(url)
        if not key:
            continue
        candidate = dict(original)
        candidate["authority"] = authority_profile(candidate)
        score = relevance_score(query, candidate)
        if key in unique:
            old = unique[key]
            old_score = scores[key]
            old_quality = (bool(old.get("read")), len(str(old.get("text") or "")),
                           len(str(old.get("snippet") or "")),
                           -int(old.get("_research_rank", 99) or 99))
            new_quality = (bool(candidate.get("read")), len(str(candidate.get("text") or "")),
                           len(str(candidate.get("snippet") or "")),
                           -int(candidate.get("_research_rank", 99) or 99))
            if new_quality > old_quality or score > old_score:
                unique[key], scores[key] = candidate, score
            continue
        unique[key], scores[key] = candidate, score

    ranked = sorted(
        unique.items(),
        key=lambda item: (-scores[item[0]],
                          int(item[1].get("_research_query_index", 0) or 0),
                          int(item[1].get("_research_rank", 99) or 99), item[0]),
    )
    if site_restricted:
        selected = ranked[:limit]
    else:
        domains = {domain_key(row.get("url", "")) for _, row in ranked}
        domains.discard("")
        per_domain_cap = max(1, math.ceil(limit / max(1, len(domains))))
        selected = []
        counts: dict[str, int] = {}
        for item in ranked:
            domain = domain_key(item[1].get("url", ""))
            if not domain or counts.get(domain, 0) >= per_domain_cap:
                continue
            selected.append(item)
            counts[domain] = counts.get(domain, 0) + 1
            if len(selected) >= limit:
                break
        if len(selected) < limit:
            selected_keys = {key for key, _ in selected}
            for item in ranked:
                if item[0] in selected_keys:
                    continue
                selected.append(item)
                if len(selected) >= limit:
                    break

    return [
        {key: value for key, value in row.items() if not key.startswith("_research_")}
        for _, row in selected[:limit]
    ]
