"""Standalone affect simulation module for ALEXA.

The package deliberately has no dependency on the ALEXA runtime, UI, voice,
or web-search packages. The host application can connect through
EmotionAdapter when a later integration is approved.
"""

from .engine import EmotionConfig, EmotionEngine
from .integration import EmotionAdapter, EmotionAppraiser
from .models import (
    BASELINE_VALUES,
    Emotion,
    EmotionAssessment,
    EmotionSnapshot,
    ResponseProfile,
)
from .prompting import APPRAISAL_SYSTEM_PROMPT, build_response_context

__all__ = [
    "APPRAISAL_SYSTEM_PROMPT",
    "BASELINE_VALUES",
    "Emotion",
    "EmotionAdapter",
    "EmotionAppraiser",
    "EmotionAssessment",
    "EmotionConfig",
    "EmotionEngine",
    "EmotionSnapshot",
    "ResponseProfile",
    "build_response_context",
]
