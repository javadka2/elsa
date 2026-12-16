"""Natural-language file questions (Persian + English) -> a structured FileQuery.

Deterministic on purpose: «چندتا عکس روی دسکتاپم دارم؟», «یه عکس رندوم انتخاب کن»,
«بزرگ‌ترین ویدیوهای این ماه» are answered without asking a language model to
guess, so they are fast and always interpreted the same way.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from conversation.normalize import routing_text
from search import taxonomy
from search.fileindex import FileQuery, external_volumes, parse_size

WRITE_VERBS = re.compile(
    r"بساز|ایجاد|پاک|حذف|منتقل|جابجا|جا به جا|کپی کن|ریم?نیم|تغییر اسم|اسم .* بذار|مرتب|فشرده کن|زیپ کن|ذخیره|بنویس|"
    r"\b(?:delete|trash|remove|move|copy|rename|create|make|organi[sz]e|compress|write|save|clean)\b"
)
COUNT = re.compile(r"چند ?تا|چند عدد|چند تا|تعداد|how many|\bcount\b|number of")
RANDOM = re.compile(r"رندوم|تصادفی|random|surprise me|خودت (?:یکی )?انتخاب|یکی .{0,25}انتخاب|انتخاب کن|(?:pick|choose|select) (?:one|a|an|any)|\bany one\b")
OPEN = re.compile(r"باز کن|بازش کن|باز کنی|\bopen\b")
LIST = re.compile(r"نشون|لیست|بگو|پیدا|کجا|کدوم|چی|چه |بده|دارم|show|list|find|which|what|where|display|have")
SORTS = (
    (re.compile(r"بزرگ ?ترین|سنگین ?ترین|پر ?حجم ?ترین|largest|biggest|heaviest"), "size", True),
    (re.compile(r"کوچک ?ترین|سبک ?ترین|smallest|lightest"), "size", False),
    (re.compile(r"جدید ?ترین|تازه ?ترین|آخرین|newest|latest|most recent|last"), "modified", True),
    (re.compile(r"قدیمی ?ترین|oldest|earliest"), "modified", False),
)
LOCATIONS = (
    ("desktop", re.compile(r"دسک ?تاپ|میز کار|desktop")),
    ("downloads", re.compile(r"دانلودها|دانلودز|پوشه دانلود|(?:توی|تو|در|از|روی) دانلود(?! کرد)|\bdownloads\b")),
    ("documents", re.compile(r"داکیومنت|اسناد|documents?\b")),
    ("pictures", re.compile(r"پیکچرز|pictures folder|پوشه عکس")),
    ("movies", re.compile(r"movies folder|پوشه فیلم")),
    ("music", re.compile(r"music folder|پوشه موزیک")),
    ("icloud", re.compile(r"آی ?کلود|icloud")),
    ("home", re.compile(r"پوشه شخصی|home folder|\bhome\b")),
    ("computer", re.compile(r"کل (?:لپ ?تاپ|کامپیوتر|مک|سیستم)|همه جا|همه جای|لپ ?تاپ|کامپیوتر|\bمک\b|سیستم|everywhere|anywhere|whole|entire|computer|laptop|\bmac\b|all my")),
)
NUMBER_WORDS = {"یه": 1, "یک": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "هفت": 7, "هشت": 8, "نه": 9, "ده": 10, "بیست": 20}
UNIT_WORDS = {"کیلو": 1024, "کیلوبایت": 1024, "مگ": 1024**2, "مگا": 1024**2, "مگابایت": 1024**2, "گیگ": 1024**3, "گیگابایت": 1024**3,
              "kb": 1024, "k": 1024, "mb": 1024**2, "m": 1024**2, "gb": 1024**3, "g": 1024**3}
SIZE_MORE = r"(?:بزرگ ?تر|بیشتر|بالای|بیش از|سنگین ?تر|more than|larger than|bigger than|over|above|at least)"
SIZE_LESS = r"(?:کوچک ?تر|کمتر|زیر|سبک ?تر|less than|smaller than|under|below|at most)"
_SIZE = re.compile(rf"({SIZE_MORE}|{SIZE_LESS})\s*(?:از)?\s*([\d.]+)\s*({'|'.join(sorted(UNIT_WORDS, key=len, reverse=True))})\b")
LABELS = {"computer": "پوشه‌های کاربر و درایوهای خارجی", "home": "پوشه‌ی شخصی", "desktop": "Desktop", "downloads": "Downloads", "documents": "Documents",
          "pictures": "Pictures", "movies": "Movies", "music": "Music", "icloud": "iCloud Drive"}


@dataclass
class Parsed:
    query: FileQuery
    intent: str                     # count | random | list
    location_label: str
    date_label: str = ""
    location_names: tuple[str, ...] = ()


def home_path(name: str) -> Path:
    return Path.home() / name


def find_folder(name: str) -> Path | None:
    """A folder called `name` near the top of the home folder (3 levels deep)."""
    wanted = name.strip().casefold()
    level = [Path.home()]
    for _ in range(3):
        nxt = []
        for folder in level:
            try:
                for entry in folder.iterdir():
                    if entry.is_dir() and not entry.name.startswith(".") and entry.name != "Library" and not entry.is_symlink():
                        if entry.name.casefold() == wanted:
                            return entry
                        nxt.append(entry)
            except OSError:
                continue
        level = nxt
    return None


def resolve_roots(names: list[str]) -> list[Path]:
    roots: list[Path] = []
    for raw in names or ["home"]:
        key = raw.strip().casefold()
        if key in {"desktop", "downloads", "documents", "pictures", "movies", "music"}:
            roots.append(home_path(key.capitalize()))
        elif key == "icloud":
            roots.append(home_path("Library/Mobile Documents/com~apple~CloudDocs"))
        elif key == "home":
            roots.append(Path.home())
        elif key in {"computer", "all", "everywhere", "mac", "laptop"}:
            roots += [Path.home(), *external_volumes()]
        else:
            path = Path(raw).expanduser()
            if not path.is_absolute():
                home_candidate = Path.home() / path
                if home_candidate.exists() or "/" in raw:
                    path = home_candidate
                else:
                    path = find_folder(raw) or home_candidate
            roots.append(path if path.exists() else path)
    unique: list[Path] = []
    for root in roots:
        if root not in unique and root.exists():
            unique.append(root)
    return unique


def photos_library_originals() -> list[Path]:
    return [p / "originals" for p in (Path.home() / "Pictures").glob("*.photoslibrary") if (p / "originals").exists()]


def _start_of_day(moment: datetime) -> datetime:
    return moment.replace(hour=0, minute=0, second=0, microsecond=0)


def date_window(text: str, now: datetime, persian_week: bool = True) -> tuple[float | None, float | None, str]:
    day = _start_of_day(now)
    week_shift = (now.weekday() - 5) % 7 if persian_week else now.weekday()   # Saturday or Monday start
    week_start = day - timedelta(days=week_shift)
    first_this_month = day.replace(day=1)
    first_last_month = (first_this_month - timedelta(days=1)).replace(day=1)
    rules = (
        (r"دیروز|yesterday", (day - timedelta(days=1), day, "دیروز")),
        (r"امروز|today", (day, None, "امروز")),
        (r"هفته (?:پیش|گذشته|قبل)|last week", (week_start - timedelta(days=7), week_start, "هفته‌ی قبل")),
        (r"این هفته|this week", (week_start, None, "این هفته")),
        (r"ماه (?:پیش|گذشته|قبل)|last month", (first_last_month, first_this_month, "ماه قبل")),
        (r"این ماه|this month", (first_this_month, None, "این ماه")),
        (r"پارسال|سال (?:پیش|گذشته|قبل)|last year", (day.replace(month=1, day=1, year=now.year - 1), day.replace(month=1, day=1), "سال قبل")),
        (r"امسال|این سال|this year", (day.replace(month=1, day=1), None, "امسال")),
    )
    for pattern, (after, before, label) in rules:
        if re.search(pattern, text):
            return after.timestamp(), before.timestamp() if before else None, label
    relative = re.search(r"(\d+)\s*(روز|هفته|ماه|ساعت|days?|weeks?|months?|hours?)\s*(?:اخیر|گذشته|پیش|قبل|ago)?", text)
    if relative and re.search(r"اخیر|گذشته|پیش|قبل|last|past|ago|within", text):
        amount, unit = int(relative.group(1)), relative.group(2)
        delta = (timedelta(hours=amount) if unit in {"ساعت", "hour", "hours"} else
                 timedelta(weeks=amount) if unit.startswith(("هفته", "week")) else
                 timedelta(days=30 * amount) if unit.startswith(("ماه", "month")) else timedelta(days=amount))
        fa_unit = ("ساعت" if unit.startswith(("ساعت", "hour")) else "هفته" if unit.startswith(("هفته", "week"))
                   else "ماه" if unit.startswith(("ماه", "month")) else "روز")
        return (now - delta).timestamp(), None, f"{amount} {fa_unit} اخیر"
    if re.search(r"اخیر|اخیرا|recent|lately", text):
        return (now - timedelta(days=7)).timestamp(), None, "۷ روز اخیر"
    return None, None, ""


def date_keyword(value: str, now: datetime | None = None) -> float | None:
    """ISO date/time or one of today|yesterday|this_week|last_7_days|this_month|this_year -> timestamp."""
    if not value:
        return None
    now = now or datetime.now().astimezone()
    key = value.strip().casefold().replace("_", " ")
    if key in {"today", "yesterday", "this week", "this month", "this year"}:
        return date_window(key, now, persian_week=False)[0]
    if key in {"last 7 days", "recent"}:
        return (now - timedelta(days=7)).timestamp()
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _numbers(text: str) -> int | None:
    cleaned = _SIZE.sub(" ", text)
    cleaned = re.sub(r"\d+\s*(?:روز|هفته|ماه|ساعت|days?|weeks?|months?|hours?)", " ", cleaned)
    digits = re.search(r"(?<![\d.:/-])(\d{1,3})(?![\d.:/-])", cleaned)
    if digits and 0 < int(digits.group(1)) <= 200:
        return int(digits.group(1))
    word = re.search(rf"\b({'|'.join(NUMBER_WORDS)})\s*(?:تا|عدد)\b", text)
    return NUMBER_WORDS[word.group(1)] if word else None


def _name_filter(text: str) -> str:
    quoted = re.search(r"[«\"“']([^»\"”']{2,60})[»\"”']", text)
    if quoted:
        return quoted.group(1).strip()
    named = re.search(r"(?:اسمش|به اسم|با اسم|اسم(?:شون)?|named|called|containing|contains)\s+([^\s]{2,40})", text)
    if not named:
        return ""
    # "...named budget?" must filter on "budget", not "budget?".
    value = named.group(1).strip().strip("?!.,;:؟،؛\"'«»“”()[]")
    plain = value.replace("\u200c", "")
    # "اسم فایل‌های دسکتاپ رو بگو" asks for the names OF the files; "فایل‌های" is not a name.
    generic = re.fullmatch(r"(?:فایل|پوشه|فولدر|files?|folders?)(?:ها|های|هایی|هام|هاش|هاشون)?", plain, re.IGNORECASE)
    if not value or generic or taxonomy.types_in_text(routing_text(value).casefold()):
        return ""
    return value


# Relative references need conversation state, not the broad default root.
# Normalize half-spaces so «همین‌جا» and «همین جا» are equivalent.
_RELATIVE_SCOPE = re.compile(
    r"(?<!\w)(?:this|that|current|same)\s+(?:folder|directory|location)(?!\w)"
    r"|\b(?:here|in it|inside it|in there|inside there|in this one|in that one)\b"
    r"|(?:همین|همون|همان|این|اون|آن)\s*(?:پوشه|فولدر|مسیر|جا)"
    r"|اینجا|اونجا|آنجا|داخلش|درونش|توش"
    # Follow-ups about the previous listing ("how many of them are folders?").
    r"|تاشون|(?:از|بین)\s*(?:اینا|اونا|این\s*ها|اون\s*ها|همشون)"
    r"|\b(?:of|among)\s+(?:them|these|those)\b"
)


def needs_file_scope(text: str) -> bool:
    """Identify a relative read-only file request that needs session context.

    This is a scope gate, not a filename/utterance-to-action mapping. The
    semantic router still decides the exact tool, filter, path and recursion.
    """
    t = routing_text(text).casefold()
    if not _RELATIVE_SCOPE.search(t) or WRITE_VERBS.search(t):
        return False
    file_reference = taxonomy.types_in_text(t) or re.search(
        r"فایل|پوشه|فولدر|\b(?:files?|folders?|directories|directory)\b", t)
    action = COUNT.search(t) or RANDOM.search(t) or LIST.search(t) or OPEN.search(t) or re.search(
        r"چند|فهرست|نشان|[?؟]", t)
    return bool(file_reference and action)


def parse_file_question(text: str, now: datetime | None = None) -> Parsed | None:
    """Return a Parsed query when `text` is a read-only question about files, else None."""
    t = routing_text(text).casefold()
    if WRITE_VERBS.search(t) or needs_file_scope(text):
        return None
    now = now or datetime.now().astimezone()
    types = taxonomy.types_in_text(t)
    has_noun = bool(re.search(r"فایل|پوشه|\bfiles?\b|\bfolders?\b", t))
    count, rand = bool(COUNT.search(t)), bool(RANDOM.search(t))
    sort = next(((key, desc) for pattern, key, desc in SORTS if pattern.search(t)), None)
    if sort and sort[0] == "modified" and not types and not has_noun:
        sort = None                                   # «آخرین» alone is not a file question
    after, before, date_label = date_window(t, now)
    sizes = {"min": None, "max": None}
    for match in _SIZE.finditer(t):
        value = int(float(match.group(2)) * UNIT_WORDS[match.group(3)])
        sizes["min" if re.fullmatch(SIZE_MORE, match.group(1)) else "max"] = value
    name = _name_filter(text)
    if rand and not (types or has_noun):
        return None                                   # «یه عدد رندوم بگو» is not about files
    wants_all = bool(re.search(r"\b(?:all|every)\b|(?:همه|تمام)\s*(?:ی|\u200cی)?", t)) and bool(LIST.search(t)) and not count and not rand
    constraints = bool(types or name or after or sizes["min"] or sizes["max"] or sort or rand or (count and has_noun) or wants_all)
    asking = (count or rand or bool(sort) or bool(LIST.search(t)) or bool(after) or bool(sizes["min"] or sizes["max"])
              or "؟" in text or "?" in text)
    if not (constraints and asking and (types or has_noun)):
        return None
    # A bare type word ("source", "code", "script", "document") in an ordinary sentence
    # is not a file question: "what is the source of the problem?". Something in the
    # sentence must say it is about the user's files: a file noun, a plural or "my",
    # a name, a date, a size or a place. Otherwise the router model decides.
    plural_type = bool(types) and (
        bool(re.search(r"\bها\b|\bهای\b|\bهام\b|\bهایم\b", t))
        or any(taxonomy.types_in_text(word[:-1]) for word in re.findall(r"\b[a-z]{4,}s\b", t) if not word.endswith("ss"))
    )                                              # "scripts", "photos": the plural of a type word
    possessive = bool(re.search(r"\bmy\b|\bmine\b|\bمن\b|هام\b|هایم\b", t))
    # "whole"/"entire"/"anywhere" alone are ordinary words ("whole ELSA and UI"), so the
    # computer counts as a place only in a real phrase ("on my laptop", "کل لپ‌تاپ").
    strong_computer = re.search(
        r"\b(?:my|this|the|whole|entire|all)\s+(?:computer|laptop|mac)\b|\bon\s+(?:my\s+)?(?:computer|laptop|mac)\b"
        r"|کل\s+(?:لپ ?تاپ|کامپیوتر|مک|سیستم)|همه جا|(?:توی|تو|روی)\s+(?:لپ ?تاپ|کامپیوتر|مک|سیستم)", t)
    located = bool(strong_computer) or any(pattern.search(t) for key, pattern in LOCATIONS if key != "computer")
    persian_count = count and bool(re.search(r"[\u0600-\u06FF]", t))      # «چندتا عکس دارم؟»
    if not (has_noun or name or after or before or sizes["min"] or sizes["max"]
            or plural_type or possessive or located or persian_count):
        return None

    names = [key for key, pattern in LOCATIONS if pattern.search(t) and key != "computer"] or (
        ["computer"] if LOCATIONS[-1][1].search(t) or types else ["home"])
    roots = resolve_roots(names)
    if names == ["computer"] and {"image", "video"} & {ft.key for ft in types}:
        roots += photos_library_originals()
    plural = bool(re.search(r"\bها\b|\bهای\b|\bهام\b|photos|videos|files|images|pdfs|songs|documents|screenshots|projects", t))
    explicit = _numbers(t)
    singular_newest = bool(sort and sort[0] == "modified" and not count and not plural)
    limit = explicit or (200 if wants_all else (1 if (singular_newest or (sort and OPEN.search(t) and not plural)) else 10))
    random_count = (explicit or 1) if rand else 0
    query = FileQuery(
        roots=roots, types=[ft for ft in types if ft.key != "ebook"] if len(types) > 1 else types, name_contains=name,
        modified_after=after, modified_before=before, min_size=sizes["min"], max_size=sizes["max"],
        sort=sort[0] if sort else "modified", descending=sort[1] if sort else True, limit=min(limit, 200),
        count_only=count and not rand, random_count=random_count,
        open_after=bool(OPEN.search(t)) and (rand or limit == 1),
    )
    intent = "random" if rand else "count" if count else "list"
    return Parsed(query, intent, " و ".join(LABELS.get(n, n) for n in names), date_label, tuple(names))


def query_from_arguments(arguments: dict, now: datetime | None = None) -> FileQuery:
    """Router/LLM JSON -> FileQuery (every field optional and validated)."""
    names = [n for n in re.split(r"[,|]+", str(arguments.get("location") or "computer")) if n.strip()]
    types = taxonomy.resolve(str(arguments.get("types") or ""))
    sort = str(arguments.get("sort") or "modified").lower()
    if sort not in {"name", "size", "modified", "created", "random"}:
        sort = "modified"
    roots = resolve_roots(names)
    if "computer" in [name.strip().casefold() for name in names] and {"image", "video"} & {ft.key for ft in types}:
        roots.extend(photos_library_originals())
    unique_roots = list(dict.fromkeys(root.resolve() for root in roots if root.exists()))
    return FileQuery(
        roots=unique_roots, types=types, name_contains=str(arguments.get("name_contains") or ""),
        modified_after=date_keyword(str(arguments.get("modified_after") or ""), now),
        modified_before=date_keyword(str(arguments.get("modified_before") or ""), now),
        min_size=parse_size(arguments.get("min_size")), max_size=parse_size(arguments.get("max_size")),
        sort=sort, descending=bool(arguments.get("descending", True)),
        limit=max(1, min(int(arguments.get("limit") or 10), 200)),
        count_only=bool(arguments.get("count_only", False)), random_count=max(0, min(int(arguments.get("random_count") or 0), 50)),
        offset=int(arguments.get("offset") or 0), kind=str(arguments.get("kind") or "file"),
        recursive=bool(arguments.get("recursive", True)), include_hidden=bool(arguments.get("include_hidden", False)),
        include_excluded=bool(arguments.get("include_excluded", False)),
    )
