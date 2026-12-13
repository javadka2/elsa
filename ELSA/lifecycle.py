from __future__ import annotations

import re
import unicodedata


_PERSIAN_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u06D6-\u06ED]")
_PUNCT_RE = re.compile(r"[^0-9A-Za-z\u0600-\u06FF\s]+")
_SPACE_RE = re.compile(r"\s+")


def normalize_command(text: str) -> str:
    text = unicodedata.normalize("NFC", text).strip().lower()
    text = text.replace("ي", "ی").replace("ك", "ک")
    text = _PERSIAN_DIACRITICS_RE.sub("", text)
    text = _PUNCT_RE.sub(" ", text)
    return _SPACE_RE.sub(" ", text).strip()


_FA_SLEEP = {
    "خاموش شو",
    "برو بخواب",
    "بخواب",
    "برو حالت خواب",
    "برو تو حالت خواب",
    "فعلا خاموش شو",
    "فعلاً خاموش شو",
    "الکسا خاموش شو",
    "الکسا برو بخواب",
    "الکسا خاموش",
    "الکسا بخواب",
    # Legacy aliases remain accepted for existing wake/sleep habits.
    "السا خاموش شو",
    "السا برو بخواب",
    "السا خاموش",
    "السا بخواب",
    "خاموش",
    "خاموشش کن",
    "فعلا برو بخواب",
    "فعلاً برو بخواب",
}

_EN_SLEEP = {
    "shut down",
    "shutdown",
    "go to sleep",
    "sleep",
    "go offline",
    "turn off",
    "quit",
    "alexa shut down",
    "alexa shutdown",
    "alexa go to sleep",
    "alexa sleep",
    "alexa turn off",
    # Legacy aliases remain accepted.
    "elsa shut down",
    "elsa shutdown",
    "elsa go to sleep",
    "elsa sleep",
    "elsa turn off",
    "go sleep",
}


def is_sleep_command(text: str) -> bool:
    normalized = normalize_command(text)
    return normalized in {normalize_command(x) for x in (_FA_SLEEP | _EN_SLEEP)}


def sleep_reply(language: str) -> str:
    if language == "en":
        return "Okay, going to sleep."
    return "باشه، می‌رم حالت خواب."
