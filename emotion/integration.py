"""Narrow host-facing interface; no ALEXA core imports are required."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, Sequence

from .engine import EmotionEngine
from .models import EmotionAssessment, EmotionSnapshot
from .prompting import build_response_context


class EmotionAppraiser(Protocol):
    """Adapter contract for an LLM or other semantic message evaluator."""

    def assess(
        self,
        message: str,
        *,
        conversation_context: Sequence[str] = (),
    ) -> EmotionAssessment:
        """Return bounded affect signals for one user message."""
        ...


class EmotionAdapter:
    """Optional bridge between a host conversation loop and the engine.

    The host supplies an appraiser implementation. No model provider, network
    client, database, UI, voice component, or application singleton is created
    inside this package.
    """

    def __init__(self, engine: EmotionEngine, appraiser: EmotionAppraiser) -> None:
        self.engine = engine
        self.appraiser = appraiser

    def process_user_message(
        self,
        message: str,
        *,
        conversation_context: Sequence[str] = (),
        now: datetime | None = None,
    ) -> EmotionSnapshot:
        if not isinstance(message, str) or not message.strip():
            raise ValueError("message must be a non-empty string")
        assessment = self.appraiser.assess(
            message,
            conversation_context=conversation_context,
        )
        if not isinstance(assessment, EmotionAssessment):
            raise TypeError("EmotionAppraiser.assess() must return EmotionAssessment")
        return self.engine.observe(assessment, now=now)

    def response_context(self, *, now: datetime | None = None) -> str:
        """Return prompt guidance for the host's next response generation."""

        return build_response_context(self.engine.snapshot(now=now))
