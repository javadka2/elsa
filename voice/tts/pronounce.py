"""Respell words before they are spoken (names the voice mispronounces).

Works on a live stream: a word split across chunks ("Jav" + "ad") is held back
until it is complete, so the replacement still matches."""
from __future__ import annotations

import re
from typing import Iterable, Iterator

_TAIL_WORD = re.compile(r"\w+$", re.UNICODE)


def pronounce_stream(
    chunks: Iterable[str],
    mapping: dict | None,
    *,
    preserve_chunks: bool = False,
) -> Iterator[str]:
    if not mapping:
        yield from chunks
        return
    lowered = {str(k).casefold(): str(v) for k, v in mapping.items() if k and v}
    if not lowered:
        yield from chunks
        return
    pattern = re.compile(
        r"\b(" + "|".join(re.escape(k) for k in sorted(lowered, key=len, reverse=True)) + r")\b",
        re.IGNORECASE | re.UNICODE,
    )

    def fix(text: str) -> str:
        return pattern.sub(lambda m: lowered[m.group(0).casefold()], text)

    # Live emotion-aware TTS receives sentence-sized chunks from clean_stream.
    # Preserve those boundaries so direction updates can be applied only between
    # sentences; the ordinary path retains cross-chunk word repair.
    if preserve_chunks:
        for chunk in chunks:
            yield fix(str(chunk or ""))
        return

    pending = ""
    for chunk in chunks:
        pending += chunk
        tail = _TAIL_WORD.search(pending)
        cut = tail.start() if tail else len(pending)
        ready, pending = pending[:cut], pending[cut:]
        if ready:
            yield fix(ready)
    if pending:
        yield fix(pending)
