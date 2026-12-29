"""Translate the persistent emotional state into provider-neutral speech expression.

The profile is intentionally small: providers decide how to render its direction
and pacing. This module owns the mapping; voice/ only applies the resulting values.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import threading
from collections.abc import Iterable, Mapping
from typing import Any

from .vocal import expand_cues


def _read(source: Any, key: str, default: Any = None) -> Any:
    if isinstance(source, Mapping):
        return source.get(key, default)
    return getattr(source, key, default)


def _emotion_value(values: Any, name: str, default: float = 0.0) -> float:
    if not isinstance(values, Mapping):
        return default
    raw = values.get(name)
    if raw is None:
        for key, candidate in values.items():
            if getattr(key, "value", key) == name:
                raw = candidate
                break
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if value != value or value in (float("inf"), float("-inf")):
        return default
    return max(0.0, min(100.0, value))


@dataclass(frozen=True)
class VoiceExpressionProfile:
    """One-turn voice direction derived from the current emotional snapshot."""

    tone: str = "balanced"
    relational_mode: str = "open"
    direction: str = "natural, balanced and conversational"
    speed: float = 1.0

    def __post_init__(self) -> None:
        speed = float(self.speed)
        if speed != speed or speed in (float("inf"), float("-inf")):
            speed = 1.0
        object.__setattr__(self, "tone", str(self.tone or "balanced"))
        object.__setattr__(self, "relational_mode", str(self.relational_mode or "open"))
        object.__setattr__(self, "direction", str(self.direction or "natural, balanced and conversational").strip())
        object.__setattr__(self, "speed", round(max(0.94, min(1.06, speed)), 3))

    def to_dict(self) -> dict[str, Any]:
        return {
            "tone": self.tone,
            "relational_mode": self.relational_mode,
            "direction": self.direction,
            "speed": self.speed,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any] | None) -> "VoiceExpressionProfile":
        if not isinstance(payload, Mapping):
            return cls()
        return cls(
            tone=str(payload.get("tone", "balanced")),
            relational_mode=str(payload.get("relational_mode", "open")),
            direction=str(payload.get("direction", "natural, balanced and conversational")),
            speed=payload.get("speed", 1.0),
        )


class LiveVoiceExpression:
    """Thread-safe expression state shared by the bridge and an active TTS stream."""

    def __init__(self, initial: Mapping[str, Any] | VoiceExpressionProfile | None = None):
        self._condition = threading.Condition()
        self._profile = (
            initial if isinstance(initial, VoiceExpressionProfile)
            else VoiceExpressionProfile.from_dict(initial)
        )
        self._revision = 0
        self._pending = False

    def snapshot(self) -> tuple[VoiceExpressionProfile, int]:
        with self._condition:
            return self._profile, self._revision

    def to_dict(self) -> dict[str, Any]:
        profile, _ = self.snapshot()
        return profile.to_dict()

    def set_pending(self, pending: bool) -> None:
        with self._condition:
            self._pending = bool(pending)
            self._condition.notify_all()

    def is_pending(self) -> bool:
        with self._condition:
            return self._pending

    def update(
        self,
        payload: Mapping[str, Any] | VoiceExpressionProfile | None,
        *,
        clear_pending: bool = True,
    ) -> bool:
        if payload is None:
            return False
        profile = (
            payload if isinstance(payload, VoiceExpressionProfile)
            else VoiceExpressionProfile.from_dict(payload)
        )
        with self._condition:
            if profile == self._profile:
                if clear_pending and self._pending:
                    self._pending = False
                    self._condition.notify_all()
                return False
            self._profile = profile
            self._revision += 1
            if clear_pending:
                self._pending = False
            self._condition.notify_all()
            return True

    def wait_for_change(
        self,
        revision: int,
        timeout: float,
    ) -> tuple[VoiceExpressionProfile, int]:
        with self._condition:
            self._condition.wait_for(
                lambda: self._revision != revision or not self._pending,
                timeout=max(0.0, float(timeout)),
            )
            return self._profile, self._revision


def hold_final_sentence(
    chunks: Iterable[str],
    expression: LiveVoiceExpression | None,
    *,
    wait_seconds: float = 0.65,
) -> Iterable[str]:
    """Keep only the final sentence briefly available for a late live mood update.

    The first sentence is never delayed. If there is only one sentence, it is
    passed through immediately. For longer replies, the final sentence can pick
    up an appraisal that arrives just after text generation has completed.
    """
    if not isinstance(expression, LiveVoiceExpression):
        yield from chunks
        return

    _, initial_revision = expression.snapshot()
    iterator = iter(chunks)
    try:
        first = next(iterator)
    except StopIteration:
        return
    yield first

    pending = None
    for chunk in iterator:
        if pending is not None:
            yield pending
        pending = chunk

    if pending is not None:
        _, current_revision = expression.snapshot()
        if current_revision == initial_revision and expression.is_pending():
            expression.wait_for_change(current_revision, wait_seconds)
        yield pending


def derive_voice_expression(snapshot: Any, reaction: tuple[str, ...] | list[str] | None = None) -> VoiceExpressionProfile:
    """Map all 33 dimensions and the combined response profile to one voice style.

    Emotion values influence the response profile in emotion/engine.py; the
    strongest relational states take precedence here to avoid contradictory tags.
    """
    values = _read(snapshot, "values", {})
    response = _read(snapshot, "response_profile", {})
    tone = str(_read(response, "tone", "balanced") or "balanced").lower()
    mode = str(
        _read(response, "relational_mode", _read(snapshot, "relational_mode", "open"))
        or "open"
    ).lower()

    joy = _emotion_value(values, "joy")
    excitement = _emotion_value(values, "excitement")
    contentment = _emotion_value(values, "contentment")
    sadness = _emotion_value(values, "sadness")
    loneliness = _emotion_value(values, "loneliness")
    disappointment = _emotion_value(values, "disappointment")
    anger = _emotion_value(values, "anger")
    irritation = _emotion_value(values, "irritation")
    anxiety = _emotion_value(values, "anxiety")
    stress = _emotion_value(values, "stress")
    fear = _emotion_value(values, "fear")
    affection = _emotion_value(values, "affection")
    trust = _emotion_value(values, "trust")
    distrust = _emotion_value(values, "distrust")
    frustration = _emotion_value(values, "frustration")
    hurt = _emotion_value(values, "hurt")
    resentment = _emotion_value(values, "resentment")
    jealousy = _emotion_value(values, "jealousy")
    pride = _emotion_value(values, "pride")
    shame = _emotion_value(values, "shame")
    guilt = _emotion_value(values, "guilt")
    curiosity = _emotion_value(values, "curiosity")
    calmness = _emotion_value(values, "calmness")
    hope = _emotion_value(values, "hope")
    motivation = _emotion_value(values, "motivation")
    boredom = _emotion_value(values, "boredom")
    confusion = _emotion_value(values, "confusion")
    relief = _emotion_value(values, "relief")
    gratitude = _emotion_value(values, "gratitude")
    anticipation = _emotion_value(values, "anticipation")
    insecurity = _emotion_value(values, "insecurity")
    admiration = _emotion_value(values, "admiration")
    surprise = _emotion_value(values, "surprise")

    warmth = float(_read(response, "warmth", 50.0) or 0.0)
    playfulness = float(_read(response, "playfulness", 50.0) or 0.0)
    directness = float(_read(response, "directness", 50.0) or 0.0)
    engagement = float(_read(response, "engagement", 50.0) or 0.0)

    if mode == "sulking":
        direction = "slightly hurt and reserved, with restrained warmth; never hostile or sarcastic"
    elif mode == "guarded":
        direction = "measured, cautious and reserved, with restrained warmth; remain clear and helpful"
    elif mode == "firm":
        direction = "firm, controlled and direct, with restrained intensity; do not shout"
    elif mode == "angry" or anger >= 78.0 or irritation >= 82.0:
        direction = "firm, controlled and direct, with restrained intensity; do not shout"
    elif mode == "anxious" or anxiety >= 65.0 or stress >= 70.0 or fear >= 68.0:
        direction = "calm and reassuring, measured and steady, with gentle tension rather than alarm"
    elif tone == "gentle" or sadness >= 60.0 or loneliness >= 65.0 or disappointment >= 68.0:
        direction = "soft, subdued and gentle, caring and unhurried"
    elif tone == "upbeat" or excitement >= 70.0 or joy >= 72.0:
        direction = "bright, upbeat and lively, naturally enthusiastic"
    elif mode == "affectionate" or (warmth >= 70.0 and affection >= 70.0 and trust >= 60.0):
        direction = "warm, affectionate and sincere, naturally conversational"
    elif tone == "curious" or curiosity >= 75.0:
        direction = "curious, attentive and engaged, with a lightly inquisitive lilt"
    elif gratitude >= 65.0:
        direction = "warm and appreciative, sincere and gentle"
    elif relief >= 65.0:
        direction = "relaxed and relieved, natural and unhurried"
    elif calmness >= 78.0 or contentment >= 78.0:
        direction = "calm, composed and measured"
    elif boredom >= 65.0:
        direction = "low-key, concise and unhurried, without forced enthusiasm"
    elif confusion >= 55.0 or insecurity >= 55.0 or distrust >= 55.0:
        direction = "thoughtful, careful and measured, with a questioning lilt"
    elif shame >= 55.0 or guilt >= 55.0:
        direction = "gentle, sincere and accountable, without excessive self-blame"
    elif admiration >= 70.0 or pride >= 70.0:
        direction = "confident and respectful, warm but not boastful"
    elif surprise >= 70.0:
        direction = "briefly surprised and animated, natural and proportionate"
    elif hope >= 70.0 or motivation >= 75.0:
        direction = "encouraging, engaged and purposeful, without sounding overexcited"
    elif jealousy >= 55.0:
        direction = "slightly uncertain but composed, restrained and non-possessive"
    elif frustration >= 65.0:
        direction = "focused and direct, with controlled frustration and no hostility"
    else:
        direction = "natural, balanced and conversational"

    if mode not in {"sulking", "guarded", "firm", "angry", "anxious"}:
        if playfulness >= 72.0 and tone in {"upbeat", "warm", "curious"}:
            direction += ", lightly playful"
        elif directness >= 72.0:
            direction += ", clear and assured"
        elif engagement >= 78.0:
            direction += ", attentive and engaged"

    # Blend arousal and settling emotions continuously. The narrow range keeps
    # the same voice recognisable; anger is controlled rather than made faster.
    activation = (
        excitement * 0.35 + joy * 0.20 + motivation * 0.15
        + curiosity * 0.10 + anticipation * 0.10 + surprise * 0.10
    )
    settling = (
        sadness * 0.25 + stress * 0.18 + anxiety * 0.18
        + hurt * 0.12 + calmness * 0.12 + contentment * 0.08
        + loneliness * 0.04 + disappointment * 0.03
    )
    speed = 1.0 + (activation - settling) * 0.00055
    if mode in {"sulking", "guarded"} or tone in {"gentle", "reserved", "cautious"}:
        speed = min(speed, 0.985)
    elif mode in {"angry", "firm"}:
        speed = min(speed, 1.015)
    elif mode == "anxious":
        speed = min(speed, 1.0)

    cue = None
    if reaction:
        from .expression import voice_for_reaction
        cue = voice_for_reaction(reaction, snapshot)
    if cue is not None:
        # The newest message is emotionally charged: speak it that way for this turn.
        direction, speed = cue[0], cue[1]
    return VoiceExpressionProfile(
        tone=tone,
        relational_mode=mode,
        direction=direction,
        speed=speed,
    )


def fish_direction_stream(
    chunks: Iterable[str],
    profile: VoiceExpressionProfile | Mapping[str, Any] | LiveVoiceExpression | None,
) -> Iterable[str]:
    """Apply the current Fish direction at the start of each newly styled sentence."""
    def _voiced(source):
        persian = False                      # language of the reply so far, for sound-only sentences
        for chunk in source:
            text = str(chunk or "")
            persian = persian or bool(re.search(r"[\u0600-\u06FF]", text))
            yield expand_cues(text, persian=persian)       # sounds -> Fish bracket cues

    chunks = _voiced(chunks)
    if isinstance(profile, LiveVoiceExpression):
        current, revision = profile.snapshot()
        previous = current
        first = True
        for chunk in chunks:
            text = str(chunk or "")
            if not text:
                continue
            current, current_revision = profile.snapshot()
            changed = current_revision != revision and current != previous
            if first or changed:
                direction = current.direction
                if changed and current.speed < previous.speed - 0.008:
                    direction += ", with slightly slower pacing"
                elif changed and current.speed > previous.speed + 0.008:
                    direction += ", with slightly quicker pacing"
                yield f"[{direction}] {text}" if direction else text
            else:
                yield text
            first = False
            previous = current
            revision = current_revision
        return

    if isinstance(profile, Mapping):
        profile = VoiceExpressionProfile.from_dict(profile)
    direction = profile.direction if isinstance(profile, VoiceExpressionProfile) else ""
    first = True
    for chunk in chunks:
        text = str(chunk or "")
        if first and text:
            first = False
            if direction:
                yield f"[{direction}] {text}"
                continue
        yield text
