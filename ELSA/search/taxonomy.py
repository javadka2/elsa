"""What people mean by «عکس», «ویدیو», «کد», «سند»... as file extensions."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FileType:
    key: str
    fa: str
    en: str
    extensions: frozenset[str]
    words: tuple[str, ...]            # normalised words that name this type (fa + en)
    name_hints: tuple[str, ...] = ()  # file-name parts that also count (e.g. screenshots)


def _t(key, fa, en, exts, words, hints=()):
    return FileType(key, fa, en, frozenset(exts.split()), tuple(words.split("|")), tuple(hints))


TYPES: tuple[FileType, ...] = (
    _t("image", "عکس", "image", "png jpg jpeg heic heif gif webp tif tiff bmp raw cr2 nef arw dng",
       "عکس|تصویر|فوتو|عکسا|عکس ها|photo|photos|picture|pictures|image|images|pic|pics"),
    _t("screenshot", "اسکرین‌شات", "screenshot", "png jpg", "اسکرین شات|اسکرینشات|اسکرین شات ها|screenshot|screenshots|screen shot",
       ("screenshot", "screen shot", "اسکرین", "cleanshot")),
    _t("video", "ویدیو", "video", "mp4 mov mkv avi m4v webm wmv flv", "ویدیو|ویدئو|فیلم|کلیپ|video|videos|movie|movies|clip|clips"),
    _t("audio", "صوت", "audio", "mp3 m4a wav flac aac ogg aiff opus", "آهنگ|موزیک|صوت|ویس|آهنگ ها|music|song|songs|audio|track|tracks|podcast"),
    _t("pdf", "PDF", "PDF", "pdf", "پی دی اف|پیدیاف|pdf|pdfs"),
    _t("document", "سند", "document", "doc docx txt rtf md pages odt epub", "سند|داکیومنت|مستند|نوشته|ورد|word|document|documents|doc|docs|text file"),
    _t("spreadsheet", "جدول", "spreadsheet", "xls xlsx csv numbers ods tsv", "اکسل|جدول|اسپردشیت|excel|spreadsheet|spreadsheets|csv|sheet"),
    _t("presentation", "ارائه", "presentation", "ppt pptx key odp", "پاورپوینت|ارائه|اسلاید|پرزنتیشن|powerpoint|presentation|slides|keynote|deck"),
    _t("code", "کد", "code", "py js ts tsx jsx html css scss json java kt c cpp h hpp swift go rs rb php sh sql ipynb vue yaml yml toml",
       "کد|سورس|برنامه نویسی|اسکریپت|code|source|script|scripts|python|javascript"),
    _t("archive", "فایل فشرده", "archive", "zip rar 7z tar gz tgz bz2 xz", "فشرده|زیپ|آرشیو|zip|archive|archives|rar|compressed"),
    _t("installer", "نصب‌کننده", "installer", "dmg pkg app iso", "نصب کننده|دی ام جی|اینستالر|installer|installers|dmg|pkg"),
    _t("design", "طراحی", "design file", "psd ai sketch fig xd svg indd afdesign", "طراحی|فتوشاپ|فیگما|اسکچ|design|photoshop|figma|sketch|illustrator"),
    _t("font", "فونت", "font", "ttf otf woff woff2", "فونت|font|fonts"),
    _t("database", "دیتابیس", "database", "db sqlite sqlite3 sql mdb", "دیتابیس|پایگاه داده|database|sqlite"),
    _t("ebook", "کتاب", "ebook", "epub mobi azw3 djvu", "کتاب|ایبوک|ebook|book|books|epub"),
)
BY_KEY = {t.key: t for t in TYPES}
_WORDS: list[tuple[str, FileType]] = sorted(((w, t) for t in TYPES for w in t.words), key=lambda pair: len(pair[0]), reverse=True)


def types_in_text(text: str) -> list[FileType]:
    """Types named in a (normalised) sentence, most specific word first, no duplicates."""
    padded = f" {text.casefold()} "
    found: list[FileType] = []
    for word, file_type in _WORDS:
        # Persian words may carry a short ending: عکسم، عکسی، ویدیوها
        ending = r"(?:ها|های|هام|هامو|م|مو|ی|ا|ای|رو)?" if not word.isascii() else ""
        pattern = rf"(?<![\w\u0600-\u06FF]){re.escape(word)}{ending}(?![\w\u0600-\u06FF])"
        if re.search(pattern, padded) and file_type not in found:
            found.append(file_type)
            padded = re.sub(pattern, " ", padded, count=1)
    return found


def resolve(spec: str) -> list[FileType]:
    """'عکس', 'pdf,video', 'py' ... -> FileType list (unknown words are treated as extensions)."""
    result: list[FileType] = []
    for raw in re.split(r"[,\s|]+", spec.strip().casefold()):
        if not raw:
            continue
        found = types_in_text(raw)
        if found:
            result += [t for t in found if t not in result]
        elif raw.strip(".").isalnum():
            result.append(FileType(raw.strip("."), raw, raw, frozenset({raw.strip(".")}), (raw,)))
    return result


def matches(path: Path | str, types: list[FileType]) -> bool:
    if not types:
        return True
    name = Path(path).name.casefold()
    extension = name.rsplit(".", 1)[-1] if "." in name else ""
    for file_type in types:
        if file_type.key == "screenshot":
            if extension in file_type.extensions and any(name.startswith(h) or h in name for h in file_type.name_hints):
                return True
        elif extension in file_type.extensions:
            return True
    return False


def kind_of(path: Path | str) -> str:
    """Best single type key for a file (used on result cards)."""
    name = Path(path).name.casefold()
    extension = name.rsplit(".", 1)[-1] if "." in name else ""
    if extension in {"png", "jpg"} and any(h in name for h in BY_KEY["screenshot"].name_hints):
        return "screenshot"
    for file_type in TYPES:
        if file_type.key != "screenshot" and extension in file_type.extensions:
            return file_type.key
    return "file"
