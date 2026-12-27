"""Emotion runtime adapter with compact prompts and bounded Groq usage."""
from __future__ import annotations

import asyncio
import json
import math
import os
import shutil
import sys
import time
import uuid
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .engine import EmotionEngine
from .models import Emotion, EmotionAssessment, EmotionMemoryDraft, EmotionMemoryResolution, EmotionSnapshot, EmotionalMemoryEntry, PersonalityProfile
from .expression import build_expression_guide, detect_reactions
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


def _compact_conversation_context(context: Sequence[str]) -> list[str]:
    """Keep only the two latest short turns; old history already exists in chat."""
    compact: list[str] = []
    for item in tuple(context)[-2:]:
        value = str(item or "").strip()
        if not value:
            continue
        if len(value) > 280:
            value = value[:260].rstrip() + "…"
        compact.append(value)
    return compact


def _compact_message_batch(messages: Sequence[str]) -> str:
    """Coalesce deferred meaningful messages without creating a large prompt."""
    value = "\n---\n".join(str(item).strip() for item in messages[-4:] if str(item).strip())
    if len(value) > 2200:
        value = value[:1750].rstrip() + "\n[…میان‌برش برای تحلیل عاطفی…]\n" + value[-350:]
    return value


def _is_rate_limit_error(error: Exception) -> bool:
    status = getattr(error, "status_code", None) or getattr(error, "status", None)
    if str(status) == "429":
        return True
    message = str(error).casefold()
    return "429" in message or "rate limit" in message or "rate_limit" in message or "too many requests" in message


class LLMEmotionAppraiser:
    def __init__(self, llm: Any, *, model: str, temperature: float = 0.18) -> None:
        self.llm = llm
        self.model = model
        self.temperature = temperature

    async def assess(self, message: str, *, current_state: EmotionSnapshot,
                     personality: PersonalityProfile,
                     emotional_memories: Sequence[EmotionalMemoryEntry] = (),
                     conversation_context: Sequence[str] = (),
                     source_message: str | None = None) -> EmotionAssessment:
        context = build_appraisal_context(current_state, tuple(emotional_memories))
        latest_message = message if source_message is None else str(source_message)
        request = {
            "context": context,
            "recent": _compact_conversation_context(conversation_context),
            "message": message,
            "latest_message": latest_message,
        }
        raw = await self.llm.chat(
            model=self.model,
            messages=[
                {"role": "system", "content": APPRAISAL_SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(request, ensure_ascii=False, separators=(",", ":"))},
            ],
            json_mode=True,
            temperature=self.temperature,
            purpose="emotion",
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
                        behavioral_stance=str(raw_memory.get("behavioral_stance", "open"))[:24],
                        release_condition=str(raw_memory.get("release_condition", "acknowledgement_or_apology"))[:40],
                    )
            except (TypeError, ValueError):
                memory = None

        raw_resolutions = payload.get("resolutions", ())
        resolutions: list[EmotionMemoryResolution] = []
        if isinstance(raw_resolutions, list):
            for raw in raw_resolutions[:20]:
                if not isinstance(raw, Mapping):
                    continue
                try:
                    resolutions.append(EmotionMemoryResolution(
                        memory_id=str(raw.get("memory_id", "")),
                        repair_type=str(raw.get("repair_type", "")),
                        evidence=str(raw.get("evidence", ""))[:500],
                        confidence=float(raw.get("confidence", 0.0)),
                    ))
                except (TypeError, ValueError):
                    continue
        return EmotionAssessment(
            changes=changes,
            confidence=confidence,
            cause=str(payload.get("cause", ""))[:500],
            memory=memory,
            interaction_id=uuid.uuid4().hex if memory is not None else None,
            resolutions=tuple(resolutions),
            source_message=latest_message,
        )


class EmotionRuntime:
    def __init__(
        self,
        *,
        llm: Any,
        model: str,
        state_path: str | Path | None = None,
        engine: EmotionEngine | None = None,
        max_appraisals_per_minute: int = 3,
        appraisal_window_seconds: float = 60.0,
        min_appraisal_interval_seconds: float = 8.0,
    ) -> None:
        if max_appraisals_per_minute < 1:
            raise ValueError("max_appraisals_per_minute must be at least 1")
        if appraisal_window_seconds <= 0 or min_appraisal_interval_seconds < 0:
            raise ValueError("appraisal timing values are invalid")
        self.llm = llm
        self.model = model
        self.state_path = Path(state_path).expanduser() if state_path is not None else default_state_path()
        self._lock = asyncio.Lock()
        self.engine = engine or self._load_engine()
        self.appraiser = LLMEmotionAppraiser(llm, model=model)
        self.max_appraisals_per_minute = int(max_appraisals_per_minute)
        self.appraisal_window_seconds = float(appraisal_window_seconds)
        self.min_appraisal_interval_seconds = float(min_appraisal_interval_seconds)
        self._appraisal_times: deque[float] = deque()
        self._last_appraisal_at: float | None = None
        self._pending_messages: deque[str] = deque(maxlen=4)
        self._rate_limit_until = 0.0
        self._rate_limit_streak = 0
        self._clock = time.monotonic

    def _load_engine(self) -> EmotionEngine:
        if not self.state_path.is_file():
            return EmotionEngine()
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(payload, Mapping):
                raise ValueError("Saved emotion state must be a JSON object")
            return EmotionEngine.from_state(payload)
        except Exception as error:
            # The next save would overwrite this file, so keep the unreadable copy.
            backup = self.state_path.with_suffix(self.state_path.suffix + f".corrupt-{int(time.time())}")
            try:
                shutil.copy2(self.state_path, backup)
                kept = f"; unreadable copy kept as {backup.name}"
            except OSError:
                kept = ""
            print(f"[emotion] saved state could not be loaded ({type(error).__name__}); using initial profile{kept}", flush=True)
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

    def response_context(self, user_message: str | None = None) -> str:
        snapshot = self.snapshot()
        context = build_response_context(snapshot)
        guide = build_expression_guide(snapshot, detect_reactions(user_message))
        return f"{context}\n{guide}" if guide else context

    def _request_budget_available(self, now: float) -> bool:
        while self._appraisal_times and now - self._appraisal_times[0] >= self.appraisal_window_seconds:
            self._appraisal_times.popleft()
        if now < self._rate_limit_until:
            return False
        if len(self._appraisal_times) >= self.max_appraisals_per_minute:
            return False
        if (
            self._last_appraisal_at is not None
            and now - self._last_appraisal_at < self.min_appraisal_interval_seconds
        ):
            return False
        return True

    @staticmethod
    def is_deferral(error: Exception) -> bool:
        """True when the provider declined to send the request (nothing was spent)."""
        return getattr(error, "code", None) == "admission_deferred"

    async def process_user_message(self, message: str, *,
                                  conversation_context: Sequence[str] = ()) -> EmotionSnapshot:
        if not isinstance(message, str) or not message.strip():
            raise ValueError("message must be a non-empty string")
        async with self._lock:
            # Every user turn remains eligible for emotional appraisal. The
            # host schedules this method after its answer has completed, and
            # Groq treats the request as cancellable low-priority background work.
            self._pending_messages.append(message.strip())
            return await self._appraise_pending(conversation_context)

    async def retry_pending(self, *, conversation_context: Sequence[str] = ()) -> EmotionSnapshot:
        """Appraise messages whose earlier attempt was deferred, without a new message."""
        async with self._lock:
            if not self._pending_messages:
                return self.engine.snapshot()
            return await self._appraise_pending(conversation_context)

    async def _appraise_pending(self, conversation_context: Sequence[str]) -> EmotionSnapshot:
        current = self.engine.snapshot()
        now = self._clock()
        if not self._request_budget_available(now):
            self._save_state()
            return current

        batch = tuple(self._pending_messages)
        self._pending_messages.clear()
        appraisal_message = _compact_message_batch(batch)
        previous_last = self._last_appraisal_at
        self._appraisal_times.append(now)
        self._last_appraisal_at = now

        def refund() -> None:
            # The request never left the host, so it must not use up the allowance.
            if self._appraisal_times and self._appraisal_times[-1] == now:
                self._appraisal_times.pop()
            self._last_appraisal_at = previous_last

        try:
            assessment = await self.appraiser.assess(
                appraisal_message,
                current_state=current,
                personality=self.engine.personality,
                emotional_memories=self.engine.memories,
                conversation_context=conversation_context,
                source_message=batch[-1],
            )
        except asyncio.CancelledError:
            # A foreground Groq request may preempt this background
            # appraisal. Preserve its user messages for the next idle slot.
            refund()
            self._pending_messages.extendleft(reversed(batch))
            self._save_state()
            raise
        except Exception as error:
            self._pending_messages.extendleft(reversed(batch))
            if self.is_deferral(error):
                refund()
            elif _is_rate_limit_error(error):
                self._rate_limit_streak += 1
                delay = min(30.0 * (2 ** (self._rate_limit_streak - 1)), 300.0)
                self._rate_limit_until = self._clock() + delay
                print(
                    f"[emotion] Groq appraisal rate-limited; retry deferred for {delay:.0f}s",
                    flush=True,
                )
            raise

        self._rate_limit_streak = 0
        self._rate_limit_until = 0.0
        updated = self.engine.observe(assessment)
        self._save_state()
        if assessment.changes:      # visible proof in the terminal that the numbers really moved
            moved = ", ".join(f"{getattr(e, 'value', e)}{v:+.0f}" for e, v in assessment.changes.items())
            print(f"[emotion] appraised: {moved}", flush=True)
        return updated
