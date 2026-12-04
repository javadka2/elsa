from __future__ import annotations

from dataclasses import dataclass


@dataclass
class TurnResult:
    response: str
    streamed: bool  # True when the text was already delivered chunk by chunk


async def run_turn(elsa, user_input: str, *, on_chunk=None) -> TurnResult:
    """One full interaction, shared by the terminal loop and the UI bridge.

    The reply streams to ``on_chunk`` (terminal or HUD). When voice is rebuilt,
    this is the single place that has to feed the speech stream.
    """
    streamed = False

    def _on_chunk(chunk: str) -> None:
        nonlocal streamed
        if not chunk:
            return
        streamed = True
        if on_chunk is not None:
            on_chunk(chunk)

    response = await elsa.process(user_input, on_chunk=_on_chunk)
    return TurnResult(response=response, streamed=streamed)
