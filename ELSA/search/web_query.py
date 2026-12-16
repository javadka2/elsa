"""Deterministic understanding and search-query planning for public web research.

This module classifies the user's research intent without tying the planner to
one website or content category. It never performs retrieval or invents URLs.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from conversation.normalize import expand_english_slang, normalize_text


_SITE_ALIASES = (
    ("imdb", "imdb.com"),
    ("youtube", "youtube.com"),
    ("reddit", "reddit.com"),
    ("wikipedia", "wikipedia.org"),
    ("wiki pedia", "wikipedia.org"),
    ("github", "github.com"),
    ("twitch", "twitch.tv"),
    ("vimeo", "vimeo.com"),
    ("netflix", "netflix.com"),
    ("instagram", "instagram.com"),
    ("facebook", "facebook.com"),
    ("tiktok", "tiktok.com"),
    ("ویکی پدیا", "wikipedia.org"),
    ("یوتیوب", "youtube.com"),
    ("ردیت", "reddit.com"),
    ("گیت هاب", "github.com"),
)

_SITE_CONTEXT = (
    r"(?:\b(?:on|in|from|at)\s+(?:the\s+)?|"
    r"(?:در|تو|توی|از|روی)\s+(?:سایت\s+)?|"
    r"(?:site|website|سایت)\s*[: ]\s*)"
)
_DOMAIN = r"((?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)+)"
_DOMAIN_CONTEXT = re.compile(_SITE_CONTEXT + _DOMAIN + r"(?![\w.-])", re.I)

_EXPLICIT_PREFIX = re.compile(
    r"^(?:please\s+)?(?:search (?:the )?web|web search|search online)\s*:\s*",
    re.I,
)
_NAVIGATION_SEARCH = re.compile(
    r"^(?:please\s+)?(?:go to|visit|open)\s+(?:the\s+)?[\w.-]+"
    r"(?:\s+[\w.-]+)?\s+(?:and|then)\s+(?:search|look up|find)\s*:?\s*(.+)$",
    re.I,
)

_PERSON_EN = re.compile(r"^(?:who\s+(?:is|was|are|were))\s+(.+)$", re.I)
_PERSON_FA_SUFFIX = re.compile(
    r"^(.+?)\s+(?:کی\s*(?:هست|ه|بود)|کیه|کی\s*بود)\s*[؟?.!]*$",
    re.I,
)
_PERSON_FA_PREFIX = re.compile(r"^(?:چه کسی|کی)\s+(?:هست|بود)\s+(.+)$", re.I)
_BIO_EN = re.compile(r"^(?:biography|profile)\s+(?:of|for)\s+(.+)$", re.I)

_ABOUT_EN = re.compile(
    r"^(?:please\s+)?(?:can you\s+)?(?:tell me about|give me "
    r"(?:some\s+)?(?:information|details|info)\s+about|"
    r"what do we know about|what is known about|learn about)\s+(.+)$",
    re.I,
)
_ABOUT_FA = re.compile(
    r"^(?:لطفا\s*)?(?:درباره|راجع به|راجب|در مورد|پیرامون)\s+(.+)$",
    re.I,
)
_ABOUT_FA_SUFFIX = re.compile(
    r"^(.+?)\s+(?:رو|را)?\s*(?:معرفی کن|توضیح بده|اطلاعات بده|برام بگو|بهم بگو|بگو)\s*[؟?.!]*$",
    re.I,
)
_DEFINITION_EN = re.compile(r"^(?:what is|what are|what was|what were)\s+(.+)$", re.I)
_DEFINITION_FA = re.compile(r"^(.+?)\s+(?:چیست|چیه|چه هست|چه بود)\s*[؟?.!]*$", re.I)
_COMPARISON = re.compile(
    r"\b(?:difference between|compare|versus|vs\.?|compared with|"
    r"فرق بین|تفاوت بین|مقایسه کن|مقایسه بین)\b",
    re.I,
)

_RANKING = re.compile(
    r"\btop\s+\d+\b|"
    r"\b(?:most popular|most watched|most streamed|most downloaded|"
    r"highest[- ]grossing|best[- ]selling|best selling|best rated|top rated|"
    r"highest rated|highest ranked|ranked|all[- ]time top)\b|"
    r"\b(?:best|top)\s+(?:movies?|films?|series|shows?|games?|"
    r"universit(?:y|ies)|companies|phones?|laptops?|books?|artists?|actors?|"
    r"players?|apps?|tools?|countries|cities|restaurants?)\b|"
    r"پرفروش(?:ترین)?|محبوب(?:ترین)?|پربیننده(?:ترین)?|پردرآمد(?:ترین)?|"
    r"بالاترین\s+(?:امتیاز|رتبه)|رتبه.?بندی|برترین|"
    r"بهترین\s+(?:فیلم|سریال|بازی|دانشگاه|شرکت|گوشی|کتاب|بازیگر|خواننده|کشور|شهر)",
    re.I,
)
_CURRENT = re.compile(
    r"\b(?:latest|newest|most recent|recently (?:released|added|updated)|"
    r"upcoming|current|today(?:'s)?|this week|this month)\b|"
    r"جدیدترین|تازه.?ترین|آخرین|فعلی|امروز|این هفته|این ماه",
    re.I,
)
_LOCAL_FILE_QUERY = re.compile(
    r"\b(?:files|folders?|directories|desktop|downloads)\b|"
    r"\b(?:latest|newest|current|this|that|my)\s+(?:\w+\s+)?file\b|"
    r"فایل|پوشه|فولدر|دسکتاپ|دانلودها",
    re.I,
)
_LIVE_APP_QUERY = re.compile(
    r"\b(?:what(?:'s| is)\s+(?:currently\s+)?playing|"
    r"what media is playing|what song is playing|what track is playing|"
    r"currently playing|now playing|current (?:song|track|media)|"
    r"what app is (?:open|running)|what window is active)\b|"
    r"الان چی پخش|چی داره پخش میشه|چی پخش میشه|آهنگ در حال پخش",
    re.I,
)
_WEATHER = re.compile(
    r"\bweather|forecast|temperature|rain|snow\b|آب.?و.?هوا|هوا|دما|باران|برف",
    re.I,
)
_PRIVATE_SUBJECT = re.compile(
    r"\b(?:my|me|mine|your|you|yours|his|her|hers|their|theirs|"
    r"this|that|someone|anyone|everybody|myself|yourself)\b|"
    r"دوستم|رفیقم|برادرم|خواهرم|پدرم|مادرم|همسرم|مدیرم|دکترم|"
    r"معلمم|همکارم|خودم|خودت|خودتون|من|تو|شما",
    re.I,
)
_PERSONAL_QUERY = re.compile(
    r"\b(?:my|mine|your|yours|our|ours|his|her|hers|their|theirs|"
    r"myself|yourself)\b|"
    r"دوستم|رفیقم|برادرم|خواهرم|پدرم|مادرم|همسرم|مدیرم|دکترم|"
    r"معلمم|همکارم|خودم|خودت|خودتون",
    re.I,
)
_GENERIC_PERSON_SUBJECT = re.compile(
    r"^(?:the\s+)?(?:best|top|greatest|most popular|current|latest)\b",
    re.I,
)
_HONORIFICS = re.compile(r"^(?:سلطان|آقای|خانم|جناب|مرحوم|مرحومه)\s+", re.I)
_TRAILING_FA_REQUEST = re.compile(
    r"\s+(?:رو|را)?\s*(?:معرفی کن|توضیح بده|اطلاعات بده|برام بگو|بهم بگو|بگو)$",
    re.I,
)


@dataclass(frozen=True)
class WebQueryPlan:
    should_search: bool
    intent: str
    search_query: str
    site: str = ""
    subject: str = ""
    ranking_metric: str = ""
    time_scope: str = ""
    language: str = "en"


def requested_site(text: str) -> str:
    """Extract an explicitly requested public website as a domain restriction."""
    value = normalize_text(str(text or ""))
    for alias, domain in sorted(_SITE_ALIASES, key=lambda item: len(item[0]), reverse=True):
        pattern = _SITE_CONTEXT + re.escape(alias) + r"(?![\w.-])"
        if re.search(pattern, value, re.I):
            return domain
    match = _DOMAIN_CONTEXT.search(value)
    if match:
        return match.group(1).lower().removeprefix("www.")
    return ""


def _remove_site_qualifier(value: str) -> str:
    value = _DOMAIN_CONTEXT.sub(" ", value)
    for alias, _domain in sorted(_SITE_ALIASES, key=lambda item: len(item[0]), reverse=True):
        value = re.sub(_SITE_CONTEXT + re.escape(alias) + r"(?![\w.-])", " ", value, flags=re.I)
    return value


def _clean_subject(value: str) -> str:
    value = str(value or "").strip()
    value = _remove_site_qualifier(value)
    value = _TRAILING_FA_REQUEST.sub("", value)
    value = _HONORIFICS.sub("", value)
    value = re.sub(r"^(?:the|a|an)\s+", "", value, flags=re.I)
    value = re.sub(r"[:;!?؟،,]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip(" .")
    return value[:220]


def _private_subject(value: str) -> bool:
    return not value or bool(_PRIVATE_SUBJECT.search(value))


def _extract_subject(value: str):
    """Return (kind, subject) for common natural-language public fact questions."""
    for pattern, kind in (
        (_PERSON_EN, "person"),
        (_PERSON_FA_SUFFIX, "person"),
        (_PERSON_FA_PREFIX, "person"),
        (_BIO_EN, "person"),
        (_ABOUT_EN, "about"),
        (_ABOUT_FA, "about"),
        (_ABOUT_FA_SUFFIX, "about"),
        (_DEFINITION_EN, "definition"),
        (_DEFINITION_FA, "definition"),
    ):
        match = pattern.match(value)
        if not match:
            continue
        subject = _clean_subject(match.group(1))
        if not subject or _private_subject(subject):
            continue
        if kind == "person" and _GENERIC_PERSON_SUBJECT.search(subject):
            continue
        if re.fullmatch(r"[\d\s+\-*/().=]+", subject):
            continue
        return kind, subject
    return "", ""


def _extract_news_subject(value: str) -> str:
    """Extract the topic from natural-language latest-news requests in English or Persian."""
    text = _EXPLICIT_PREFIX.sub("", str(value or "")).strip()
    text = re.sub(
        r"^(?:please\s+)?(?:(?:can|could)\s+you\s+)?",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"^(?:لطفا\s*)?(?:(?:میتونی|می\s*تونی|می\s*توانی|میشه|می\s*شه|ممکنه)\s+)?",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"^(?:راجب|راجع\s*به|درباره|در\s*مورد|پیرامون)\s+",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"\s+(?:بهم\s+بگی|به\s+من\s+بگی|بهم\s+بگو|برام\s+بگو|به\s+من\s+بگو|بگو|بهم\s+بگید)\s*[؟?.!]*$",
        "",
        text,
        flags=re.I,
    )
    text = re.sub(r"^(?:what\s+(?:are|is)|tell me|give me|show me)\s+", "", text, flags=re.I)
    text = re.sub(r"\s*[؟?.!]+$", "", text).strip()

    patterns = (
        r"^(?:the\s+)?(?:latest|newest|most recent|recent|current|breaking|today(?:'s)?|this week's?)\s+"
        r"(?:news|headlines|updates|developments)\s+(?:about|on|for|in|regarding)\s+(.+)$",
        r"^(?:the\s+)?(?:latest|newest|most recent|recent|current|breaking)\s+"
        r"(.+?)\s+(?:news|headlines|updates|developments)$",
        r"^(?:news|headlines|updates|developments)\s+(?:about|on|for|in|regarding)\s+(.+)$",
        r"^(?:جدیدترین|تازه.?ترین|آخرین)\s+(?:اخبار|خبرهای|خبر)\s+(.+)$",
        r"^(?:اخبار|خبرهای|خبر)\s+(?:(?:جدیدترین|تازه.?ترین|آخرین|جدید)\s+)?"
        r"(?:(?:درباره|راجع\s*به|راجب|در\s*مورد|پیرامون)\s+)?(.+)$",
    )
    for pattern in patterns:
        match = re.match(pattern, text, flags=re.I)
        if not match:
            continue
        subject = _clean_subject(match.group(1))
        subject = re.sub(
            r"\s+(?:right now|now|today|currently|at the moment|this week|this month)\s*$|"
            r"\s+(?:الان|همین الان|امروز|این هفته|این ماه)\s*$",
            "",
            subject,
            flags=re.I,
        ).strip()
        if subject and not _private_subject(subject):
            return subject
    return ""


def _ranking_metric(value: str) -> str:
    if re.search(r"best[- ]selling|best selling", value, re.I):
        return "sales"
    if re.search(r"highest[- ]grossing|box office|gross|پرفروش|فروش|گیشه|درآمد", value, re.I):
        return "revenue"
    if re.search(r"most popular|popular|محبوب", value, re.I):
        return "popularity"
    if re.search(r"most watched|most streamed|viewership|پربیننده", value, re.I):
        return "viewership"
    if re.search(r"best rated|top rated|highest rated|rating|امتیاز", value, re.I):
        return "rating"
    return "general"


def _time_scope(value: str) -> str:
    if re.search(r"\b(?:all[- ]time|of all time|ever)\b|تاریخ|همه دوران", value, re.I):
        return "all_time"
    if re.search(r"\bthis year\b|امسال", value, re.I):
        return "current"
    year = re.search(r"\b(?:19|20)\d{2}\b", value)
    if year:
        return year.group(0)
    if _CURRENT.search(value):
        return "current"
    return ""


def _clean_search_query(value: str) -> str:
    value = _EXPLICIT_PREFIX.sub("", value)
    navigation = _NAVIGATION_SEARCH.match(value)
    if navigation:
        value = navigation.group(1)
    value = _remove_site_qualifier(value)
    value = re.sub(r"(?i)\b(?:please|can you|could you)\b", " ", value)
    value = re.sub(
        r"(?i)^(?:tell me about|give me (?:some )?(?:information|details|info) about|"
        r"what do we know about|what is known about|learn about|"
        r"biography of|profile of)\s+",
        "",
        value,
    )
    value = re.sub(r"^(?:لطفا\s*)?(?:درباره|راجع به|راجب|در مورد|پیرامون)\s+", "", value, flags=re.I)
    value = re.sub(r"(?i)^(?:what is|what are|what was|what were|which is|which are)\s+", "", value)
    value = re.sub(r"(?i)^(?:the|a|an)\s+", "", value)
    value = re.sub(r"[:;!?؟،,]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip(" .")
    return value[:700]


def understand_web_query(text: str) -> WebQueryPlan:
    """Classify a public research request and produce a neutral search-engine query.

    The original wording remains available for answer synthesis. A dispatch
    wrapper and conversational framing are removed only for intent/topic
    extraction, so providers receive the actual subject rather than the
    sentence used to ask for the search.
    """
    raw = normalize_text(expand_english_slang(str(text or ""))).strip()
    language = "fa" if re.search(r"[\u0600-\u06ff]", raw) else "en"
    site = requested_site(raw)
    explicit = bool(_EXPLICIT_PREFIX.match(raw))
    query_text = _EXPLICIT_PREFIX.sub("", raw).strip()

    ranking = bool(_RANKING.search(query_text))
    current = bool(_CURRENT.search(query_text))
    comparison = bool(_COMPARISON.search(query_text))
    subject_kind, subject = _extract_subject(query_text)
    news_subject = _extract_news_subject(query_text)

    if ranking:
        subject_kind, subject = "", ""
        intent = "ranking"
    elif comparison:
        subject_kind, subject = "", ""
        intent = "comparison"
    elif news_subject:
        subject_kind, subject = "news", news_subject
        intent = "news"
    elif current:
        if subject_kind in {"definition", "about"}:
            subject_kind, subject = "", ""
        intent = "current"
    elif subject_kind == "person":
        intent = "person"
    elif subject_kind == "definition":
        intent = "definition"
    elif subject_kind == "about":
        intent = "about"
    elif site:
        intent = "site_restricted"
    elif explicit:
        intent = "explicit"
    else:
        intent = "conversation"

    # Weather has a dedicated local integration; do not steal those requests.
    weather_only = bool(_WEATHER.search(query_text)) and not bool(
        re.search(r"\b(?:news|research|study|report|industry|market)\b|خبر|تحقیق|گزارش", query_text, re.I)
    )
    private = bool(subject and _private_subject(subject))
    # A bare pronoun ("their count", "tell me those") refers to an earlier turn;
    # it is not a researchable subject and must not become a public search.
    pronoun_only = bool(subject and re.fullmatch(
        r"(?:\S*(?:شون|شان)|اینا|اونا|این\s*ها|اون\s*ها|them|those|these|it|that|this|ones?)",
        subject.strip(), re.I))
    personal_query = bool(_PERSONAL_QUERY.search(query_text))
    local_file_query = bool(_LOCAL_FILE_QUERY.search(query_text)) and not site
    live_app_query = bool(_LIVE_APP_QUERY.search(query_text))
    local_context = local_file_query or live_app_query
    should_search = bool(
        explicit
        or (
            not personal_query
            and not local_context
            and (
                ranking
                or (current and not weather_only)
                or (subject_kind and not private and not pronoun_only and not weather_only)
                or (site and not weather_only)
                or (comparison and not weather_only)
            )
        )
    )

    if subject_kind == "news":
        query = (
            f"{subject} آخرین اخبار امروز"
            if language == "fa"
            else f"{subject} latest news today"
        )
    elif subject_kind:
        query = subject
    else:
        query = _clean_search_query(query_text)

    if subject_kind == "person" and not re.search(
        r"\b(?:current|latest|today|now|president|prime minister|ceo|leader)\b|فعلی|امروز|کنونی",
        query_text,
        re.I,
    ):
        query += " biography career notable works" if language == "en" else " زندگی نامه حرفه آثار"
    elif subject_kind == "definition":
        query += " definition overview" if language == "en" else " تعریف معرفی"
    elif subject_kind == "about":
        query += " overview background facts" if language == "en" else " معرفی پیشینه اطلاعات"

    metric = _ranking_metric(query_text) if ranking else ""
    if ranking:
        if metric == "revenue":
            if re.search(r"\b(?:series|shows?|tv)\b|سریال", query_text, re.I):
                extra = "TV series revenue earnings" if language == "en" else "درآمد سریال ها حق پخش درآمد پخش آنلاین"
            elif re.search(r"\b(?:movies?|films?)\b|فیلم", query_text, re.I):
                extra = "worldwide box office gross" if language == "en" else "فروش جهانی گیشه"
            else:
                extra = "worldwide revenue earnings" if language == "en" else "درآمد جهانی"
        elif metric == "sales":
            extra = "sales ranking units sold" if language == "en" else "رتبه بندی فروش تعداد فروش"
        elif metric == "popularity":
            extra = "popularity ranking" if language == "en" else "رتبه بندی محبوبیت"
        elif metric == "viewership":
            extra = "viewership ranking" if language == "en" else "رتبه بندی بینندگان"
        elif metric == "rating":
            extra = "ratings ranking" if language == "en" else "رتبه بندی امتیاز"
        else:
            extra = "ranking" if language == "en" else "رتبه بندی"
        if extra.casefold() not in query.casefold():
            query = (query + " " + extra).strip()

    query = re.sub(r"\s+", " ", query).strip(" .")
    if not query:
        query = _clean_search_query(query_text)
    return WebQueryPlan(
        should_search=should_search,
        intent=intent,
        search_query=query[:1000],
        site=site,
        subject=subject,
        ranking_metric=metric,
        time_scope=_time_scope(query_text) or ("current" if subject_kind == "news" else ""),
        language=language,
    )

def research_queries(text: str, mode: str = "smart") -> list[str]:
    """Build bounded, intent-aware query variants without an extra model call.

    Quick uses one search, Smart two focused searches, and Deep three. The site
    restriction itself is applied by the retrieval adapter to every variant.
    """
    plan = understand_web_query(text)
    primary = plan.search_query or _clean_search_query(str(text or ""))
    limit = {"quick": 1, "smart": 2, "deep": 3}.get(mode, 2)
    if limit == 1:
        return [primary[:700]]
    subject = plan.subject or _clean_search_query(str(text or "")) or primary
    if plan.language == "fa":
        if plan.intent == "person":
            variants = [f"{subject} زندگی نامه رسمی سوابق حرفه ای",
                        f"{subject} آثار مهم جوایز مصاحبه ها"]
        elif plan.intent == "definition":
            variants = [f"{subject} نحوه کار کاربردها مثال ها",
                        f"{subject} مفاهیم اصلی مزایا محدودیت ها"]
        elif plan.intent == "ranking":
            variants = [f"{primary} روش رتبه بندی داده ها منابع",
                        f"{primary} آمار تاریخی معیارهای مقایسه"]
        elif plan.intent == "news":
            variants = [f"{subject} گزارش خبری تازه اعلام شد",
                        f"{subject} خبر امروز"]
        elif plan.intent == "current":
            variants = [f"{primary} تازه ترین اطلاعیه ها اخبار رسمی",
                        f"{primary} به روزرسانی های اخیر تاریخ انتشار"]
        elif plan.intent == "comparison":
            variants = [f"{primary} تفاوت ها نقاط قوت و ضعف بررسی مستقل",
                        f"{primary} مقایسه ویژگی ها معیارهای فنی"]
        else:
            variants = [f"{subject} پیشینه تاریخچه نکات کلیدی",
                        f"{subject} اطلاعات رسمی جزئیات و تحولات اخیر"]
    else:
        if plan.intent == "person":
            variants = [f"{subject} official biography career timeline",
                        f"{subject} notable works awards interviews"]
        elif plan.intent == "definition":
            variants = [f"{subject} how it works applications examples",
                        f"{subject} key concepts benefits limitations"]
        elif plan.intent == "ranking":
            variants = [f"{primary} ranking methodology data sources",
                        f"{primary} historical statistics independent datasets"]
        elif plan.intent == "news":
            variants = [f"{subject} announced report this week",
                        f"{subject} news today"]
        elif plan.intent == "current":
            variants = [f"{primary} latest official announcements updates",
                        f"{primary} recent developments release dates"]
        elif plan.intent == "comparison":
            variants = [f"{primary} differences strengths weaknesses independent reviews",
                        f"{primary} feature comparison technical criteria"]
        else:
            variants = [f"{subject} background history key facts",
                        f"{subject} official information recent developments"]
    output = [primary[:700]]
    seen = {primary.casefold()}
    for value in variants:
        value = re.sub(r"\s+", " ", value).strip()[:700]
        if value and value.casefold() not in seen:
            output.append(value)
            seen.add(value.casefold())
        if len(output) >= limit:
            break
    return output
