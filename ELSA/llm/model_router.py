"""Shadow-only model routing policy for ALEXA.

This module classifies the existing execution path and records a proposed
model role. It never creates a provider, sends a request, changes a model, or
passes user content to the log. It is intentionally safe to run before any
secondary provider has been configured or approved.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import re

from config import CHAT_MODEL, EXPERT_MODEL, MODEL_ROUTER_SHADOW_ENABLED, VISION_MODEL


@dataclass(frozen=True)
class ShadowRoute:
    stage: str
    task: str
    provider: str
    model: str
    reason: str
    active_provider: str = "existing_toolchain"
    active_model: str = "unchanged"


_COMPLEX_PATTERNS = (
    r"\b(?:analy[sz]e|compare|design|debug|architect(?:ure)?|reason|"
    r"step[- ]by[- ]step|multi[- ]step|trade[- ]offs?|investigate)\b",
    r"(?:تحلیل|مقایسه|طراحی|معماری|اشکال.?زدایی|رفع.?باگ|استدلال|"
    r"مرحله.?به.?مرحله|چندمرحله|بررسی.?عمیق)",
)


def _is_complex_request(text: str) -> tuple[bool, str]:
    value = str(text or "")
    if chr(96) * 3 in value or len(value) >= 1600:
        return True, "code_or_long_context"
    if any(re.search(pattern, value, flags=re.IGNORECASE) for pattern in _COMPLEX_PATTERNS):
        return True, "explicit_complexity_cue"
    return False, "ordinary_conversation"


def choose_shadow_route(user_text: str, action: dict | None) -> ShadowRoute:
    """Describe a candidate route for an already-decided engine action."""
    action = action if isinstance(action, dict) else {}
    action_type = str(action.get("type") or "message").strip().lower()
    tool = str(action.get("tool") or "").strip().lower()

    if action_type in {"clarify", "answer", "navigate"}:
        return ShadowRoute(
            stage="response",
            task="verified_local_response",
            provider="local",
            model="none",
            reason="the existing engine can answer this path without a chat model",
            active_provider="local",
            active_model="none",
        )

    if action_type == "expert":
        return ShadowRoute(
            stage="response",
            task="advanced_reasoning",
            provider="groq",
            model=EXPERT_MODEL,
            reason="the existing expert route was selected",
            active_provider="groq",
            active_model=EXPERT_MODEL,
        )

    if action_type == "tool":
        if tool == "app_do":
            return ShadowRoute(
                stage="tool_execution",
                task="mac_app_agent",
                provider="groq",
                model=CHAT_MODEL,
                reason="the app agent currently plans with the configured chat model",
                active_provider="groq",
                active_model=CHAT_MODEL,
            )
        if tool in {"describe_screen", "describe_image"}:
            return ShadowRoute(
                stage="tool_execution",
                task="vision",
                provider="groq",
                model=VISION_MODEL,
                reason="the existing vision tool uses its dedicated vision model",
                active_provider="groq",
                active_model=VISION_MODEL,
            )
        if tool in {"web_search", "hybrid_search", "web_link_action"}:
            return ShadowRoute(
                stage="tool_execution",
                task="web_research",
                provider="existing_web_toolchain",
                model="unchanged",
                reason="the existing browser/search pipeline is preserved in shadow mode",
                active_provider="existing_web_toolchain",
                active_model="unchanged",
            )
        return ShadowRoute(
            stage="tool_execution",
            task="registered_tool",
            provider="existing_toolchain",
            model="unchanged",
            reason="the registered tool owns its workflow; no model substitution is proposed",
            active_provider="existing_toolchain",
            active_model="unchanged",
        )

    complex_request, signal = _is_complex_request(user_text)
    if complex_request:
        return ShadowRoute(
            stage="response",
            task="advanced_chat",
            provider="groq",
            model=EXPERT_MODEL,
            reason=signal,
            active_provider="groq",
            active_model=CHAT_MODEL,
        )

    return ShadowRoute(
        stage="response",
        task="light_chat",
        provider="cloudflare_workers_ai",
        model="pending_access_and_benchmark",
        reason=signal,
        active_provider="groq",
        active_model=CHAT_MODEL,
    )


def log_shadow_route(route: ShadowRoute, *, enabled: bool | None = None) -> None:
    """Emit metadata only. Never log the prompt, tool arguments, or file paths."""
    active = MODEL_ROUTER_SHADOW_ENABLED if enabled is None else bool(enabled)
    if not active:
        return
    record = {"mode": "shadow", **asdict(route)}
    print("[model-router-shadow] " + json.dumps(record, ensure_ascii=False, sort_keys=True), flush=True)
