"""Typed data contracts for the Emotion Engine.

Emotion values are simulated affect signals, not claims of human consciousness.
Each dimension is independent and uses a bounded 0..100 scale.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import math
from types import MappingProxyType
from typing import Mapping


class Emotion(str, Enum):
    JOY = "joy"
    SADNESS = "sadness"
    ANGER = "anger"
    ANXIETY = "anxiety"
    STRESS = "stress"
    AFFECTION = "affection"
    TRUST = "trust"
    FRUSTRATION = "frustration"
    HURT = "hurt"
    RESENTMENT = "resentment"
    CURIOSITY = "curiosity"
    CALMNESS = "calmness"


BASELINE_VALUES: Mapping[Emotion, float] = MappingProxyType(
    {
        Emotion.JOY: 50.0,
        Emotion.SADNESS: 12.0,
        Emotion.ANGER: 8.0,
        Emotion.ANXIETY: 15.0,
        Emotion.STRESS: 15.0,
        Emotion.AFFECTION: 50.0,
        Emotion.TRUST: 50.0,
        Emotion.FRUSTRATION: 10.0,
        Emotion.HURT: 5.0,
        Emotion.RESENTMENT: 5.0,
        Emotion.CURIOSITY: 50.0,
        Emotion.CALMNESS: 55.0,
    }
)


def clamp(value: float, lower: float = 0.0, upper: float = 100.0) -> float:
    """Clamp a numeric value to a closed interval."""

    return max(lower, min(upper, float(value)))


def _aware_datetime(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _normalise_emotion_key(key: Emotion | str) -> Emotion:
    try:
        return key if isinstance(key, Emotion) else Emotion(str(key))
    except ValueError as exc:
        raise ValueError(f"Unknown emotion dimension: {key!r}") from exc


@dataclass(frozen=True)
class EmotionAssessment:
    """Semantic appraisal of one interaction, supplied by the host model.

    signals maps emotion dimensions to signed values in [-1, 1]. Positive
    values raise that dimension; negative values lower it. The model that
    understands the message should produce these signals. The engine itself
    remains deterministic and does not pretend to understand raw language.
    """

    signals: Mapping[Emotion | str, float] = field(default_factory=dict)
    confidence: float = 0.8
    salience: float = 0.75
    repair_quality: float = 0.0
    cause: str = ""
    interaction_id: str | None = None

    def __post_init__(self) -> None:
        normalised: dict[Emotion, float] = {}
        for raw_key, raw_value in self.signals.items():
            key = _normalise_emotion_key(raw_key)
            value = float(raw_value)
            if not math.isfinite(value) or not -1.0 <= value <= 1.0:
                raise ValueError(f"Signal for {key.value} must be between -1 and 1")
            normalised[key] = value

        for name in ("confidence", "salience", "repair_quality"):
            value = float(getattr(self, name))
            if not math.isfinite(value) or not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be between 0 and 1")
            object.__setattr__(self, name, value)

        object.__setattr__(self, "signals", MappingProxyType(normalised))
        object.__setattr__(self, "cause", str(self.cause).strip())


@dataclass(frozen=True)
class ResponseProfile:
    """Style controls consumed by a future ALEXA response-generation adapter."""

    tone: str
    warmth: float
    playfulness: float
    directness: float
    brevity: float
    teasing: float
    relational_mode: str
    guardrails: tuple[str, ...] = (
        "Keep teasing gentle and clearly affectionate; never insult or humiliate.",
        "Never use emotional tone to manipulate, threaten, or punish the user.",
        "Never withhold important, safety-related, or requested assistance.",
        "When the topic is serious or the user is vulnerable, prioritize care over banter.",
    )


@dataclass(frozen=True)
class EmotionSnapshot:
    """Read-only view of the current emotional simulation state."""

    values: Mapping[Emotion, float]
    updated_at: datetime
    dominant_emotion: str
    relational_mode: str
    response_profile: ResponseProfile
    last_cause: str = ""

    def __post_init__(self) -> None:
        normalised = {
            _normalise_emotion_key(key): clamp(value)
            for key, value in self.values.items()
        }
        object.__setattr__(self, "values", MappingProxyType(normalised))
        object.__setattr__(self, "updated_at", _aware_datetime(self.updated_at, "updated_at"))

    def value(self, emotion: Emotion | str) -> float:
        return self.values[_normalise_emotion_key(emotion)]

    def to_dict(self) -> dict[str, object]:
        return {
            "values": {emotion.value: value for emotion, value in self.values.items()},
            "updated_at": self.updated_at.isoformat(),
            "dominant_emotion": self.dominant_emotion,
            "relational_mode": self.relational_mode,
            "last_cause": self.last_cause,
            "response_profile": {
                "tone": self.response_profile.tone,
                "warmth": self.response_profile.warmth,
                "playfulness": self.response_profile.playfulness,
                "directness": self.response_profile.directness,
                "brevity": self.response_profile.brevity,
                "teasing": self.response_profile.teasing,
                "relational_mode": self.response_profile.relational_mode,
                "guardrails": list(self.response_profile.guardrails),
            },
        }
