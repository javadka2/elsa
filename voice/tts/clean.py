"""Prepare streamed assistant text for speech without reading citations or links.

The visible chat keeps its source links. This speech-only pass removes URLs,
citation markers and the appended Sources/منابع section before TTS.
"""
import re

_EMOJI = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF\uFE0F\u200d]+"
)
_MD = re.compile(r"[*_#>~]+")
_MD_LINK = re.compile(r"\[([^\]]+)\]\(\s*https?://[^)]+\)", re.I)
_URL = re.compile(r"(?:https?://|www\.)[^\s<>()]+", re.I)
_CITATION = re.compile(r"(?<!\w)\[\d+\]")
_SOURCE_HEADING = re.compile(r"^\s*(?:#{1,6}\s*)?(?:sources?|references?|citations?|منابع|مراجع)(?:\s*:?\s*$|\s*:)", re.I)
_SOURCE_ROW = re.compile(r"^\s*\[\d+\].*https?://", re.I)
_SENTENCE_END = set(".!?؟\n")
_CODE_FENCE = chr(96) * 3


def _speech_line(line: str) -> str:
    line = _MD_LINK.sub(r"\1", line)
    line = _URL.sub("", line)
    line = _CITATION.sub("", line)
    line = re.sub(r"\s+([,.;:!?؟])", r"\1", line)
    line = re.sub(r"[ \t]{2,}", " ", line)
    line = re.sub(chr(96) + r"+", "", line)
    return _MD.sub("", _EMOJI.sub("", line))


def clean_stream(chunks, max_chars: int = 0):
    """Yield speech-safe lines while preserving incremental delivery."""
    buffer = ""
    in_code = False
    in_sources = False
    spoken = 0

    def emit_line(raw_line):
        nonlocal in_code, in_sources, spoken
        if _CODE_FENCE in raw_line:
            in_code = not in_code
            return None
        if in_code:
            return None
        if _SOURCE_HEADING.match(raw_line) or _SOURCE_ROW.match(raw_line):
            in_sources = True
            return None
        if in_sources:
            return None
        line = _speech_line(raw_line)
        if not line.strip():
            return ""
        if max_chars and spoken + len(line) > max_chars:
            allowed = max_chars - spoken
            candidate = line[:allowed]
            end = max((candidate.rfind(ch) for ch in _SENTENCE_END), default=-1)
            if end >= 0:
                spoken += end + 1
                return candidate[:end + 1]
            return None
        spoken += len(line)
        return line

    for chunk in chunks:
        if in_sources:
            return
        buffer += str(chunk)
        while "\n" in buffer:
            raw_line, buffer = buffer.split("\n", 1)
            line = emit_line(raw_line)
            if line:
                yield line + "\n"
            if in_sources or (max_chars and spoken >= max_chars):
                return

    if buffer and not in_sources:
        line = emit_line(buffer)
        if line:
            yield line
