"""Per-role model plan with ordered failover across free providers.

Why: every free tier is small and counted per model or per account. Giving each
job its own model (and a fallback on another quota pool) keeps any single pool
from running dry. With NO plan configured this module changes nothing: ELSA
keeps talking to Groq exactly as before.

Plan syntax (environment or ELSA/.env), one variable per role:

    ELSA_CHAIN_ROUTER=cloudflare:@cf/google/gemma-4-26b-a4b-it,groq:openai/gpt-oss-20b

Entries are tried left to right. A bare model name means Groq.
Roles: router, chat, expert, vision, summary, web, emotion.
"""
from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from config import ROUTER_MODEL, VISION_MODEL
from llm.cloudflare_provider import CloudflareProvider
from llm.groq_provider import (
    GroqAPIError,
    GroqAuthenticationError,
    GroqConfigurationError,
    GroqConnectionError,
    GroqContextLengthError,
    GroqPrivacyError,
    GroqProvider,
    GroqQuotaError,
    GroqRateLimitError,
)

ROLES = ("router", "chat", "expert", "vision", "summary", "web", "emotion")
PROVIDERS = ("groq", "cloudflare")
PURPOSE_ROLE = {
    "router": "router", "expert": "expert", "vision": "vision", "summary": "summary",
    "web_search": "web", "search": "web", "emotion": "emotion",
    "app_agent": "chat", "chat": "chat",
}
# The label each backend uses for its own budgeting when the caller gave none.
DEFAULT_PURPOSE = {"router": "router", "vision": "vision", "expert": "expert"}
# Anything here means "this candidate could not answer": try the next one.
FAILOVER_ERRORS = (
    GroqRateLimitError, GroqQuotaError, GroqConnectionError, GroqAPIError,
    GroqContextLengthError, GroqAuthenticationError, GroqConfigurationError,
)

Chain = list[tuple[str, str]]


def parse_chain(value: str) -> Chain:
    """'cloudflare:@cf/x,groq:openai/y,openai/z' -> [(provider, model), ...]"""
    chain: Chain = []
    for raw in str(value or "").split(","):
        entry = raw.strip()
        if not entry:
            continue
        provider, _, model = entry.partition(":")
        if provider.strip().lower() in PROVIDERS and model.strip():
            chain.append((provider.strip().lower(), model.strip()))
        else:
            chain.append(("groq", entry))
    return chain


def load_plan(env: Mapping[str, str] | None = None) -> dict[str, Chain]:
    env = os.environ if env is None else env
    plan: dict[str, Chain] = {}
    for role in ROLES:
        chain = parse_chain(env.get(f"ELSA_CHAIN_{role.upper()}", ""))
        if chain:
            plan[role] = chain
    return plan


def build_llm(*, proxy_url: str | None = None, env: Mapping[str, str] | None = None):
    """Plain GroqProvider unless the user configured a plan."""
    plan = load_plan(env)
    if not plan:
        return GroqProvider(proxy_url=proxy_url)
    print("[models] role plan active: " + "; ".join(
        f"{role}=" + ">".join(f"{p}:{m}" for p, m in chain) for role, chain in plan.items()), flush=True)
    return MultiProvider(plan, proxy_url=proxy_url)


def _seconds_until_utc_midnight(now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(60.0, (midnight - now).total_seconds())


def cooldown_seconds(error: Exception, now: datetime | None = None) -> float:
    """How long to skip a candidate after this failure (0 = request-specific, retry freely)."""
    if isinstance(error, GroqRateLimitError):
        if getattr(error, "code", None) == "daily_limit":
            return _seconds_until_utc_midnight(now)
        advised = getattr(error, "retry_after_seconds", None)
        return min(float(advised), 300.0) if isinstance(advised, (int, float)) and advised > 0 else 30.0
    if isinstance(error, (GroqQuotaError, GroqAuthenticationError, GroqConfigurationError)):
        return 3600.0
    if isinstance(error, (GroqConnectionError,)):
        return 30.0
    if isinstance(error, GroqContextLengthError):
        return 0.0
    if isinstance(error, GroqAPIError) and (getattr(error, "status_code", None) or 0) >= 500:
        return 30.0
    return 0.0


class MultiProvider(GroqProvider):
    """Routes each call to a provider/model chosen by role, with failover.

    Subclasses GroqProvider because call sites only pass their `purpose` labels
    when `isinstance(llm, GroqProvider)`; those labels are how roles are told apart.
    """

    def __init__(
        self,
        plan: Mapping[str, Chain],
        *,
        proxy_url: str | None = None,
        backends: Mapping[str, Any] | None = None,
        backend_factory: Callable[[str], Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] | None = None,
    ):
        super().__init__(proxy_url=proxy_url)
        self.plan = {role: list(chain) for role, chain in plan.items()}
        self._backends: dict[str, Any] = dict(backends or {})
        self._factory = backend_factory or self._default_factory
        self._clock = clock
        self._wall_clock = wall_clock or (lambda: datetime.now(timezone.utc))
        self._cooldown_until: dict[tuple[str, str], float] = {}

    # ----- backends -----
    def _default_factory(self, name: str):
        if name == "cloudflare":
            # Never routed through the VPN/proxy: only Groq needs it.
            return CloudflareProvider(allow_image_upload=self.allow_image_upload)
        return GroqProvider(proxy_url=self.proxy_url, allow_image_upload=self.allow_image_upload)

    def _backend(self, name: str):
        if name not in self._backends:
            self._backends[name] = self._factory(name)
        return self._backends[name]

    # ----- planning -----
    @staticmethod
    def role_for(model: str, purpose: str | None) -> str:
        if purpose in PURPOSE_ROLE:
            return PURPOSE_ROLE[purpose]
        if model == ROUTER_MODEL:
            return "router"
        if model == VISION_MODEL:
            return "vision"
        return "chat"

    def candidates(self, role: str, model: str) -> Chain:
        return list(self.plan.get(role) or [("groq", model)])

    def _usable(self, chain: Chain) -> Chain:
        """Drop candidates in cooldown, but never the last one: something must be tried."""
        now = self._clock()
        live = [c for c in chain
                if self._cooldown_until.get(c, 0.0) <= now
                and self._cooldown_until.get((c[0], "*"), 0.0) <= now]
        return live or chain[-1:]

    def _cooling(self, candidate: tuple[str, str]) -> bool:
        now = self._clock()
        return (self._cooldown_until.get(candidate, 0.0) > now
                or self._cooldown_until.get((candidate[0], "*"), 0.0) > now)

    def _note_failure(self, candidate: tuple[str, str], error: Exception, role: str, following: Chain) -> None:
        seconds = cooldown_seconds(error, self._wall_clock())
        if seconds:
            # A daily allowance, quota or credential problem belongs to the whole
            # provider account, not to one model: skip all of its models.
            account_wide = (getattr(error, "code", None) == "daily_limit"
                            or isinstance(error, (GroqQuotaError, GroqAuthenticationError, GroqConfigurationError)))
            key = (candidate[0], "*") if account_wide else candidate
            self._cooldown_until[key] = self._clock() + seconds
        nxt = f"{following[0][0]}:{following[0][1]}" if following else "no fallback left"
        print(f"[models] role={role} {candidate[0]}:{candidate[1]} failed "
              f"({type(error).__name__}); cooldown={seconds:.0f}s -> {nxt}", flush=True)

    # ----- calls -----
    async def chat(self, model, messages, **kwargs) -> str:
        role = self.role_for(model, kwargs.get("purpose"))
        kwargs.setdefault("purpose", DEFAULT_PURPOSE.get(role, "chat"))
        chain = self._usable(self.candidates(role, model))
        for index, (provider, name) in enumerate(chain):
            if index < len(chain) - 1 and self._cooling((provider, name)):
                continue    # an earlier failure in this very call put it on cooldown
            try:
                return await self._backend(provider).chat(name, messages, **kwargs)
            except GroqPrivacyError:
                raise
            except FAILOVER_ERRORS as error:
                following = chain[index + 1:]
                self._note_failure((provider, name), error, role, following)
                if not following:
                    raise
        raise GroqAPIError("No model candidate is configured for this role.")  # pragma: no cover

    async def chat_stream(self, model, messages, **kwargs):
        role = self.role_for(model, kwargs.get("purpose"))
        kwargs.setdefault("purpose", DEFAULT_PURPOSE.get(role, "chat"))
        chain = self._usable(self.candidates(role, model))
        for index, (provider, name) in enumerate(chain):
            if index < len(chain) - 1 and self._cooling((provider, name)):
                continue
            started = False
            try:
                async for chunk in self._backend(provider).chat_stream(name, messages, **kwargs):
                    started = True
                    yield chunk
                return
            except GroqPrivacyError:
                raise
            except FAILOVER_ERRORS as error:
                following = chain[index + 1:]
                if started or not following:
                    # Text already reached the user (or nothing is left): do not splice answers.
                    if not started:
                        self._note_failure((provider, name), error, role, following)
                    raise
                self._note_failure((provider, name), error, role, following)

    async def transcribe(self, audio: bytes, **kwargs) -> str:
        return await self._backend("groq").transcribe(audio, **kwargs)

    # ----- housekeeping -----
    def usage_snapshot(self) -> dict:
        snapshot = dict(self._backends["groq"].usage_snapshot()) if "groq" in self._backends else {}
        for name, backend in self._backends.items():
            if name != "groq" and hasattr(backend, "usage_snapshot"):
                snapshot[name] = backend.usage_snapshot()
        return snapshot

    async def unload(self, model: str) -> None:
        return None

    async def close(self) -> None:
        await asyncio.gather(*(b.close() for b in self._backends.values() if hasattr(b, "close")),
                             return_exceptions=True)
        await super().close()
