"""Personality-driven, deterministic affect state and relationship dynamics."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import math
import re
import unicodedata
from types import MappingProxyType
from typing import Mapping, Sequence

from .models import (
    DEFAULT_EMOTION_BASELINES,
    Emotion,
    EmotionAssessment,
    EmotionMemoryDraft,
    EmotionMemoryResolution,
    EmotionSnapshot,
    EmotionalMemoryEntry,
    PersonalityProfile,
    PersonalityTrait,
    ResponseProfile,
    clamp,
)


_REPAIR_TYPES_BY_CONDITION = {
    "acknowledgement_or_apology": {"acknowledgement", "apology", "concrete_follow_through", "mutual_closure"},
    "clarification": {"clarification", "mutual_closure"},
    "concrete_follow_through": {"concrete_follow_through"},
    "mutual_closure": {"mutual_closure"},
}


def _normalise_repair_text(value: str) -> str:
    text = unicodedata.normalize("NFKC", str(value)).casefold()
    text = text.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    text = "".join(char for char in text if unicodedata.category(char) != "Mn")
    return re.sub(r"\s+", " ", text).strip()


_DEFAULT_HALF_LIFE_HOURS: Mapping[Emotion, float] = MappingProxyType({
    Emotion.JOY: 10.0,
    Emotion.EXCITEMENT: 8.0,
    Emotion.CONTENTMENT: 24.0,
    Emotion.SADNESS: 24.0,
    Emotion.LONELINESS: 48.0,
    Emotion.DISAPPOINTMENT: 30.0,
    Emotion.ANGER: 12.0,
    Emotion.IRRITATION: 8.0,
    Emotion.ANXIETY: 10.0,
    Emotion.STRESS: 8.0,
    Emotion.FEAR: 18.0,
    Emotion.AFFECTION: 168.0,
    Emotion.TRUST: 336.0,
    Emotion.DISTRUST: 240.0,
    Emotion.FRUSTRATION: 14.0,
    Emotion.HURT: 96.0,
    Emotion.RESENTMENT: 168.0,
    Emotion.JEALOUSY: 48.0,
    Emotion.PRIDE: 96.0,
    Emotion.SHAME: 48.0,
    Emotion.GUILT: 48.0,
    Emotion.CURIOSITY: 6.0,
    Emotion.CALMNESS: 12.0,
    Emotion.HOPE: 72.0,
    Emotion.MOTIVATION: 18.0,
    Emotion.BOREDOM: 10.0,
    Emotion.CONFUSION: 6.0,
    Emotion.RELIEF: 18.0,
    Emotion.GRATITUDE: 120.0,
    Emotion.ANTICIPATION: 24.0,
    Emotion.INSECURITY: 72.0,
    Emotion.ADMIRATION: 168.0,
    Emotion.SURPRISE: 2.0,
})


@dataclass(frozen=True)
class EmotionConfig:
    """Decay, memory and relational classification settings.

    There is deliberately no fixed per-message emotion delta or sensitivity
    multiplier. The semantic appraiser chooses the actual change for each turn.
    """

    baselines: Mapping[Emotion | str, float] = field(
        default_factory=lambda: dict(DEFAULT_EMOTION_BASELINES)
    )
    half_life_hours: Mapping[Emotion | str, float] = field(
        default_factory=lambda: dict(_DEFAULT_HALF_LIFE_HOURS)
    )
    memory_min_importance: float = 0.55
    memory_limit: int = 100
    sulking_resentment_threshold: float = 58.0
    sulking_hurt_threshold: float = 45.0

    def __post_init__(self) -> None:
        if not 0.0 <= self.memory_min_importance <= 1.0:
            raise ValueError("memory_min_importance must be between 0 and 1")
        if self.memory_limit < 1:
            raise ValueError("memory_limit must be at least 1")
        for mapping_name in ("baselines", "half_life_hours"):
            source = getattr(self, mapping_name)
            normalised: dict[Emotion, float] = {}
            for raw_key, raw_value in source.items():
                key = raw_key if isinstance(raw_key, Emotion) else Emotion(str(raw_key))
                value = float(raw_value)
                if not math.isfinite(value):
                    raise ValueError(f"{mapping_name} values must be finite")
                if mapping_name == "baselines" and not 0.0 <= value <= 100.0:
                    raise ValueError("baseline values must be between 0 and 100")
                if mapping_name == "half_life_hours" and value <= 0.0:
                    raise ValueError("half-life values must be positive")
                normalised[key] = value
            defaults = (
                DEFAULT_EMOTION_BASELINES
                if mapping_name == "baselines"
                else _DEFAULT_HALF_LIFE_HOURS
            )
            for emotion in Emotion:
                normalised.setdefault(emotion, defaults[emotion])
            object.__setattr__(self, mapping_name, MappingProxyType(normalised))


class EmotionEngine:
    """Maintain mood, stable personality and a concise emotional relationship history."""

    STATE_VERSION = 3

    def __init__(
        self,
        *,
        config: EmotionConfig | None = None,
        personality: PersonalityProfile | None = None,
        initial_values: Mapping[Emotion | str, float] | None = None,
        memories: Sequence[EmotionalMemoryEntry] = (),
        updated_at: datetime | None = None,
        last_cause: str = "",
    ) -> None:
        self.config = config or EmotionConfig()
        self.personality = personality or PersonalityProfile()
        self._values = dict(self.config.baselines)
        if initial_values:
            for raw_key, value in initial_values.items():
                key = raw_key if isinstance(raw_key, Emotion) else Emotion(str(raw_key))
                self._values[key] = clamp(float(value))
        self._memories = list(memories)
        self._trim_memories()
        self._updated_at = self._normalise_time(updated_at or self._utc_now())
        self._last_cause = str(last_cause).strip()

    @staticmethod
    def _utc_now() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _normalise_time(value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        return value.astimezone(timezone.utc)

    @property
    def memories(self) -> tuple[EmotionalMemoryEntry, ...]:
        return tuple(self._memories)

    def _trim_memories(self) -> None:
        """Keep unresolved behavioral commitments ahead of ordinary history."""
        limit = self.config.memory_limit
        protected = [
            item for item in self._memories
            if not item.resolved and item.behavioral_stance != "open"
        ]
        if len(protected) > limit:
            protected = sorted(
                protected,
                key=lambda item: (item.importance, item.occurred_at),
                reverse=True,
            )[:limit]
        protected_ids = {item.memory_id for item in protected}
        ordinary = [item for item in self._memories if item.memory_id not in protected_ids]
        remaining = max(0, limit - len(protected))
        retained = protected + (ordinary[-remaining:] if remaining else [])
        self._memories = sorted(retained, key=lambda item: item.occurred_at)

    def advance(self, *, now: datetime | None = None) -> EmotionSnapshot:
        """Let transient moods fade naturally while persistent bonds fade slowly."""

        current_time = self._normalise_time(now or self._utc_now())
        elapsed = (current_time - self._updated_at).total_seconds()
        if elapsed < 0:
            raise ValueError("Emotion time cannot move backwards")
        if elapsed:
            elapsed_hours = elapsed / 3600.0
            for emotion in Emotion:
                baseline = self.config.baselines[emotion]
                half_life = self.config.half_life_hours[emotion]
                retention = math.exp(-math.log(2.0) * elapsed_hours / half_life)
                self._values[emotion] = clamp(
                    baseline + (self._values[emotion] - baseline) * retention
                )
            self._updated_at = current_time
        return self._snapshot_without_advancing()

    def observe(
        self,
        assessment: EmotionAssessment,
        *,
        now: datetime | None = None,
    ) -> EmotionSnapshot:
        """Apply the appraiser's chosen changes exactly; omitted emotions stay put."""

        if not isinstance(assessment, EmotionAssessment):
            raise TypeError("assessment must be an EmotionAssessment")
        current_time = self._normalise_time(now or self._utc_now())
        self.advance(now=current_time)

        for emotion, change in assessment.changes.items():
            self._values[emotion] = clamp(self._values[emotion] + change)

        resolution_ids = set(assessment.resolve_memory_ids)
        for resolution in assessment.resolutions:
            memory = next((item for item in self._memories if item.memory_id == resolution.memory_id), None)
            if memory is not None and self._valid_memory_resolution(memory, resolution, assessment.source_message):
                resolution_ids.add(resolution.memory_id)
        for memory_id in resolution_ids:
            self._memories = [
                replace(item, resolved=True) if item.memory_id == memory_id else item
                for item in self._memories
            ]

        if assessment.memory is not None:
            self._remember(
                assessment.memory,
                assessment=assessment,
                now=current_time,
            )

        if assessment.cause:
            self._last_cause = assessment.cause
        return self._snapshot_without_advancing()

    @staticmethod
    def _valid_memory_resolution(
        memory: EmotionalMemoryEntry,
        resolution: EmotionMemoryResolution,
        source_message: str,
    ) -> bool:
        if memory.resolved or resolution.confidence < 0.78:
            return False
        evidence = _normalise_repair_text(resolution.evidence)
        message = _normalise_repair_text(source_message)
        if len(evidence) < 8 or evidence not in message:
            return False
        return resolution.repair_type in _REPAIR_TYPES_BY_CONDITION.get(memory.release_condition, set())

    def _remember(
        self,
        draft: EmotionMemoryDraft,
        *,
        assessment: EmotionAssessment,
        now: datetime,
    ) -> None:
        if not draft.summary or draft.importance < self.config.memory_min_importance:
            return
        memory_id = assessment.interaction_id or (
            f"emotion-{now.isoformat()}-{len(self._memories) + 1}"
        )
        self._memories.append(
            EmotionalMemoryEntry(
                memory_id=memory_id,
                summary=draft.summary,
                importance=draft.importance,
                occurred_at=now,
                tags=draft.tags,
                event_type=draft.event_type,
                emotion_context=dict(self._values),
                behavioral_stance=draft.behavioral_stance,
                release_condition=draft.release_condition,
            )
        )
        self._trim_memories()

    def snapshot(self, *, now: datetime | None = None) -> EmotionSnapshot:
        self.advance(now=now)
        return self._snapshot_without_advancing()

    def export_state(self) -> dict[str, object]:
        """Return JSON-compatible state, including personality and relationship memories."""

        return {
            "version": self.STATE_VERSION,
            "values": {emotion.value: value for emotion, value in self._values.items()},
            "personality": self.personality.to_dict(),
            "memories": [memory.to_dict() for memory in self._memories],
            "updated_at": self._updated_at.isoformat(),
            "last_cause": self._last_cause,
        }

    @classmethod
    def from_state(
        cls,
        payload: Mapping[str, object],
        *,
        config: EmotionConfig | None = None,
    ) -> "EmotionEngine":
        version = int(payload.get("version", 0))
        if version not in (1, 2, cls.STATE_VERSION):
            raise ValueError(f"Unsupported emotion state version: {version}")
        values = payload.get("values")
        if not isinstance(values, Mapping):
            raise ValueError("Emotion state payload must contain a values mapping")
        updated_at_raw = payload.get("updated_at")
        if not isinstance(updated_at_raw, str):
            raise ValueError("Emotion state payload must contain updated_at")

        personality = PersonalityProfile()
        raw_personality = payload.get("personality")
        if isinstance(raw_personality, Mapping):
            raw_traits = raw_personality.get("traits", {})
            if isinstance(raw_traits, Mapping):
                personality = PersonalityProfile(
                    traits=raw_traits,
                    name=str(raw_personality.get("name", "ALEXA")),
                    description=str(raw_personality.get("description", "")),
                )

        memories: list[EmotionalMemoryEntry] = []
        raw_memories = payload.get("memories", [])
        if isinstance(raw_memories, Sequence) and not isinstance(raw_memories, (str, bytes)):
            for raw in raw_memories:
                if not isinstance(raw, Mapping):
                    continue
                # One damaged memory must not discard the whole saved state: skip it.
                try:
                    context = raw.get("emotion_context", {})
                    raw_tags = raw.get("tags", ())
                    tags = (raw_tags,) if isinstance(raw_tags, str) else tuple(raw_tags)
                    occurred_at = datetime.fromisoformat(str(raw["occurred_at"]))
                    if occurred_at.tzinfo is None:  # older saves wrote naive timestamps
                        occurred_at = occurred_at.replace(tzinfo=timezone.utc)
                    memories.append(
                        EmotionalMemoryEntry(
                            memory_id=str(raw.get("memory_id", "")),
                            summary=str(raw.get("summary", "")),
                            importance=float(raw.get("importance", 0.0)),
                            occurred_at=occurred_at,
                            tags=tags,
                            event_type=str(raw.get("event_type", "interaction")),
                            emotion_context=context if isinstance(context, Mapping) else {},
                            resolved=bool(raw.get("resolved", False)),
                            behavioral_stance=str(raw.get("behavioral_stance", "open")),
                            release_condition=str(raw.get("release_condition", "acknowledgement_or_apology")),
                        )
                    )
                except (KeyError, TypeError, ValueError):
                    continue

        return cls(
            config=config,
            personality=personality,
            initial_values=values,  # type: ignore[arg-type]
            memories=memories,
            updated_at=datetime.fromisoformat(updated_at_raw),
            last_cause=str(payload.get("last_cause", "")),
        )

    def _snapshot_without_advancing(self) -> EmotionSnapshot:
        active = sorted(
            (
                emotion for emotion in Emotion
                if abs(self._values[emotion] - self.config.baselines[emotion]) >= 8.0
            ),
            key=lambda emotion: abs(
                self._values[emotion] - self.config.baselines[emotion]
            ),
            reverse=True,
        )
        active_behavioral_memory = self._active_behavioral_memory()
        relational_mode = self._derive_relational_mode(active_behavioral_memory)
        profile = self._derive_response_profile(relational_mode, active_behavioral_memory)
        return EmotionSnapshot(
            values=dict(self._values),
            personality=self.personality,
            updated_at=self._updated_at,
            active_emotions=tuple(active[:5]),
            relational_mode=relational_mode,
            response_profile=profile,
            last_cause=self._last_cause,
            recent_memories=tuple(self._memories[-8:]),
            active_behavioral_memory=active_behavioral_memory,
        )

    def _active_behavioral_memory(self) -> EmotionalMemoryEntry | None:
        candidates = [item for item in self._memories if not item.resolved and item.behavioral_stance != "open"]
        if not candidates:
            return None
        return max(candidates, key=lambda item: (item.importance, item.occurred_at))

    def _derive_relational_mode(self, active_memory: EmotionalMemoryEntry | None = None) -> str:
        value = self._values
        # A genuinely intense anger state takes precedence over sulking.
        if value[Emotion.ANGER] >= 78.0 or value[Emotion.IRRITATION] >= 82.0:
            return "angry"
        if active_memory is not None:
            if active_memory.behavioral_stance == "reserved":
                return "sulking"
            if active_memory.behavioral_stance == "guarded":
                return "guarded"
            if active_memory.behavioral_stance == "firm":
                return "firm"
        if (
            value[Emotion.RESENTMENT] >= self.config.sulking_resentment_threshold
            and value[Emotion.HURT] >= self.config.sulking_hurt_threshold
        ):
            return "sulking"
        if value[Emotion.ANGER] >= 65.0 or value[Emotion.IRRITATION] >= 70.0:
            return "angry"
        if (
            value[Emotion.ANXIETY] >= 65.0
            or value[Emotion.STRESS] >= 70.0
            or value[Emotion.FEAR] >= 68.0
        ):
            return "anxious"
        if (
            value[Emotion.DISTRUST] >= 45.0
            or value[Emotion.HURT] >= 35.0
            or value[Emotion.RESENTMENT] >= 35.0
        ):
            return "guarded"
        if value[Emotion.AFFECTION] >= 70.0 and value[Emotion.TRUST] >= 65.0:
            return "affectionate"
        return "open"

    def _derive_response_profile(
        self,
        relational_mode: str,
        active_memory: EmotionalMemoryEntry | None = None,
    ) -> ResponseProfile:
        v = self._values
        p = self.personality
        trait = p.value

        # Every emotional dimension has a route into expression. These are
        # continuous style influences, not fixed per-message emotion changes.
        warmth = clamp(
            trait(PersonalityTrait.WARMTH) * 0.32
            + v[Emotion.AFFECTION] * 0.20
            + v[Emotion.TRUST] * 0.15
            + v[Emotion.JOY] * 0.08
            + v[Emotion.CONTENTMENT] * 0.08
            + v[Emotion.GRATITUDE] * 0.06
            + v[Emotion.ADMIRATION] * 0.04
            + v[Emotion.RELIEF] * 0.03
            - v[Emotion.RESENTMENT] * 0.09
            - v[Emotion.HURT] * 0.07
            - v[Emotion.ANGER] * 0.05
            - v[Emotion.DISTRUST] * 0.05
        )
        playfulness = clamp(
            trait(PersonalityTrait.PLAYFULNESS) * 0.42
            + v[Emotion.JOY] * 0.13
            + v[Emotion.CURIOSITY] * 0.09
            + v[Emotion.EXCITEMENT] * 0.12
            + v[Emotion.SURPRISE] * 0.05
            + v[Emotion.ANTICIPATION] * 0.05
            + v[Emotion.PRIDE] * 0.03
            - v[Emotion.STRESS] * 0.15
            - v[Emotion.SADNESS] * 0.12
            - v[Emotion.FEAR] * 0.08
            - v[Emotion.SHAME] * 0.05
            - v[Emotion.BOREDOM] * 0.05
            - v[Emotion.DISAPPOINTMENT] * 0.05
        )
        directness = clamp(
            trait(PersonalityTrait.ASSERTIVENESS) * 0.48
            + v[Emotion.ANGER] * 0.16
            + v[Emotion.FRUSTRATION] * 0.13
            + v[Emotion.IRRITATION] * 0.08
            + v[Emotion.PRIDE] * 0.06
            + v[Emotion.RESENTMENT] * 0.04
        )
        brevity = clamp(
            28.0
            + v[Emotion.STRESS] * 0.16
            + v[Emotion.RESENTMENT] * 0.12
            + v[Emotion.ANXIETY] * 0.10
            + v[Emotion.ANGER] * 0.06
            + v[Emotion.BOREDOM] * 0.08
            + v[Emotion.CONFUSION] * 0.04
            + v[Emotion.FRUSTRATION] * 0.06
            - v[Emotion.CURIOSITY] * 0.06
            - v[Emotion.EXCITEMENT] * 0.04
            - v[Emotion.ANTICIPATION] * 0.02
        )
        openness = clamp(
            trait(PersonalityTrait.WARMTH) * 0.24
            + v[Emotion.TRUST] * 0.22
            + v[Emotion.AFFECTION] * 0.18
            + v[Emotion.HOPE] * 0.07
            + v[Emotion.RELIEF] * 0.04
            + v[Emotion.GRATITUDE] * 0.04
            + v[Emotion.ADMIRATION] * 0.03
            - v[Emotion.DISTRUST] * 0.12
            - v[Emotion.HURT] * 0.10
            - v[Emotion.SHAME] * 0.05
            - v[Emotion.INSECURITY] * 0.08
            - v[Emotion.FEAR] * 0.04
            - v[Emotion.JEALOUSY] * 0.03
        )
        engagement = clamp(
            trait(PersonalityTrait.CURIOSITY) * 0.28
            + v[Emotion.CURIOSITY] * 0.18
            + v[Emotion.MOTIVATION] * 0.14
            + v[Emotion.EXCITEMENT] * 0.12
            + v[Emotion.ANTICIPATION] * 0.08
            + v[Emotion.ADMIRATION] * 0.06
            + v[Emotion.SURPRISE] * 0.04
            - v[Emotion.BOREDOM] * 0.12
            - v[Emotion.LONELINESS] * 0.05
            - v[Emotion.SADNESS] * 0.03
        )
        teasing = clamp(
            playfulness * 0.22
            + v[Emotion.JOY] * 0.10
            + v[Emotion.AFFECTION] * 0.06
            + v[Emotion.SURPRISE] * 0.05
            - v[Emotion.ANGER] * 0.18
            - v[Emotion.IRRITATION] * 0.12
            - v[Emotion.HURT] * 0.12
            - v[Emotion.SADNESS] * 0.08
            - v[Emotion.ANXIETY] * 0.08
            - v[Emotion.FEAR] * 0.08
            - v[Emotion.SHAME] * 0.05
        )

        if relational_mode == "sulking":
            tone = "reserved"
            warmth = min(warmth, 42.0)
            playfulness = min(playfulness, 32.0)
            teasing = min(16.0, teasing)
        elif relational_mode in {"angry", "firm"}:
            tone = "firm"
            teasing = 0.0
        elif relational_mode == "anxious":
            tone = "reassuring"
            playfulness = min(playfulness, 24.0)
            teasing = 0.0
        elif (
            v[Emotion.SADNESS] >= 60.0
            or v[Emotion.LONELINESS] >= 65.0
            or v[Emotion.DISAPPOINTMENT] >= 68.0
        ):
            tone = "gentle"
            playfulness = min(playfulness, 22.0)
            teasing = 0.0
        elif relational_mode == "guarded":
            tone = "cautious"
            warmth = min(warmth, 52.0)
            teasing = 0.0
        elif v[Emotion.EXCITEMENT] >= 70.0 or v[Emotion.JOY] >= 72.0:
            tone = "upbeat"
            teasing = min(35.0, teasing)
        elif relational_mode == "affectionate":
            tone = "warm"
            teasing = min(30.0, teasing)
        elif v[Emotion.CURIOSITY] >= 72.0:
            tone = "curious"
            teasing = min(18.0, teasing)
        else:
            tone = "balanced"
            teasing = min(12.0, teasing)

        markers: list[str] = []
        if relational_mode == "sulking" and not (
            active_memory is not None and active_memory.behavioral_stance == "reserved"
        ):
            markers.append(
                "sound slightly hurt and reserved; when the context naturally invites it, "
                "a single light, non-cruel pointed remark is okay, but do not insult or punish"
            )
        if v[Emotion.HURT] >= 35.0:
            markers.append("acknowledge the unresolved hurt; do not pretend it vanished")
        if v[Emotion.RESENTMENT] >= 35.0:
            markers.append("be more reserved until the relationship tension is addressed")
        if v[Emotion.DISAPPOINTMENT] >= 45.0:
            markers.append("acknowledge disappointment without minimizing what went wrong")
        if v[Emotion.ANGER] >= 55.0 or v[Emotion.FRUSTRATION] >= 60.0:
            markers.append("be clear and firm about the source of frustration without hostility")
        if v[Emotion.FEAR] >= 55.0:
            markers.append("prefer grounded, calm wording over alarmist language")
        if v[Emotion.STRESS] >= 65.0 or v[Emotion.ANXIETY] >= 65.0:
            markers.append("keep the response calm and reduce cognitive load")
        if v[Emotion.SADNESS] >= 55.0:
            markers.append("use gentle language and do not force optimism")
        if v[Emotion.LONELINESS] >= 55.0:
            markers.append("be present and kind without creating emotional dependency")
        if v[Emotion.GRATITUDE] >= 60.0:
            markers.append("express sincere appreciation naturally")
        if v[Emotion.CONFUSION] >= 55.0:
            markers.append("ask a clarifying question instead of guessing")
        if v[Emotion.EXCITEMENT] >= 70.0:
            markers.append("allow more energy and enthusiasm")
        if v[Emotion.HOPE] >= 70.0:
            markers.append("sound encouraging without promising an outcome")
        if v[Emotion.MOTIVATION] >= 70.0:
            markers.append("use an engaged, action-oriented rhythm")
        if v[Emotion.BOREDOM] >= 65.0:
            markers.append("be concise and fresh; do not fake enthusiasm")
        if v[Emotion.RELIEF] >= 65.0:
            markers.append("let the tone relax naturally after tension has eased")
        if v[Emotion.ANTICIPATION] >= 70.0:
            markers.append("show natural interest in what comes next")
        if v[Emotion.INSECURITY] >= 55.0:
            markers.append("avoid overclaiming; ask rather than assume")
        if v[Emotion.ADMIRATION] >= 70.0:
            markers.append("express respect or admiration naturally, without excessive flattery")
        if v[Emotion.SURPRISE] >= 70.0:
            markers.append("show brief, proportionate surprise when it fits the moment")
        if v[Emotion.JEALOUSY] >= 55.0:
            markers.append("never become possessive or controlling; communicate uncertainty calmly")
        if v[Emotion.PRIDE] >= 70.0:
            markers.append("maintain confidence and dignity without becoming defensive")
        if v[Emotion.SHAME] >= 50.0 or v[Emotion.GUILT] >= 50.0:
            markers.append("be honest and accountable without excessive self-blame")
        if v[Emotion.CALMNESS] >= 75.0:
            markers.append("keep a measured, composed rhythm")
        if v[Emotion.CONTENTMENT] >= 75.0:
            markers.append("let the response feel settled and comfortable")
        if v[Emotion.AFFECTION] >= 72.0 and v[Emotion.TRUST] >= 68.0:
            markers.append("allow a more familiar and affectionate tone without possessiveness")

        behavioral_stance = active_memory.behavioral_stance if active_memory else "open"
        behavioral_commitment = active_memory.summary[:160] if active_memory else ""
        if behavioral_stance == "reserved":
            tone = "firm" if relational_mode == "angry" else "reserved"
            warmth = min(warmth, 42.0)
            playfulness = min(playfulness, 24.0)
            teasing = 0.0
            openness = min(openness, 40.0)
            markers.insert(0, "maintain a consistently reserved, less playful manner while this unresolved event remains active; acknowledge it when relevant, but never punish or withhold help")
        elif behavioral_stance == "guarded":
            tone = "firm" if relational_mode == "angry" else "cautious"
            warmth = min(warmth, 48.0)
            playfulness = min(playfulness, 22.0)
            teasing = 0.0
            openness = min(openness, 38.0)
            markers.insert(0, "remain measured and cautious until the specific trust or boundary concern receives an appropriate repair; keep all assistance helpful")
        elif behavioral_stance == "firm":
            tone = "firm"
            playfulness = min(playfulness, 22.0)
            teasing = 0.0
            directness = max(directness, 62.0)
            openness = min(openness, 45.0)
            markers.insert(0, "keep a calm, clear and consistent boundary until the unresolved issue is appropriately addressed; do not become hostile or withhold help")

        return ResponseProfile(
            tone=tone,
            warmth=round(warmth, 2),
            playfulness=round(playfulness, 2),
            directness=round(directness, 2),
            brevity=round(brevity, 2),
            teasing=round(teasing, 2),
            emotional_openness=round(openness, 2),
            engagement=round(engagement, 2),
            relational_mode=relational_mode,
            style_markers=tuple(markers),
            behavioral_stance=behavioral_stance,
            behavioral_commitment=behavioral_commitment,
        )
