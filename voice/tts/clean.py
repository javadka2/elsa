"""Make ELSA's chat text pleasant to listen to (works on a live stream).

- drops Markdown symbols and emoji
- skips fenced code blocks (``` ... ```): nobody wants code read aloud
- optional length limit: after `max_chars`, stops at the end of the sentence
"""
import re

_EMOJI = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF\uFE0F\u200d]+"
)
_MD = re.compile(r"[*_#>~]+")
_SENTENCE_END = set(".!?؟\n")


def clean_stream(chunks, max_chars: int = 0):
    in_code = False
    ticks = 0
    spoken = 0
    for chunk in chunks:
        out = []
        for ch in chunk:
            if ch == "`":
                ticks += 1
                if ticks == 3:                 # a code fence: toggle, emit nothing
                    in_code = not in_code
                    ticks = 0
                continue
            ticks = 0                          # single/double backticks are just dropped
            if in_code:
                continue
            out.append(ch)
            if max_chars and spoken + len(out) >= max_chars and ch in _SENTENCE_END:
                text = _MD.sub("", _EMOJI.sub("", "".join(out)))
                if text.strip():
                    yield text
                return                         # long answer: stop at a sentence end
        text = _MD.sub("", _EMOJI.sub("", "".join(out)))
        spoken += len(out)
        if text:
            yield text
