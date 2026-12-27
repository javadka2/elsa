"""Standalone, personality-driven affect simulation for ALEXA."""

from .engine import EmotionConfig, EmotionEngine
from .integration import EmotionAdapter, EmotionAppraiser
from .expression import build_expression_guide, detect_reaction, detect_reactions
from .models import (
    DEFAULT_EMOTION_BASELINES,
    DEFAULT_PERSONALITY_TRAITS,
    Emotion,
    EmotionAssessment,
    EmotionMemoryDraft,
    EmotionMemoryResolution,
    EmotionSnapshot,
    EmotionalMemoryEntry,
    PersonalityProfile,
    PersonalityTrait,
    ResponseProfile,
)
from .prompting import (
    APPRAISAL_SYSTEM_PROMPT,
    build_appraisal_context,
    build_response_context,
)
from .runtime import EmotionRuntime, LLMEmotionAppraiser, default_state_path
from .voice import VoiceExpressionProfile, derive_voice_expression, fish_direction_stream

__all__ = [
    "build_expression_guide",
    "detect_reaction",
    "detect_reactions",
    "APPRAISAL_SYSTEM_PROMPT",
    "DEFAULT_EMOTION_BASELINES",
    "DEFAULT_PERSONALITY_TRAITS",
    "Emotion",
    "EmotionAdapter",
    "EmotionAppraiser",
    "EmotionAssessment",
    "EmotionConfig",
    "EmotionEngine",
    "EmotionMemoryDraft",
    "EmotionMemoryResolution",
    "EmotionRuntime",
    "EmotionSnapshot",
    "LLMEmotionAppraiser",
    "EmotionalMemoryEntry",
    "PersonalityProfile",
    "PersonalityTrait",
    "ResponseProfile",
    "VoiceExpressionProfile",
    "derive_voice_expression",
    "fish_direction_stream",
    "build_appraisal_context",
    "build_response_context",
    "default_state_path",
]
