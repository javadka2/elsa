"""Narrow host-facing contract for a future ALEXA integration."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, Sequence

from .engine import EmotionEngine
from .models import (
    EmotionAssessment,
    EmotionSnapshot,
    EmotionalMemoryEntry,
    PersonalityProfile,
)
from .prompting import build_response_context


class EmotionAppraiser(Protocol):
    """Model adapter that jointly evaluates message, mood, personality and history."""

    def assess(
        self,
        message: str,
        *,
        current_state: EmotionSnapshot,
        personality: PersonalityProfile,
        emotional_memories: Sequence[EmotionalMemoryEntry] = (),
        conversation_context: Sequence[str] = (),
    ) -> EmotionAssessment:
        """Return model-selected changes; an empty changes map means no effect."""
        ...


class EmotionAdapter:
    """Optional bridge; it does not import or modify the ALEXA runtime."""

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

        current = self.engine.snapshot(now=now)
        assessment = self.appraiser.assess(
            message,
            current_state=current,
            personality=self.engine.personality,
            emotional_memories=self.engine.memories,
            conversation_context=conversation_context,
        )
        if not isinstance(assessment, EmotionAssessment):
            raise TypeError("EmotionAppraiser.assess() must return EmotionAssessment")
        return self.engine.observe(assessment, now=now)

    def response_context(self, *, now: datetime | None = None) -> str:
        return build_response_context(self.engine.snapshot(now=now))
