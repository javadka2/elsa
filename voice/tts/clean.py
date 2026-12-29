"""Clean assistant text for speech without changing the visible HUD answer."""
import re
import unicodedata

from emotion.vocal import encode_cues

_EMOJI = re.compile(
    r"[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF\uFE0F\u200D]+"
    r"|(?:[0-9#*]\uFE0F?\u20E3)"
)
_MD = re.compile(r"[*_#>~\x60]+")
_MD_LINK = re.compile(r"\[([^\]]+)\]\((?:https?://|www\.)[^)]*\)")
_URL = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>]+")
_CITATION = re.compile(
    r"(?i)\[(?:\d+(?:\s*,\s*\d+)*|(?:source|ref)\s*#?\s*\d+)\]"
    r"|【\d+】|\[\^?\d+\]|\b(?:source|reference)\s+#?\d+\b"
)
_SUPERSCRIPT = re.compile(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]+")
_SOURCE_WORDS = r"(?:sources?|references?|citations?|links?|منابع|مراجع|لینک(?:‌ها|ها)?)"
_SOURCE_HEADING = re.compile(
    r"(?im)^[ \t]*(?:#{1,6}\s*)?(?:\*{1,2})?"
    + _SOURCE_WORDS
    + r"(?:\*{1,2})?[ \t]*(?::[ \t]*|[ \t]*\r?\n)"
)
_SOURCE_HEADING_EOF = re.compile(
    r"(?im)^[ \t]*(?:#{1,6}\s*)?(?:\*{1,2})?"
    + _SOURCE_WORDS
    + r"(?:\*{1,2})?[ \t]*$"
)
_SOURCE_ENTRY = re.compile(r"(?i)^\s*(?:\[\d+\]|\d+[.)])\s+.*(?:https?://|www\.)")
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?؟])\s+|\n+")


def _clean_piece(value: str) -> str:
    if _SOURCE_ENTRY.match(value):
        return ""
    value = encode_cues(value)      # {kiss}, *laughs* ... -> one private character that survives cleaning
    value = _MD_LINK.sub(r"\1", value)
    value = _URL.sub(" ", value)
    value = _CITATION.sub(" ", value)
    value = _SUPERSCRIPT.sub(" ", value)
    value = _EMOJI.sub(" ", value)
    value = _MD.sub(" ", value)

    # Speak words, not punctuation names such as slash, dash, dot or comma.
    # Preserve apostrophes inside contractions like "don't".
    cleaned = []
    for index, char in enumerate(value):
        category = unicodedata.category(char)
        if char in {"'", "’"} and index > 0 and index + 1 < len(value) and value[index - 1].isalnum() and value[index + 1].isalnum():
            cleaned.append(char)
        elif category.startswith(("P", "S")):
            cleaned.append(" ")
        else:
            cleaned.append(char)
    return re.sub(r"\s+", " ", "".join(cleaned)).strip()


def clean_stream(chunks, max_chars: int = 0):
    in_code = False
    ticks = 0
    spoken = 0
    pending = ""
    stopped = False

    for chunk in chunks:
        for char in str(chunk or ""):
            if char == chr(96):
                ticks += 1
                if ticks == 3:
                    in_code = not in_code
                    ticks = 0
                continue
            ticks = 0
            if in_code:
                continue
            pending += char

            # Sources are rendered separately in the HUD; stop speech before
            # their heading, even when streaming splits "Sources:" across chunks.
            if _SOURCE_HEADING.search(pending):
                pending = _SOURCE_HEADING.split(pending, maxsplit=1)[0]
                stopped = True
                break

            while True:
                boundary = _SENTENCE_BOUNDARY.search(pending)
                if not boundary:
                    break
                piece = pending[:boundary.start()]
                pending = pending[boundary.end():]
                cleaned = _clean_piece(piece)
                if not cleaned:
                    continue
                yield cleaned + " "
                spoken += len(cleaned)
                if max_chars and spoken >= max_chars:
                    return
        if stopped:
            break

    if pending and not stopped and not _SOURCE_HEADING_EOF.match(pending.strip()):
        cleaned = _clean_piece(pending)
        if cleaned:
            yield cleaned
