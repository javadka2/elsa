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


_SYNDICATION_SIMILARITY_THRESHOLD = 0.90
_SYNDICATION_SHINGLE_WIDTH = 5
_SYNDICATION_MIN_SHINGLES = 8


def _source_text_variants(row: dict) -> list[str]:
    if not isinstance(row, dict):
        return []
    variants = []
    for field in ("text", "snippet"):
        value = re.sub(r"\s+", " ", str(row.get(field) or "")).strip()
        if len(value) >= 80:
            variants.append(value[:12000])
    return list(dict.fromkeys(variants))


def _word_shingles(value: str) -> set[tuple[str, ...]]:
    tokens = re.findall(r"[a-z0-9\u0600-\u06ff]{2,}", str(value or "").casefold())
    width = _SYNDICATION_SHINGLE_WIDTH
    if len(tokens) < width + _SYNDICATION_MIN_SHINGLES - 1:
        return set()
    return {tuple(tokens[index:index + width]) for index in range(len(tokens) - width + 1)}


def source_content_similarity(left: dict, right: dict) -> float:
    """Measure near-verbatim text overlap; this is a syndication signal, not authorship proof."""
    left_variants = [_word_shingles(value) for value in _source_text_variants(left)]
    right_variants = [_word_shingles(value) for value in _source_text_variants(right)]
    left_variants = [value for value in left_variants if len(value) >= _SYNDICATION_MIN_SHINGLES]
    right_variants = [value for value in right_variants if len(value) >= _SYNDICATION_MIN_SHINGLES]
    best = 0.0
    for left_set in left_variants:
        for right_set in right_variants:
            smaller, larger = (left_set, right_set) if len(left_set) <= len(right_set) else (right_set, left_set)
            overlap = len(smaller & larger) / len(smaller)
            best = max(best, overlap)
    return round(best, 3)


def source_relationship(left: dict, right: dict) -> dict:
    """Describe publisher/content overlap without claiming that unflagged sources are independent."""
    left_domain = domain_key(left.get("url", ""))
    right_domain = domain_key(right.get("url", ""))
    if left_domain and right_domain and left_domain == right_domain:
        return {"status": "same_publisher", "similarity": 0.0}
    if not left_domain or not right_domain:
        return {"status": "unknown_domain", "similarity": 0.0}
    similarity = source_content_similarity(left, right)
    status = "likely_syndicated" if similarity >= _SYNDICATION_SIMILARITY_THRESHOLD else "not_flagged"
    return {"status": status, "similarity": similarity}


def source_independence_profiles(sources: list[dict]) -> list[dict]:
    """Report same-publisher and near-duplicate relationships; never certify independence."""
    rows = [row for row in sources if isinstance(row, dict) and type(row.get("id")) is int]
    profiles = {
        row["id"]: {
            "source_id": row["id"],
            "status": "no_near_duplicate_detected",
            "related_source_ids": [],
            "max_content_similarity": 0.0,
        }
        for row in rows
    }
    for index, left in enumerate(rows):
        for right in rows[index + 1:]:
            relationship = source_relationship(left, right)
            if relationship["status"] not in {"same_publisher", "likely_syndicated"}:
                continue
            for source_id, other_id in ((left["id"], right["id"]), (right["id"], left["id"])):
                profile = profiles[source_id]
                profile["related_source_ids"].append(other_id)
                profile["max_content_similarity"] = max(
                    profile["max_content_similarity"], relationship["similarity"]
                )
                if relationship["status"] == "likely_syndicated":
                    profile["status"] = "likely_syndicated"
                elif profile["status"] == "no_near_duplicate_detected":
                    profile["status"] = "same_publisher"
    return [
        {**profile, "related_source_ids": sorted(set(profile["related_source_ids"]))}
        for _, profile in sorted(profiles.items())
    ]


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


def _tokens(value: str) -> set[str]:
    return {
        token for token in re.findall(r"[a-z0-9\u0600-\u06ff]{2,}", str(value or "").casefold())
        if token not in _STOP
    }


def _coverage(query_tokens: set[str], value: str) -> float:
    return len(query_tokens & _tokens(value)) / len(query_tokens) if query_tokens else 0.0


_TOPIC_TERMS = {
    "health": {
        "health", "healthcare", "medical", "medicine", "clinical", "patient",
        "disease", "treatment", "diagnosis", "hospital", "pharma", "drug",
        "پزشکی", "سلامت", "درمان", "بیماری", "بیمار", "تشخیص", "بیمارستان", "دارو",
    },
    "law_policy": {
        "law", "legal", "legislation", "regulation", "policy", "statute",
        "court", "rights", "قانون", "حقوق", "قانونگذاری", "مقررات", "سیاست", "دادگاه",
    },
    "science": {
        "science", "scientific", "research", "study", "paper", "journal",
        "experiment", "physics", "chemistry", "biology", "astronomy",
        "علم", "علمی", "پژوهش", "تحقیق", "مطالعه", "مقاله", "آزمایش", "فیزیک", "زیست", "نجوم",
    },
    "finance": {
        "finance", "financial", "stock", "stocks", "shares", "earnings",
        "revenue", "investor", "market", "profit", "budget", "سهام", "بورس",
        "درآمد", "سرمایه", "مالی", "اقتصاد", "شرکت", "بودجه",
    },
    "technology": {
        "technology", "software", "api", "developer", "documentation", "docs",
        "version", "security", "computer", "programming", "فناوری", "تکنولوژی",
        "نرم", "افزار", "برنامه", "نویسی", "مستندات", "نسخه", "امنیت",
    },
    "sports": {
        "sport", "sports", "football", "soccer", "basketball", "tennis",
        "league", "match", "player", "team", "tournament", "ورزش", "فوتبال",
        "بسکتبال", "تنیس", "لیگ", "مسابقه", "بازیکن", "تیم",
    },
    "entertainment": {
        "film", "movie", "series", "television", "actor", "actress", "director",
        "cast", "album", "music", "cinema", "entertainment", "فیلم", "سینما",
        "سریال", "بازیگر", "کارگردان", "موسیقی", "آلبوم",
    },
}

_TOPIC_SPECIFIC_TERMS = {
    "health": {
        "healthcare", "medical", "medicine", "clinical", "patient", "disease",
        "treatment", "diagnosis", "hospital", "pharma", "drug", "پزشکی",
        "سلامت", "درمان", "بیماری", "بیمار", "تشخیص", "بیمارستان", "دارو",
    },
    "law_policy": {
        "law", "legal", "legislation", "regulation", "statute", "court",
        "rights", "قانون", "حقوق", "قانونگذاری", "مقررات", "دادگاه",
    },
    "science": {
        "science", "scientific", "physics", "chemistry", "biology", "astronomy",
        "experiment", "علم", "علمی", "آزمایش", "فیزیک", "زیست", "نجوم",
    },
    "finance": {
        "finance", "financial", "stock", "stocks", "shares", "earnings",
        "revenue", "investor", "profit", "budget", "سهام", "بورس", "درآمد",
        "سرمایه", "مالی", "اقتصاد", "بودجه",
    },
    "technology": {
        "technology", "software", "api", "developer", "documentation", "docs",
        "version", "security", "computer", "programming", "فناوری", "تکنولوژی",
        "نرم", "افزار", "برنامه", "نویسی", "مستندات", "نسخه", "امنیت",
    },
    "sports": {
        "sport", "sports", "football", "soccer", "basketball", "tennis",
        "league", "match", "player", "team", "tournament", "ورزش", "فوتبال",
        "بسکتبال", "تنیس", "لیگ", "مسابقه", "بازیکن", "تیم",
    },
    "entertainment": {
        "film", "movie", "series", "television", "actor", "actress", "director",
        "cast", "album", "music", "cinema", "entertainment", "فیلم", "سینما",
        "سریال", "بازیگر", "کارگردان", "موسیقی", "آلبوم",
    },
}


_OFFICIAL_PRIMARY_CUES = (
    "official", "press release", "newsroom", "investor relations", "annual report",
    "official statement", "official guidance", "official statistics", "filing",
    "اطلاعیه رسمی", "بیانیه رسمی", "گزارش سالانه", "آمار رسمی", "راهنمای رسمی",
)
_RESEARCH_PRIMARY_CUES = (
    "peer reviewed", "research paper", "clinical trial", "systematic review",
    "meta analysis", "journal", "pubmed", "doi", "research", "study", "paper",
    "پژوهش", "تحقیق", "مطالعه", "کارآزمایی", "مقاله", "مجله علمی",
)
_TECHNICAL_DOCUMENTATION_CUES = (
    "documentation", "developer docs", "developer guide", "api reference",
    "technical manual", "دکیومنت", "مستندات", "راهنمای توسعه", "راهنمای فنی",
)
_EDITORIAL_SECONDARY_CUES = (
    "news", "analysis", "review", "interview", "commentary", "opinion",
    "خبر", "تحلیل", "نقد", "مصاحبه", "دیدگاه",
)


def _contains_any_phrase(value: str, phrases: tuple[str, ...]) -> bool:
    normalized = " ".join(re.findall(r"[a-z0-9\u0600-\u06ff]+", str(value or "").casefold()))
    padded = f" {normalized} "
    for phrase in phrases:
        needle = " ".join(re.findall(r"[a-z0-9\u0600-\u06ff]+", phrase.casefold()))
        if needle and f" {needle} " in padded:
            return True
    return False


def _query_topic(query: str) -> tuple[str, list[str]]:
    query_tokens = _tokens(query)
    matches = {
        topic: sorted(query_tokens & terms)
        for topic, terms in _TOPIC_TERMS.items()
        if query_tokens & terms
    }
    if not matches:
        return "general", []
    weights = {
        topic: len(terms) + len(set(terms) & _TOPIC_SPECIFIC_TERMS.get(topic, set()))
        for topic, terms in matches.items()
    }
    highest = max(weights.values())
    winners = [topic for topic, score in weights.items() if score == highest]
    if len(winners) != 1:
        return "mixed", sorted({term for topic in winners for term in matches[topic]})
    topic = winners[0]
    return topic, matches[topic]


def topic_authority_profile(query: str, row: dict) -> dict:
    """Estimate source-role fit for a topic; this is not publisher verification or a truth score."""
    topic, matched_terms = _query_topic(query)
    domain_profile = authority_profile(row)
    tier = domain_profile["tier"]
    try:
        parts = urlsplit(str(row.get("url") or ""))
        path = parts.path or ""
    except ValueError:
        path = ""
    source_text = " ".join((
        path, str(row.get("title") or ""), str(row.get("snippet") or ""),
        str(row.get("text") or ""),
    ))
    roles = []
    if tier == "community_platform":
        roles.append("community")
    if _contains_any_phrase(source_text, _TECHNICAL_DOCUMENTATION_CUES):
        roles.append("technical_documentation")
    if _contains_any_phrase(source_text, _RESEARCH_PRIMARY_CUES):
        roles.append("research_primary")
    if _contains_any_phrase(source_text, _OFFICIAL_PRIMARY_CUES):
        roles.append("official_primary")
    if _contains_any_phrase(source_text, _EDITORIAL_SECONDARY_CUES):
        roles.append("editorial_secondary")
    if not roles:
        roles.append("unclassified")
    if "community" in roles:
        primary_role = "community"
    elif "technical_documentation" in roles:
        primary_role = "technical_documentation"
    elif "research_primary" in roles:
        primary_role = "research_primary"
    elif "official_primary" in roles:
        primary_role = "official_primary"
    elif "editorial_secondary" in roles:
        primary_role = "editorial_secondary"
    else:
        primary_role = "unclassified"

    institutional = tier in {
        "government_domain", "academic_domain", "international_org_domain", "military_domain"
    }
    roles_set = set(roles)
    if topic in {"general", "mixed"}:
        fit = "not_assessed"
    elif "community" in roles_set:
        fit = "weak"
    elif topic == "health":
        if (
            tier in {"government_domain", "international_org_domain"}
            or (tier == "academic_domain" and "research_primary" in roles_set)
        ):
            fit = "strong"
        elif institutional or roles_set & {"official_primary", "research_primary"}:
            fit = "possible"
        elif "editorial_secondary" in roles_set:
            fit = "limited"
        else:
            fit = "unclassified"
    elif topic == "law_policy":
        if tier in {"government_domain", "international_org_domain"}:
            fit = "strong"
        elif institutional or "official_primary" in roles_set:
            fit = "possible"
        elif "editorial_secondary" in roles_set:
            fit = "limited"
        else:
            fit = "unclassified"
    elif topic == "science":
        if tier in {"academic_domain", "international_org_domain"} and "research_primary" in roles_set:
            fit = "strong"
        elif tier in {"academic_domain", "international_org_domain"} or "research_primary" in roles_set:
            fit = "possible"
        elif "editorial_secondary" in roles_set:
            fit = "limited"
        else:
            fit = "unclassified"
    elif topic == "finance":
        if tier in {"government_domain", "international_org_domain"} and "official_primary" in roles_set:
            fit = "strong"
        elif institutional or roles_set & {"official_primary", "research_primary"}:
            fit = "possible"
        elif "editorial_secondary" in roles_set:
            fit = "limited"
        else:
            fit = "unclassified"
    elif topic == "technology":
        if "technical_documentation" in roles_set and tier in {"government_domain", "academic_domain"}:
            fit = "strong"
        elif roles_set & {"technical_documentation", "official_primary", "research_primary"}:
            fit = "possible"
        elif "editorial_secondary" in roles_set:
            fit = "limited"
        else:
            fit = "unclassified"
    elif topic == "sports":
        if "official_primary" in roles_set:
            fit = "possible"
        elif "editorial_secondary" in roles_set:
            fit = "limited"
        else:
            fit = "unclassified"
    elif topic == "entertainment":
        if roles_set & {"official_primary", "editorial_secondary"}:
            fit = "possible"
        else:
            fit = "unclassified"
    else:
        fit = "not_assessed"

    basis = [f"domain:{tier}"]
    basis.extend(f"role:{role}" for role in roles if role != "unclassified")
    return {
        "topic": topic,
        "matched_query_terms": matched_terms,
        "role": primary_role,
        "roles": roles,
        "fit": fit,
        "basis": basis,
        "method": "transparent_heuristic",
    }


def _topic_authority_tiebreaker(profile: dict) -> float:
    """Small topic-fit adjustment; source role never overrides direct evidence or relevance."""
    if not isinstance(profile, dict):
        return 0.0
    return {
        "strong": 0.035,
        "possible": 0.015,
        "weak": -0.010,
    }.get(profile.get("fit"), 0.0)


_INDEX_PATH = re.compile(
    r"(?i)/(?:category|categories|tag|tags|topic|topics|archive|archives|section|sections|"
    r"cinema-news|movie-news|news-category|browse|latest|feed|page/\d+)(?:/|$)"
)
_SITE_SELF_DESCRIPTION = re.compile(
    r"(?i)(?:\b(?:provides?|offers?|publishes|features|covers|is a (?:website|site|portal))\b.{0,60}\b(?:news|reviews?|articles)\b"
    r"|سایت\s+\S+.{0,40}(?:ارائه|منتشر|پوشش)\s*(?:می‌?\s?دهد|می‌?\s?کند)"
    r"|(?:معرفی|نقد)\s+فیلم\s+و\s+سریال,?\s*اخبار)"
)
_SEARCH_PAGE_TITLE = re.compile(r"(?i)\b(?:google|bing|yahoo|duckduckgo)\s+search\b|جست[\u200c ]?و?جو")


def page_kind(row: dict) -> str:
    """Classify a result as article, index (homepage/category/site blurb) or search_page.

    Index pages describe a site or list headlines; they are weak evidence for a
    concrete event and must not be summarised as if they were the news itself.
    """
    if not isinstance(row, dict):
        return "article"
    title = str(row.get("title") or "")
    if _SEARCH_PAGE_TITLE.search(title):
        return "search_page"
    try:
        parts = urlsplit(str(row.get("url") or ""))
    except ValueError:
        return "article"
    path = (parts.path or "/").rstrip("/")
    if not path or _INDEX_PATH.search(parts.path or "") or re.search(r"(?i)/(?:news|latest|headlines)$", path):
        return "index"
    if _SITE_SELF_DESCRIPTION.search(str(row.get("snippet") or "")[:400]):
        return "index"
    text = str(row.get("text") or "")
    if row.get("read") is True and text:
        # A page that is only a column of short headlines, with no real paragraph,
        # is a listing even when its URL looks like an article path.
        lines = [x for x in text.splitlines() if x.strip()]
        if not any(len(x) > 250 for x in lines) and len(extract_headlines(text, limit=5)) >= 5:
            return "index"
    return "article"


_CHROME_TOKENS = re.compile(
    r"(?i)\b(?:sign in|log ?in|subscribe|skip to|hot topics|cookies?|privacy|terms|feedback|refresh|"
    r"missing:|newsletter|advertisement|follow us|read more)\b"
    r"|ورود|ثبت[\u200c ]?نام|عضویت|منو|تبلیغات|حریم خصوصی|ادامه مطلب|بیشتر بخوانید"
)


_BLURB_WORDS = re.compile(
    r"(?i)\b(?:news|scores?|results?|fixtures?|videos?|highlights|reviews?|trailers?|features|transfers?)\b"
    r"|اخبار|نقد|بررسی|تریلر|تیزر|معرفی|گزارش‌ها"
)


def looks_like_blurb(line: str) -> bool:
    """Site self-description such as 'News, scores, results and videos from X'."""
    return len(_BLURB_WORDS.findall(str(line or ""))) >= 3


def looks_like_chrome(line: str) -> bool:
    """True for navigation/boilerplate lines (menus, sign-in links, tag clouds)."""
    line = str(line or "")
    if _CHROME_TOKENS.search(line):
        return True
    latin = [w for w in line.split() if w[:1].isalpha() and w[:1].isascii()]
    if len(latin) >= 8:
        return sum(1 for w in latin if w[:1].isupper()) / len(latin) >= 0.7
    return False


def extract_headlines(text: str, limit: int = 8) -> list[str]:
    """Pull headline-like lines out of an index/category page, language-agnostic."""
    found, seen = [], set()
    for raw in re.split(r"[\r\n]+", str(text or "")):
        line = re.sub(r"\s+", " ", raw).strip(" \t-–—|•·›»")
        if not 28 <= len(line) <= 180 or len(line.split()) < 4:
            continue
        if looks_like_chrome(line) or looks_like_blurb(line) or re.search(r"(?i)https?://|www\.", line):
            continue
        if re.fullmatch(r"[\d\s:/.\-–]+", line):
            continue
        key = re.sub(r"\W+", " ", line.casefold()).strip()
        if key in seen:
            continue
        seen.add(key)
        found.append(line)
        if len(found) >= limit:
            break
    return found


def relevance_score(query: str, row: dict) -> float:
    """Relevance heuristic with a small topic-role fit tie-breaker, not a trust score."""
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
    profile = row.get("topic_authority")
    if not isinstance(profile, dict) or profile.get("topic") != _query_topic(query)[0]:
        profile = topic_authority_profile(query, row)
    score += _topic_authority_tiebreaker(profile)
    try:
        rank = max(1, int(row.get("_research_rank", row.get("search_rank", 10))))
    except (TypeError, ValueError):
        rank = 10
    kind = page_kind(row)
    if kind == "search_page":
        score -= 0.35
    elif kind == "index" and not row.get("_site_named"):
        score -= 0.18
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
        if site_restricted:
            candidate["_site_named"] = True
        candidate["authority"] = authority_profile(candidate)
        candidate["topic_authority"] = topic_authority_profile(query, candidate)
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
            if any(
                source_content_similarity(item[1], chosen[1]) >= _SYNDICATION_SIMILARITY_THRESHOLD
                for chosen in selected
            ):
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
                # Never refill the result list with near-verbatim syndicated
                # copies that the diversity pass deliberately rejected.
                if any(
                    source_content_similarity(item[1], chosen[1]) >= _SYNDICATION_SIMILARITY_THRESHOLD
                    for chosen in selected
                ):
                    continue
                selected.append(item)
                if len(selected) >= limit:
                    break

    return [
        {key: value for key, value in row.items() if not key.startswith(("_research_", "_site_"))}
        for _, row in selected[:limit]
    ]
