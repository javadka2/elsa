import re


PERSIAN_LETTERS_RE = re.compile(
    r"[\u0621-\u063A\u0641-\u064A\u066E-\u06D3\u06FA-\u06FF]"
)
LATIN_LETTERS_RE = re.compile(r"[A-Za-z]")
PERSIAN_TOKEN_RE = re.compile(r"[\u0621-\u063A\u0641-\u064A\u066E-\u06D3\u06FA-\u06FF]+")

# Mixed Persian commands often contain long Latin filenames, app names, or
# technical terms. Raw character counts made those turns look English and caused
# tool replies such as "Yep, file created" even though the user spoke Persian.
# These conversational markers are enough to anchor the *sentence language*
# without translating or touching the technical token itself.
PERSIAN_CUES = {
    "من", "تو", "یه", "یک", "این", "اون", "همین", "رو", "را", "روی", "توی", "تو",
    "از", "به", "برای", "با", "که", "چی", "چه", "کجا", "چرا", "فایل", "فولدر", "پوشه",
    "اسم", "بساز", "بسازه", "بکن", "کن", "بذار", "بگو", "بخون", "نشون", "نشان",
    "بنداز", "بفرست", "حذف", "تایید", "تأیید", "منظورم", "دسکتاپ", "دانلود", "داخل",
    "درون", "هست", "دارم", "داره", "میخوام", "می‌خوام", "میشه", "می‌شه", "اکی", "اوکی",
}


def detect_language(
    text: str,
    fallback: str = "fa",
) -> str:
    """Return ``fa`` or ``en`` from conversational language, not filename length.

    Persian requests frequently embed long Latin paths/filenames. We first look
    for real Persian conversational structure and only fall back to letter counts
    when the turn is genuinely ambiguous.
    """

    persian_count = len(PERSIAN_LETTERS_RE.findall(text))
    latin_count = len(LATIN_LETTERS_RE.findall(text))

    if persian_count == 0 and latin_count == 0:
        return fallback
    if persian_count == 0:
        return "en"
    if latin_count == 0:
        return "fa"

    persian_tokens = [token.casefold() for token in PERSIAN_TOKEN_RE.findall(text)]
    cue_hits = sum(1 for token in persian_tokens if token in PERSIAN_CUES)

    # Two conversational Persian cues are a strong signal even when a filename
    # like elsa_v27_long_test_filename.txt contains more Latin characters.
    if cue_hits >= 2:
        return "fa"
    if cue_hits >= 1 and persian_count >= 4:
        return "fa"

    # A reasonably long Persian clause should stay Persian unless Latin text is
    # overwhelmingly dominant. This still lets "What is السا?" resolve English.
    if persian_count >= 8 and persian_count >= latin_count * 0.35:
        return "fa"

    if latin_count >= 8 and latin_count >= persian_count * 1.8:
        return "en"

    return "fa" if persian_count >= latin_count else "en"
