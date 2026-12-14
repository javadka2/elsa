"""Emotion runtime adapter."""
from __future__ import annotations

import asyncio
import json
import math
import os
import sys
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .engine import EmotionEngine
from .models import Emotion, EmotionAssessment, EmotionMemoryDraft, EmotionSnapshot, EmotionalMemoryEntry, PersonalityProfile
from .prompting import APPRAISAL_SYSTEM_PROMPT, build_appraisal_context, build_response_context


def default_state_path() -> Path:
    configured = os.getenv("ALEXA_EMOTION_STATE_PATH", "").strip()
    if configured:
        return Path(configured).expanduser()
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "ALEXA"
    elif os.name == "nt":
        base = Path(os.getenv("APPDATA", str(Path.home() / "AppData" / "Roaming"))) / "ALEXA"
    else:
        base = Path(os.getenv("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "ALEXA"
    return base / "emotion" / "state.json"


def _decode_json_object(raw: str) -> dict[str, Any]:
    text = str(raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    payload = json.loads(text)
    if not isinstance(payload, dict):
        raise ValueError("Emotion appraisal must return a JSON object")
    return payload


class LLMEmotionAppraiser:
    def __init__(self, llm: Any, *, model: str, temperature: float = 0.18) -> None:
        self.llm = llm
        self.model = model
        self.temperature = temperature

    async def assess(self, message: str, *, current_state: EmotionSnapshot,
                     personality: PersonalityProfile,
                     emotional_memories: Sequence[EmotionalMemoryEntry] = (),
                     conversation_context: Sequence[str] = ()) -> EmotionAssessment:
        context = build_appraisal_context(current_state, tuple(emotional_memories))
        request = {
            "current_emotional_context": context,
            "recent_conversation": list(conversation_context)[-8:],
            "new_user_message": message,
        }
        raw = await self.llm.chat(
            model=self.model,
            messages=[
                {"role": "system", "content": APPRAISAL_SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(request, ensure_ascii=False)},
            ],
            json_mode=True,
            temperature=self.temperature,
            purpose="chat",
        )
        payload = _decode_json_object(raw)
        raw_changes = payload.get("changes", {})
        if not isinstance(raw_changes, Mapping):
            raw_changes = {}
        changes: dict[Emotion, float] = {}
        for raw_key, raw_value in raw_changes.items():
            try:
                emotion = Emotion(str(raw_key))
                value = float(raw_value)
            except (TypeError, ValueError):
                continue
            if math.isfinite(value) and -100.0 <= value <= 100.0 and value != 0.0:
                changes[emotion] = value

        confidence = payload.get("confidence", 0.5)
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            confidence = 0.5
        if not math.isfinite(confidence):
            confidence = 0.5
        confidence = max(0.0, min(1.0, confidence))

        memory = None
        raw_memory = payload.get("memory")
        if isinstance(raw_memory, Mapping):
            try:
                importance = float(raw_memory.get("importance", 0.0))
                summary = str(raw_memory.get("summary", "")).strip()
                if summary and math.isfinite(importance) and 0.0 <= importance <= 1.0:
                    raw_tags = raw_memory.get("tags", ())
                    tags = tuple(str(tag) for tag in raw_tags[:8]) if isinstance(raw_tags, list) else ()
                    memory = EmotionMemoryDraft(
                        summary=summary[:500],
                        importance=importance,
                        tags=tags,
                        event_type=str(raw_memory.get("event_type", "interaction"))[:80],
                    )
            except (TypeError, ValueError):
                memory = None

        raw_resolutions = payload.get("resolve_memory_ids", ())
        resolutions = tuple(str(item) for item in raw_resolutions[:20] if str(item).strip()) if isinstance(raw_resolutions, list) else ()
        return EmotionAssessment(
            changes=changes,
            confidence=confidence,
            cause=str(payload.get("cause", ""))[:500],
            memory=memory,
            resolve_memory_ids=resolutions,
            interaction_id=uuid.uuid4().hex if memory is not None else None,
        )


class EmotionRuntime:
    def __init__(self, *, llm: Any, model: str, state_path: str | Path | None = None,
                 engine: EmotionEngine | None = None) -> None:
        self.llm = llm
        self.model = model
        self.state_path = Path(state_path).expanduser() if state_path is not None else default_state_path()
        self._lock = asyncio.Lock()
        self.engine = engine or self._load_engine()
        self.appraiser = LLMEmotionAppraiser(llm, model=model)

    def _load_engine(self) -> EmotionEngine:
        if not self.state_path.is_file():
            return EmotionEngine()
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(payload, Mapping):
                raise ValueError("Saved emotion state must be a JSON object")
            return EmotionEngine.from_state(payload)
        except Exception as error:
            print(f"[emotion] saved state could not be loaded ({type(error).__name__}); using initial profile", flush=True)
            return EmotionEngine()

    def _save_state(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.state_path.with_suffix(self.state_path.suffix + ".tmp")
            temporary.write_text(json.dumps(self.engine.export_state(), ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temporary, self.state_path)
        except OSError as error:
            print(f"[emotion] state persistence skipped ({type(error).__name__})", flush=True)

    def snapshot(self) -> EmotionSnapshot:
        snapshot = self.engine.snapshot()
        self._save_state()
        return snapshot

    def response_context(self) -> str:
        return build_response_context(self.snapshot())

    async def process_user_message(self, message: str, *,
                                   conversation_context: Sequence[str] = ()) -> EmotionSnapshot:
        if not isinstance(message, str) or not message.strip():
            raise ValueError("message must be a non-empty string")
        async with self._lock:
            current = self.engine.snapshot()
            assessment = await self.appraiser.assess(
                message,
                current_state=current,
                personality=self.engine.personality,
                emotional_memories=self.engine.memories,
                conversation_context=conversation_context,
            )
            updated = self.engine.observe(assessment)
            self._save_state()
            return updated
