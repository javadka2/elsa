"""Make Alexa's chat text pleasant to listen to (works on a live stream).

URLs, inline citations and bibliography sections stay visible in the HUD but are
never read aloud. Fenced code blocks are skipped, and speech is emitted by sentence.
"""
import re

_EMOJI = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF\uFE0F\u200d]+"
)
_MD = re.compile(r"[*_#>~]+")
_MD_LINK = re.compile(r"\[([^\]]+)\]\((?:https?://|www\.)[^)]*\)")
_URL = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>]+")
_CITATION = re.compile(r"(?i)\[(?:\d+(?:\s*,\s*\d+)*|(?:source|ref)\s*#?\s*\d+)\]")
_SOURCE_HEADING = re.compile(
    r"(?im)^[ \t]*(?:#{1,6}\s*)?(?:\*{1,2})?"
    r"(?:sources?|references?|citations?|links?|منابع|مراجع|لینک(?:‌ها|ها)?)"
    r"(?:\*{1,2})?\s*:"
)
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?؟])\s+|\n+")


def _clean_piece(value: str) -> str:
    value = _MD_LINK.sub(r"\1", value)
    value = _URL.sub("", value)
    value = _CITATION.sub("", value)
    value = _MD.sub("", _EMOJI.sub("", value))
    value = re.sub(r"[ \t]{2,}", " ", value)
    value = re.sub(r"\s+([,.;!?؟])", r"\1", value)
    return value.strip()


def clean_stream(chunks, max_chars: int = 0):
    in_code = False
    ticks = 0
    spoken = 0
    pending = ""
    stopped = False

    for chunk in chunks:
        for ch in str(chunk or ""):
            if ch == chr(96):
                ticks += 1
                if ticks == 3:
                    in_code = not in_code
                    ticks = 0
                continue
            ticks = 0
            if in_code:
                continue
            pending += ch

            # Stop as soon as the appended bibliography heading arrives, even
            # when the stream delivers that heading across several chunks.
            heading = _SOURCE_HEADING.search(pending)
            if heading:
                pending = pending[:heading.start()]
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

    if pending and not stopped:
        cleaned = _clean_piece(pending)
        if cleaned:
            yield cleaned
