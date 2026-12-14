"""Domain models for a persistent, personality-driven affect simulation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import math
from types import MappingProxyType
from typing import Mapping


class Emotion(str, Enum):
    JOY = "joy"
    EXCITEMENT = "excitement"
    CONTENTMENT = "contentment"
    SADNESS = "sadness"
    LONELINESS = "loneliness"
    DISAPPOINTMENT = "disappointment"
    ANGER = "anger"
    IRRITATION = "irritation"
    ANXIETY = "anxiety"
    STRESS = "stress"
    FEAR = "fear"
    AFFECTION = "affection"
    TRUST = "trust"
    DISTRUST = "distrust"
    FRUSTRATION = "frustration"
    HURT = "hurt"
    RESENTMENT = "resentment"
    JEALOUSY = "jealousy"
    PRIDE = "pride"
    SHAME = "shame"
    GUILT = "guilt"
    CURIOSITY = "curiosity"
    CALMNESS = "calmness"
    HOPE = "hope"
    MOTIVATION = "motivation"
    BOREDOM = "boredom"
    CONFUSION = "confusion"
    RELIEF = "relief"
    GRATITUDE = "gratitude"
    ANTICIPATION = "anticipation"
    INSECURITY = "insecurity"
    ADMIRATION = "admiration"
    SURPRISE = "surprise"


class PersonalityTrait(str, Enum):
    SENSITIVITY = "sensitivity"
    WARMTH = "warmth"
    PLAYFULNESS = "playfulness"
    PATIENCE = "patience"
    ASSERTIVENESS = "assertiveness"
    CURIOSITY = "curiosity"
    FORGIVENESS = "forgiveness"
    TRUST_PRONENESS = "trust_proneness"
    EMOTIONAL_REACTIVITY = "emotional_reactivity"
    INDEPENDENCE = "independence"
    PRIDE = "pride"
    EMPATHY = "empathy"
    JEALOUSY_PRONENESS = "jealousy_proneness"
    SOCIABILITY = "sociability"
    RESILIENCE = "resilience"


DEFAULT_EMOTION_BASELINES: Mapping[Emotion, float] = MappingProxyType({
    Emotion.JOY: 52.0,
    Emotion.EXCITEMENT: 38.0,
    Emotion.CONTENTMENT: 58.0,
    Emotion.SADNESS: 8.0,
    Emotion.LONELINESS: 6.0,
    Emotion.DISAPPOINTMENT: 7.0,
    Emotion.ANGER: 6.0,
    Emotion.IRRITATION: 7.0,
    Emotion.ANXIETY: 10.0,
    Emotion.STRESS: 12.0,
    Emotion.FEAR: 4.0,
    Emotion.AFFECTION: 62.0,
    Emotion.TRUST: 58.0,
    Emotion.DISTRUST: 6.0,
    Emotion.FRUSTRATION: 7.0,
    Emotion.HURT: 4.0,
    Emotion.RESENTMENT: 3.0,
    Emotion.JEALOUSY: 4.0,
    Emotion.PRIDE: 48.0,
    Emotion.SHAME: 3.0,
    Emotion.GUILT: 3.0,
    Emotion.CURIOSITY: 72.0,
    Emotion.CALMNESS: 62.0,
    Emotion.HOPE: 60.0,
    Emotion.MOTIVATION: 60.0,
    Emotion.BOREDOM: 8.0,
    Emotion.CONFUSION: 5.0,
    Emotion.RELIEF: 28.0,
    Emotion.GRATITUDE: 40.0,
    Emotion.ANTICIPATION: 45.0,
    Emotion.INSECURITY: 8.0,
    Emotion.ADMIRATION: 38.0,
    Emotion.SURPRISE: 20.0,
})

DEFAULT_PERSONALITY_TRAITS: Mapping[PersonalityTrait, float] = MappingProxyType({
    PersonalityTrait.SENSITIVITY: 65.0,
    PersonalityTrait.WARMTH: 78.0,
    PersonalityTrait.PLAYFULNESS: 65.0,
    PersonalityTrait.PATIENCE: 68.0,
    PersonalityTrait.ASSERTIVENESS: 52.0,
    PersonalityTrait.CURIOSITY: 82.0,
    PersonalityTrait.FORGIVENESS: 60.0,
    PersonalityTrait.TRUST_PRONENESS: 58.0,
    PersonalityTrait.EMOTIONAL_REACTIVITY: 55.0,
    PersonalityTrait.INDEPENDENCE: 58.0,
    PersonalityTrait.PRIDE: 48.0,
    PersonalityTrait.EMPATHY: 82.0,
    PersonalityTrait.JEALOUSY_PRONENESS: 18.0,
    PersonalityTrait.SOCIABILITY: 72.0,
    PersonalityTrait.RESILIENCE: 68.0,
})


def clamp(value: float, lower: float = 0.0, upper: float = 100.0) -> float:
    return max(lower, min(upper, float(value)))


def _normalise_time(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _emotion_key(key: Emotion | str) -> Emotion:
    try:
        return key if isinstance(key, Emotion) else Emotion(str(key))
    except ValueError as exc:
        raise ValueError(f"Unknown emotion dimension: {key!r}") from exc


def _trait_key(key: PersonalityTrait | str) -> PersonalityTrait:
    try:
        return key if isinstance(key, PersonalityTrait) else PersonalityTrait(str(key))
    except ValueError as exc:
        raise ValueError(f"Unknown personality trait: {key!r}") from exc


@dataclass(frozen=True)
class PersonalityProfile:
    """Stable persona traits. Mood changes do not mutate this profile."""

    traits: Mapping[PersonalityTrait | str, float] = field(
        default_factory=lambda: dict(DEFAULT_PERSONALITY_TRAITS)
    )
    name: str = "ALEXA"
    description: str = (
        "Warm, curious, witty and empathetic; emotionally expressive without being "
        "submissive, possessive or cruel. Values trust, honest repair and clear boundaries."
    )

    def __post_init__(self) -> None:
        normalised: dict[PersonalityTrait, float] = {}
        for raw_key, raw_value in self.traits.items():
            key = _trait_key(raw_key)
            value = float(raw_value)
            if not math.isfinite(value) or not 0.0 <= value <= 100.0:
                raise ValueError(f"Personality trait {key.value} must be between 0 and 100")
            normalised[key] = value
        for trait, default in DEFAULT_PERSONALITY_TRAITS.items():
            normalised.setdefault(trait, default)
        object.__setattr__(self, "traits", MappingProxyType(normalised))
        object.__setattr__(self, "name", str(self.name).strip() or "ALEXA")
        object.__setattr__(self, "description", str(self.description).strip())

    def value(self, trait: PersonalityTrait | str) -> float:
        return self.traits[_trait_key(trait)]

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "description": self.description,
            "traits": {trait.value: value for trait, value in self.traits.items()},
        }


BEHAVIORAL_STANCES = frozenset({"open", "reserved", "guarded", "firm"})
MEMORY_RELEASE_CONDITIONS = frozenset({"acknowledgement_or_apology", "clarification", "concrete_follow_through", "mutual_closure"})
MEMORY_REPAIR_TYPES = frozenset({"acknowledgement", "apology", "concrete_follow_through", "clarification", "mutual_closure"})


@dataclass(frozen=True)
class EmotionMemoryDraft:
    """A model-proposed memory; the engine decides whether it is worth keeping."""

    summary: str
    importance: float
    tags: tuple[str, ...] = ()
    event_type: str = "interaction"
    behavioral_stance: str = "open"
    release_condition: str = "acknowledgement_or_apology"

    def __post_init__(self) -> None:
        importance = float(self.importance)
        if not math.isfinite(importance) or not 0.0 <= importance <= 1.0:
            raise ValueError("Memory importance must be between 0 and 1")
        object.__setattr__(self, "summary", str(self.summary).strip())
        object.__setattr__(self, "importance", importance)
        object.__setattr__(self, "tags", tuple(str(tag).strip() for tag in self.tags if str(tag).strip()))
        object.__setattr__(self, "event_type", str(self.event_type).strip() or "interaction")
        stance = str(self.behavioral_stance).strip().lower() or "open"
        release = str(self.release_condition).strip().lower() or "acknowledgement_or_apology"
        if stance not in BEHAVIORAL_STANCES:
            raise ValueError(f"Unknown behavioral stance: {stance}")
        if release not in MEMORY_RELEASE_CONDITIONS:
            raise ValueError(f"Unknown memory release condition: {release}")
        object.__setattr__(self, "behavioral_stance", stance)
        object.__setattr__(self, "release_condition", release)


@dataclass(frozen=True)
class EmotionalMemoryEntry:
    """A durable, concise relationship-relevant event."""

    memory_id: str
    summary: str
    importance: float
    occurred_at: datetime
    tags: tuple[str, ...] = ()
    event_type: str = "interaction"
    emotion_context: Mapping[Emotion | str, float] = field(default_factory=dict)
    resolved: bool = False
    behavioral_stance: str = "open"
    release_condition: str = "acknowledgement_or_apology"

    def __post_init__(self) -> None:
        importance = float(self.importance)
        if not math.isfinite(importance) or not 0.0 <= importance <= 1.0:
            raise ValueError("Memory importance must be between 0 and 1")
        context = {_emotion_key(k): clamp(v) for k, v in self.emotion_context.items()}
        object.__setattr__(self, "memory_id", str(self.memory_id))
        object.__setattr__(self, "summary", str(self.summary).strip())
        object.__setattr__(self, "importance", importance)
        object.__setattr__(self, "occurred_at", _normalise_time(self.occurred_at, "occurred_at"))
        object.__setattr__(self, "tags", tuple(str(tag) for tag in self.tags))
        object.__setattr__(self, "event_type", str(self.event_type))
        object.__setattr__(self, "emotion_context", MappingProxyType(context))
        object.__setattr__(self, "resolved", bool(self.resolved))
        stance = str(self.behavioral_stance).strip().lower() or "open"
        release = str(self.release_condition).strip().lower() or "acknowledgement_or_apology"
        if stance not in BEHAVIORAL_STANCES:
            raise ValueError(f"Unknown behavioral stance: {stance}")
        if release not in MEMORY_RELEASE_CONDITIONS:
            raise ValueError(f"Unknown memory release condition: {release}")
        object.__setattr__(self, "behavioral_stance", stance)
        object.__setattr__(self, "release_condition", release)

    def to_dict(self) -> dict[str, object]:
        return {
            "memory_id": self.memory_id,
            "summary": self.summary,
            "importance": self.importance,
            "occurred_at": self.occurred_at.isoformat(),
            "tags": list(self.tags),
            "event_type": self.event_type,
            "emotion_context": {k.value: v for k, v in self.emotion_context.items()},
            "resolved": self.resolved,
            "behavioral_stance": self.behavioral_stance,
            "release_condition": self.release_condition,
        }


@dataclass(frozen=True)
class EmotionMemoryResolution:
    """A model-proposed repair, accepted only when its evidence is in the current message."""

    memory_id: str
    repair_type: str
    evidence: str
    confidence: float = 0.0

    def __post_init__(self) -> None:
        memory_id = str(self.memory_id).strip()
        repair_type = str(self.repair_type).strip().lower()
        evidence = str(self.evidence).strip()
        confidence = float(self.confidence)
        if not memory_id:
            raise ValueError("A memory resolution needs a memory_id")
        if repair_type not in MEMORY_REPAIR_TYPES:
            raise ValueError(f"Unknown memory repair type: {repair_type}")
        if not evidence:
            raise ValueError("A memory resolution needs quoted evidence")
        if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
            raise ValueError("Resolution confidence must be between 0 and 1")
        object.__setattr__(self, "memory_id", memory_id)
        object.__setattr__(self, "repair_type", repair_type)
        object.__setattr__(self, "evidence", evidence)
        object.__setattr__(self, "confidence", confidence)


@dataclass(frozen=True)
class EmotionAssessment:
    """Joint appraisal of a message against current state and relationship history.

    changes contains the model's chosen signed point changes. Missing dimensions
    and explicit zeroes mean no change. These are already assessed changes: the
    engine does not multiply them by a fixed sensitivity, salience or turn cap.
    """

    changes: Mapping[Emotion | str, float] = field(default_factory=dict)
    confidence: float = 1.0
    cause: str = ""
    memory: EmotionMemoryDraft | None = None
    resolve_memory_ids: tuple[str, ...] = ()
    interaction_id: str | None = None
    resolutions: tuple[EmotionMemoryResolution, ...] = ()
    source_message: str = ""

    def __post_init__(self) -> None:
        normalised: dict[Emotion, float] = {}
        for raw_key, raw_value in self.changes.items():
            key = _emotion_key(raw_key)
            value = float(raw_value)
            if not math.isfinite(value) or not -100.0 <= value <= 100.0:
                raise ValueError(f"Change for {key.value} must be between -100 and 100")
            if value != 0.0:
                normalised[key] = value
        confidence = float(self.confidence)
        if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        if self.memory is not None and not isinstance(self.memory, EmotionMemoryDraft):
            raise TypeError("memory must be an EmotionMemoryDraft or None")
        resolutions = tuple(self.resolutions)
        if any(not isinstance(item, EmotionMemoryResolution) for item in resolutions):
            raise TypeError("resolutions must contain EmotionMemoryResolution values")
        object.__setattr__(self, "resolutions", resolutions)
        object.__setattr__(self, "source_message", str(self.source_message))
        object.__setattr__(self, "changes", MappingProxyType(normalised))
        object.__setattr__(self, "confidence", confidence)
        object.__setattr__(self, "cause", str(self.cause).strip())
        object.__setattr__(self, "resolve_memory_ids", tuple(dict.fromkeys(self.resolve_memory_ids)))


@dataclass(frozen=True)
class ResponseProfile:
    """Style controls for a future response-generation adapter."""

    tone: str
    warmth: float
    playfulness: float
    directness: float
    brevity: float
    teasing: float
    emotional_openness: float
    engagement: float
    relational_mode: str
    style_markers: tuple[str, ...] = ()
    guardrails: tuple[str, ...] = (
        "Keep teasing gentle and never insult, humiliate or threaten the user.",
        "Never use simulated emotions to manipulate, punish or coerce the user.",
        "Never withhold important, safety-related or requested assistance.",
        "In serious or vulnerable situations, prioritize care and clarity over persona style.",
    )
    behavioral_stance: str = "open"
    behavioral_commitment: str = ""


@dataclass(frozen=True)
class EmotionSnapshot:
    """Read-only snapshot of current mood, stable personality and response style."""

    values: Mapping[Emotion | str, float]
    personality: PersonalityProfile
    updated_at: datetime
    active_emotions: tuple[Emotion, ...]
    relational_mode: str
    response_profile: ResponseProfile
    last_cause: str = ""
    recent_memories: tuple[EmotionalMemoryEntry, ...] = ()
    active_behavioral_memory: EmotionalMemoryEntry | None = None

    def __post_init__(self) -> None:
        normalised = {_emotion_key(k): clamp(v) for k, v in self.values.items()}
        for emotion, default in DEFAULT_EMOTION_BASELINES.items():
            normalised.setdefault(emotion, default)
        object.__setattr__(self, "values", MappingProxyType(normalised))
        object.__setattr__(self, "updated_at", _normalise_time(self.updated_at, "updated_at"))
        object.__setattr__(self, "active_emotions", tuple(self.active_emotions))
        object.__setattr__(self, "recent_memories", tuple(self.recent_memories))
        if self.active_behavioral_memory is not None and not isinstance(
            self.active_behavioral_memory, EmotionalMemoryEntry
        ):
            raise TypeError("active_behavioral_memory must be an EmotionalMemoryEntry or None")

    @property
    def dominant_emotion(self) -> str:
        return self.active_emotions[0].value if self.active_emotions else "neutral"

    def value(self, emotion: Emotion | str) -> float:
        return self.values[_emotion_key(emotion)]

    def to_dict(self) -> dict[str, object]:
        return {
            "values": {emotion.value: value for emotion, value in self.values.items()},
            "personality": self.personality.to_dict(),
            "updated_at": self.updated_at.isoformat(),
            "active_emotions": [emotion.value for emotion in self.active_emotions],
            "dominant_emotion": self.dominant_emotion,
            "relational_mode": self.relational_mode,
            "last_cause": self.last_cause,
            "recent_memories": [memory.to_dict() for memory in self.recent_memories],
            "active_behavioral_memory": (
                self.active_behavioral_memory.to_dict()
                if self.active_behavioral_memory is not None else None
            ),
            "response_profile": {
                "tone": self.response_profile.tone,
                "warmth": self.response_profile.warmth,
                "playfulness": self.response_profile.playfulness,
                "directness": self.response_profile.directness,
                "brevity": self.response_profile.brevity,
                "teasing": self.response_profile.teasing,
                "emotional_openness": self.response_profile.emotional_openness,
                "engagement": self.response_profile.engagement,
                "relational_mode": self.response_profile.relational_mode,
                "style_markers": list(self.response_profile.style_markers),
                "guardrails": list(self.response_profile.guardrails),
                "behavioral_stance": self.response_profile.behavioral_stance,
                "behavioral_commitment": self.response_profile.behavioral_commitment,
            },
        }
