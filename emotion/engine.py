"""Deterministic state transitions for the standalone Emotion Engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
from typing import Mapping

from .models import (
    BASELINE_VALUES,
    Emotion,
    EmotionAssessment,
    EmotionSnapshot,
    ResponseProfile,
    clamp,
)


_DEFAULT_HALF_LIFE_HOURS: Mapping[Emotion, float] = {
    Emotion.JOY: 10.0,
    Emotion.SADNESS: 22.0,
    Emotion.ANGER: 12.0,
    Emotion.ANXIETY: 9.0,
    Emotion.STRESS: 8.0,
    Emotion.AFFECTION: 120.0,
    Emotion.TRUST: 240.0,
    Emotion.FRUSTRATION: 10.0,
    Emotion.HURT: 72.0,
    Emotion.RESENTMENT: 120.0,
    Emotion.CURIOSITY: 6.0,
    Emotion.CALMNESS: 12.0,
}

_DEFAULT_SENSITIVITY: Mapping[Emotion, float] = {
    Emotion.JOY: 1.0,
    Emotion.SADNESS: 0.9,
    Emotion.ANGER: 0.85,
    Emotion.ANXIETY: 0.8,
    Emotion.STRESS: 0.85,
    Emotion.AFFECTION: 0.65,
    Emotion.TRUST: 0.45,
    Emotion.FRUSTRATION: 0.9,
    Emotion.HURT: 0.85,
    Emotion.RESENTMENT: 0.65,
    Emotion.CURIOSITY: 0.8,
    Emotion.CALMNESS: 0.75,
}


@dataclass(frozen=True)
class EmotionConfig:
    """Tunable dynamics; defaults favor gradual, persistent changes."""

    max_delta_per_turn: float = 8.0
    baselines: Mapping[Emotion, float] = field(default_factory=lambda: dict(BASELINE_VALUES))
    half_life_hours: Mapping[Emotion, float] = field(
        default_factory=lambda: dict(_DEFAULT_HALF_LIFE_HOURS)
    )
    sensitivity: Mapping[Emotion, float] = field(
        default_factory=lambda: dict(_DEFAULT_SENSITIVITY)
    )
    sulking_resentment_threshold: float = 60.0
    sulking_hurt_threshold: float = 45.0

    def __post_init__(self) -> None:
        if not math.isfinite(self.max_delta_per_turn) or self.max_delta_per_turn <= 0:
            raise ValueError("max_delta_per_turn must be a positive finite number")
        for mapping_name in ("baselines", "half_life_hours", "sensitivity"):
            mapping = getattr(self, mapping_name)
            normalised: dict[Emotion, float] = {}
            for key, raw_value in mapping.items():
                emotion = key if isinstance(key, Emotion) else Emotion(str(key))
                value = float(raw_value)
                if not math.isfinite(value):
                    raise ValueError(f"{mapping_name} values must be finite")
                if mapping_name == "baselines" and not 0 <= value <= 100:
                    raise ValueError("baseline values must be between 0 and 100")
                if mapping_name == "half_life_hours" and value <= 0:
                    raise ValueError("half-life values must be positive")
                if mapping_name == "sensitivity" and value < 0:
                    raise ValueError("sensitivity values cannot be negative")
                normalised[emotion] = value
            for emotion in Emotion:
                if emotion not in normalised:
                    default = {
                        "baselines": BASELINE_VALUES[emotion],
                        "half_life_hours": _DEFAULT_HALF_LIFE_HOURS[emotion],
                        "sensitivity": _DEFAULT_SENSITIVITY[emotion],
                    }[mapping_name]
                    normalised[emotion] = float(default)
            object.__setattr__(self, mapping_name, normalised)


class EmotionEngine:
    """Maintain a bounded, slowly changing affect state.

    The engine is intentionally independent from the LLM and application
    runtime. A host-side appraiser converts a message into an EmotionAssessment;
    this class applies the appraisal and time decay.
    """

    STATE_VERSION = 1

    def __init__(
        self,
        *,
        config: EmotionConfig | None = None,
        initial_values: Mapping[Emotion | str, float] | None = None,
        updated_at: datetime | None = None,
        last_cause: str = "",
    ) -> None:
        self.config = config or EmotionConfig()
        self._values = dict(self.config.baselines)
        if initial_values:
            for key, value in initial_values.items():
                emotion = key if isinstance(key, Emotion) else Emotion(str(key))
                self._values[emotion] = clamp(float(value))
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

    def advance(self, *, now: datetime | None = None) -> EmotionSnapshot:
        """Apply natural decay toward each dimension's baseline."""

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
        """Apply one semantic appraisal using a bounded per-turn delta.

        The default maximum is eight points before confidence, salience, and
        dimension sensitivity are applied. A moderately positive message will
        therefore usually move a dimension only a few points.
        """

        current_time = self._normalise_time(now or self._utc_now())
        self.advance(now=current_time)
        impact = self.config.max_delta_per_turn * assessment.confidence * assessment.salience

        for emotion, signal in assessment.signals.items():
            sensitivity = self.config.sensitivity[emotion]
            delta = impact * signal * sensitivity
            current = self._values[emotion]
            # Ease into the 0/100 boundaries without suppressing ordinary
            # changes around the midpoint (e.g. 50 -> 55 remains possible).
            headroom = (100.0 - current) if delta > 0 else current
            delta *= min(1.0, max(0.0, headroom) / 25.0)
            self._values[emotion] = clamp(current + delta)

        self._apply_repair(assessment)
        if assessment.cause:
            self._last_cause = assessment.cause
        self._updated_at = current_time
        return self._snapshot_without_advancing()

    def _apply_repair(self, assessment: EmotionAssessment) -> None:
        quality = assessment.repair_quality * assessment.confidence * assessment.salience
        if quality <= 0:
            return
        scale = self.config.max_delta_per_turn * quality
        for emotion, factor in (
            (Emotion.HURT, 0.9),
            (Emotion.RESENTMENT, 0.8),
            (Emotion.ANGER, 0.45),
            (Emotion.FRUSTRATION, 0.35),
        ):
            self._values[emotion] = clamp(self._values[emotion] - scale * factor)
        self._values[Emotion.TRUST] = clamp(
            self._values[Emotion.TRUST] + scale * 0.2
        )
        self._values[Emotion.AFFECTION] = clamp(
            self._values[Emotion.AFFECTION] + scale * 0.12
        )

    def snapshot(self, *, now: datetime | None = None) -> EmotionSnapshot:
        """Return the current state, applying elapsed-time decay first."""

        self.advance(now=now)
        return self._snapshot_without_advancing()

    def export_state(self) -> dict[str, object]:
        """Return a JSON-serialisable state payload for host-side persistence."""

        return {
            "version": self.STATE_VERSION,
            "values": {emotion.value: value for emotion, value in self._values.items()},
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
        """Restore an engine from export_state output."""

        version = int(payload.get("version", 0))
        if version != cls.STATE_VERSION:
            raise ValueError(f"Unsupported emotion state version: {version}")
        values = payload.get("values")
        if not isinstance(values, Mapping):
            raise ValueError("Emotion state payload must contain a values mapping")
        updated_at_raw = payload.get("updated_at")
        if not isinstance(updated_at_raw, str):
            raise ValueError("Emotion state payload must contain updated_at")
        updated_at = datetime.fromisoformat(updated_at_raw)
        return cls(
            config=config,
            initial_values=values,  # type: ignore[arg-type]
            updated_at=updated_at,
            last_cause=str(payload.get("last_cause", "")),
        )

    def _snapshot_without_advancing(self) -> EmotionSnapshot:
        baseline = self.config.baselines
        deviations = {
            emotion: abs(self._values[emotion] - baseline[emotion])
            for emotion in Emotion
        }
        dominant = max(deviations, key=deviations.get)
        dominant_name = dominant.value if deviations[dominant] >= 3.0 else "neutral"

        resentment = self._values[Emotion.RESENTMENT]
        hurt = self._values[Emotion.HURT]
        if (
            resentment >= self.config.sulking_resentment_threshold
            and hurt >= self.config.sulking_hurt_threshold
        ):
            relational_mode = "sulking"
        elif resentment >= 35.0 or hurt >= 35.0:
            relational_mode = "guarded"
        else:
            relational_mode = "open"

        profile = self._derive_response_profile(relational_mode)
        return EmotionSnapshot(
            values=dict(self._values),
            updated_at=self._updated_at,
            dominant_emotion=dominant_name,
            relational_mode=relational_mode,
            response_profile=profile,
            last_cause=self._last_cause,
        )

    def _derive_response_profile(self, relational_mode: str) -> ResponseProfile:
        value = self._values
        joy = value[Emotion.JOY]
        sadness = value[Emotion.SADNESS]
        anger = value[Emotion.ANGER]
        anxiety = value[Emotion.ANXIETY]
        stress = value[Emotion.STRESS]
        affection = value[Emotion.AFFECTION]
        resentment = value[Emotion.RESENTMENT]
        curiosity = value[Emotion.CURIOSITY]

        warmth = clamp(
            52.0
            + (affection - 50.0) * 0.35
            + (joy - 50.0) * 0.25
            - max(0.0, resentment - 10.0) * 0.22
            - max(0.0, anger - 10.0) * 0.16
        )
        playfulness = clamp(
            30.0 + (joy - 50.0) * 0.45 + (curiosity - 50.0) * 0.15 - stress * 0.18
        )
        directness = clamp(52.0 + anger * 0.22 + stress * 0.16)
        brevity = clamp(38.0 + resentment * 0.2 + stress * 0.18 + anxiety * 0.08)

        if relational_mode == "sulking":
            tone = "reserved"
            warmth = min(warmth, 42.0)
            playfulness = min(playfulness, 38.0)
            teasing = min(22.0, 7.0 + (resentment - 60.0) * 0.3)
            brevity = max(brevity, 58.0)
        elif anger >= 65.0:
            tone = "firm"
            teasing = 0.0
        elif anxiety >= 65.0 or stress >= 70.0:
            tone = "reassuring"
            playfulness = min(playfulness, 20.0)
            teasing = 0.0
        elif sadness >= 60.0:
            tone = "gentle"
            playfulness = min(playfulness, 18.0)
            teasing = 0.0
        elif joy >= 68.0:
            tone = "upbeat"
            teasing = min(35.0, max(0.0, (joy - 60.0) * 0.45))
        elif affection >= 65.0:
            tone = "warm"
            teasing = min(28.0, max(0.0, (affection - 60.0) * 0.35))
        else:
            tone = "balanced"
            teasing = 0.0

        return ResponseProfile(
            tone=tone,
            warmth=round(warmth, 2),
            playfulness=round(playfulness, 2),
            directness=round(directness, 2),
            brevity=round(brevity, 2),
            teasing=round(teasing, 2),
            relational_mode=relational_mode,
        )
