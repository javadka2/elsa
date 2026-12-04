"""Persian/English text normalisation and typo tolerance for ROUTING.

The cleaned text is only used to understand the request (patterns, router, file
queries). The chat model still sees what the user really typed.
"""
from __future__ import annotations

import difflib
import re

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_LETTERS = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ة": "ه", "ۀ": "ه", "أ": "ا", "إ": "ا", "ؤ": "و"})
_MARKS = re.compile("[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]")  # harakat, tatweel
_REPEAT = re.compile(r"([آ-ی])\1{2,}")

# colloquial verb stems after «می/نمی» that people type without a half-space
_VERB_STEMS = "خوا|تون|کن|کرد|دون|بین|گم|گی|گه|ذار|شه|شد|شناس|فرست|ریز|بر|خور|خون|نویس|ساز|دار|ر[مدی]|آ[مدی]|گذار|خواب"
_MI = re.compile(rf"(?<![آ-ی])(ن?می)(?=(?:{_VERB_STEMS}))")
_SPLIT_WORDS = (("چندتا", "چند تا"), ("چندتایی", "چند تایی"), ("یدونه", "یه دونه"), ("همینجا", "همین جا"), ("همهجا", "همه جا"))
_PLURAL_NOUNS = "عکس|فایل|پوشه|ویدیو|فیلم|آهنگ|سند|پروژه|برنامه|اپ|دانلود|اسکرین ?شات|تصویر|مقاله|کتاب|گزارش|فونت|پی ?دی ?اف"
_COLLOQUIAL_PLURAL = re.compile(rf"(?<![آ-ی])({_PLURAL_NOUNS})(?:های|هام|ایی|ها|ای|ا)(?![آ-ی])")
_PATHLIKE = re.compile(r"[/\\~]|\.\w{1,5}\b")

VOCABULARY = tuple(sorted(set("""
فایل پوشه دسکتاپ دانلود دانلودها داکیومنت داکیومنتها عکس عکسها تصویر ویدیو فیلم آهنگ موزیک سند پروژه برنامه
پیدا بگرد جستجو سرچ باز بساز پاک حذف منتقل کپی بزرگترین کوچکترین جدیدترین قدیمیترین رندوم تصادفی
صفحه مانیتور اسکرین نمایشگر تقویم یادداشت یادآوری تایمر باتری حافظه لپتاپ کامپیوتر سیستم پنجره کلیپبورد
امروز دیروز فردا هفته ماه امسال اخیر چندتا چند تعداد لیست نشون بده بگو کدوم کجاست
desktop downloads documents folder folders file files image images photo photos video videos music
random largest biggest smallest newest oldest latest search find open create delete move copy screen
laptop computer calendar notes reminder timer battery memory today yesterday week month
یک دو سه چهار پنج شش هفت هشت نه ده یازده دوازده سیزده چهارده پانزده شانزده هفده هجده نوزده بیست سی چهل پنجاه
شصت هفتاد هشتاد نود صد هزار اول دوم سوم چهارم پنجم آخر همین همون اون
بزرگتر کوچکتر جدیدتر قدیمیتر بیشتر کمتر بالای زیر بزرگ کوچک جدید قدیمی
""".split())))


def normalize_text(text: str) -> str:
    """Unify letters/digits, drop marks, fix common colloquial spellings."""
    text = _MARKS.sub("", text).translate(_LETTERS).translate(_DIGITS)
    text = text.replace("\u200c", " ").replace("\u200f", "").replace("\u200e", "")
    text = _REPEAT.sub(r"\1", text)                       # سلاااام -> سلام
    text = _MI.sub(r"\1 ", text)                          # میخوام -> می خوام
    for joined, split in _SPLIT_WORDS:
        text = text.replace(joined, split)
    text = _COLLOQUIAL_PLURAL.sub(lambda m: m.group(1) + " ها", text)   # عکسا -> عکس ها
    return re.sub(r"\s+", " ", text).strip()


def _edit_distance(a: str, b: str) -> int:
    """Damerau-Levenshtein (adjacent swaps count as one edit)."""
    rows = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        rows[i][0] = i
    for j in range(len(b) + 1):
        rows[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            rows[i][j] = min(rows[i - 1][j] + 1, rows[i][j - 1] + 1, rows[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                rows[i][j] = min(rows[i][j], rows[i - 2][j - 2] + 1)
    return rows[len(a)][len(b)]


def correct_typos(text: str, extra_vocabulary: tuple[str, ...] = (), cutoff: float = 0.8) -> str:
    """Replace near-miss words by the closest known command/folder word.

    Conservative on purpose: only words of 4+ letters, same first letter, and
    never anything that looks like a path or file name.
    """
    vocabulary = tuple(w.casefold() for w in (*VOCABULARY, *extra_vocabulary))
    known = set(vocabulary)
    out: list[str] = []
    for token in text.split(" "):
        bare = token.strip(".,!?؟،:;«»\"'()")
        folded = bare.casefold()
        if len(bare) < 4 or folded in known or _PATHLIKE.search(bare) or any(c.isdigit() for c in bare):
            out.append(token)
            continue
        if any(folded.startswith(w) and len(folded) - len(w) <= 3 for w in vocabulary if len(w) >= 4):
            out.append(token)   # an inflection of a known word (reminders, folders, دانلودهام), not a typo
            continue
        if len(folded) <= 5:   # short words: one edit (substitution, swap, missing/extra letter)
            close = [w for w in vocabulary if w[0] == folded[0] and len(w) >= 4 and _edit_distance(folded, w) <= 1]
        else:
            close = [w for w in difflib.get_close_matches(folded, vocabulary, n=3, cutoff=cutoff)
                     if w[0] == folded[0] and abs(len(w) - len(folded)) <= 2]
        out.append(token.replace(bare, close[0]) if close else token)
    return " ".join(out)


def routing_text(text: str, extra_vocabulary: tuple[str, ...] = ()) -> str:
    return correct_typos(normalize_text(text), extra_vocabulary)
