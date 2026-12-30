"""In-process Groq admission control and usage telemetry.

Provider headers are authoritative observations, not guarantees: other clients
can consume the same organization quota. Request estimates are only hints.
No prompts, keys, responses, file contents or image payloads are logged.
"""
from __future__ import annotations

import asyncio
import math
import re
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import dataclass


class AdmissionDeferred(Exception):
    def __init__(self, reason: str, retry_after: float | None = None):
        super().__init__(reason)
        self.retry_after = retry_after


def duration_seconds(value) -> float | None:
    raw = str(value or "").strip().lower()
    if not raw:
        return None
    try:
        seconds = float(raw)
        return seconds if math.isfinite(seconds) and seconds >= 0 else None
    except ValueError:
        pass
    parts = re.findall(r"(\d+(?:\.\d+)?)(ms|[dhms])", raw)
    if not parts or "".join(n + unit for n, unit in parts) != raw:
        return None
    seconds = sum(float(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1, "ms": .001}[unit] for n, unit in parts)
    return seconds if math.isfinite(seconds) else None


def number(value) -> int | None:
    try:
        n = int(value)
        return n if n >= 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def estimate_input(messages: list[dict]) -> int:
    # Not a tokenizer. Count UTF-8 bytes conservatively, but never treat an
    # estimate as an actual usage measurement. Vision billing is unknown.
    total = 24
    for message in messages:
        content = message.get("content", "")
        if message.get("images") or not isinstance(content, str):
            return 0
        total += 12 + math.ceil(len(content.encode("utf-8")) / 2.8)
    return total


@dataclass
class Budget:
    limit: int | None = None
    fit_ceiling: int | None = None  # conservative ceiling learned after size rejection
    remaining: int | None = None
    reset: float = 0.0
    requests: int | None = None
    requests_reset: float = 0.0
    blocked_until: float = 0.0


class RateBudget:
    def __init__(self, *, clock=time.monotonic, sleep=asyncio.sleep):
        self.clock, self.sleep = clock, sleep
        self.budgets: dict[str, Budget] = defaultdict(Budget)
        self.locks: dict[str, asyncio.Lock] = {}
        self.background_tasks: dict[str, asyncio.Task] = {}
        self.foreground_waiters: dict[str, int] = defaultdict(int)
        self.stats: dict[tuple[str, str], dict[str, int]] = {}
        self.active_foreground = 0
        # Learned from real responses: the local byte-based estimate overshoots Persian text,
        # and Groq does not count cached prompt tokens against the limit.
        self.input_ratio: dict[str, float] = {}
        self.completion_ema: dict[str, float] = {}
        self._pending_estimate: dict[str, int] = {}

    def observe_headers(self, model: str, headers) -> None:
        now = self.clock()
        b = self.budgets[model]
        if "x-ratelimit-limit-tokens" in headers:
            b.limit = number(headers.get("x-ratelimit-limit-tokens"))
        # Groq documents these token headers as TPM, request headers as RPD.
        remaining = number(headers.get("x-ratelimit-remaining-tokens"))
        reset = duration_seconds(headers.get("x-ratelimit-reset-tokens"))
        b.remaining = remaining if reset is not None else None
        b.reset = now + reset if reset is not None else 0
        requests = number(headers.get("x-ratelimit-remaining-requests"))
        requests_reset = duration_seconds(headers.get("x-ratelimit-reset-requests"))
        b.requests = requests if requests_reset is not None else None
        b.requests_reset = now + requests_reset if requests_reset is not None else 0

    def throttle(self, model: str, seconds: float | None) -> None:
        if seconds is not None and math.isfinite(seconds) and seconds >= 0:
            b = self.budgets[model]
            b.blocked_until = max(b.blocked_until, self.clock() + seconds + .3)

    INPUT_RATIO_FLOOR = 0.45     # never trust the calibration below this share of the raw estimate
    OUTPUT_RESERVE_FLOOR = 512   # tokens always reserved for a reply at admission

    def scaled_input(self, model: str, estimated: int) -> int:
        return int(estimated * self.input_ratio.get(model, 1.0)) if estimated else 0

    def reserved_output(self, model: str, cap: int) -> int:
        """Admission reserve for the reply. The request still allows `cap` tokens; only
        the *waiting decision* uses a realistic size learned from earlier replies."""
        learned = self.completion_ema.get(model)
        if learned is None:
            return cap
        return min(cap, max(self.OUTPUT_RESERVE_FLOOR, int(learned * 2.5)))

    def _calibrate(self, model: str, prompt: float, cached: float, completion: float) -> None:
        estimate = self._pending_estimate.pop(model, 0)
        if estimate > 0 and prompt > 0:
            counted = max(0.0, prompt - cached)
            ratio = min(1.0, max(self.INPUT_RATIO_FLOOR, counted / estimate))
            old = self.input_ratio.get(model)
            self.input_ratio[model] = ratio if old is None else round(0.6 * old + 0.4 * ratio, 4)
        if completion >= 0:
            old = self.completion_ema.get(model)
            self.completion_ema[model] = completion if old is None else 0.7 * old + 0.3 * completion

    def usage(self, model: str, purpose: str, status: int, usage=None) -> None:
        key = (model, purpose)
        s = self.stats.setdefault(key, {"http_responses": 0, "http_errors": 0,
            "rate_limits": 0, "measured_responses": 0, "prompt_tokens": 0,
            "completion_tokens": 0, "total_tokens": 0})
        s["http_responses"] += 1
        s["http_errors"] += int(status >= 400)
        s["rate_limits"] += int(status == 429)
        if isinstance(usage, dict):
            p, c, t = (number(usage.get(k)) for k in ("prompt_tokens", "completion_tokens", "total_tokens"))
            if p is not None and c is not None:
                s["measured_responses"] += 1
                s["prompt_tokens"] += p
                s["completion_tokens"] += c
                s["total_tokens"] += t if t is not None else p + c
                details = usage.get("prompt_tokens_details")
                cached = number(details.get("cached_tokens")) if isinstance(details, dict) else None
                self._calibrate(model, p, cached or 0, c)
                extra = f" cached={cached}" if cached else ""
                print(f"[groq-usage] model={model} purpose={purpose} prompt={p}{extra} completion={c}", flush=True)

    def snapshot(self) -> dict:
        return {f"{model}:{purpose}": dict(stats) for (model, purpose), stats in self.stats.items()}

    @asynccontextmanager
    async def slot(self, model: str, messages: list[dict], *, background=False, preemptible=False, max_wait=60.0, estimated_output=512):
        lock = self.locks.setdefault(model, asyncio.Lock())
        current_task = asyncio.current_task()

        if background:
            # Background requests are opportunistic and must never hold up a
            # foreground turn. Refuse them if a foreground is active or queued.
            if lock.locked() or self.active_foreground or self.foreground_waiters[model]:
                raise AdmissionDeferred("background deferred")
            async with lock:
                if self.active_foreground or self.foreground_waiters[model]:
                    raise AdmissionDeferred("background deferred")
                if preemptible and current_task is not None:
                    self.background_tasks[model] = current_task
                try:
                    b = self.budgets[model]
                    now = self.clock()
                    estimated = estimate_input(messages)
                    self._pending_estimate[model] = estimated
                    needed = self.scaled_input(model, estimated) + self.reserved_output(model, estimated_output) if estimated else 0
                    window_open = b.reset > now
                    # Once the provider's window has elapsed the budget has refilled.
                    # Treating that as "unknown" starved background work for good.
                    remaining = b.remaining if window_open else (b.limit or None)
                    if b.requests == 0 and b.requests_reset > now:
                        raise AdmissionDeferred("daily request limit", b.requests_reset - now)
                    wait = max(0.0, b.blocked_until - now)
                    reserve = max(1024, int((b.limit or 0) * .4))
                    if not needed or remaining is None or remaining < needed + reserve or wait:
                        # Tell the caller when trying again can succeed (window reset).
                        retry_after = max(wait, (b.reset - now) + .5 if window_open else 0.0)
                        raise AdmissionDeferred("background deferred", retry_after or None)
                    yield
                finally:
                    if current_task is not None and self.background_tasks.get(model) is current_task:
                        self.background_tasks.pop(model, None)
            return

        # A foreground request takes priority over an in-flight preemptible
        # background appraisal. Cancelling it releases the shared per-model
        # lock; the caller is responsible for preserving/re-queuing its work.
        self.foreground_waiters[model] += 1
        background_task = self.background_tasks.get(model)
        if background_task is not None and not background_task.done():
            background_task.cancel()
        self.active_foreground += 1
        acquired = False
        try:
            async with lock:
                acquired = True
                self.foreground_waiters[model] -= 1
                b = self.budgets[model]
                now = self.clock()
                estimated = estimate_input(messages)
                self._pending_estimate[model] = estimated
                needed = self.scaled_input(model, estimated) + self.reserved_output(model, estimated_output) if estimated else 0
                remaining = b.remaining if b.reset > now else None
                if b.requests == 0 and b.requests_reset > now:
                    raise AdmissionDeferred("daily request limit", b.requests_reset - now)
                wait = max(0.0, b.blocked_until - now)
                if remaining is not None and b.limit and 0 < needed <= b.limit and remaining < needed:
                    wait = max(wait, b.reset - now + .3)
                # If the estimate is above the whole limit, waiting for a full
                # window cannot help. Let the server decide instead of looping.
                if wait > max_wait:
                    raise AdmissionDeferred("rate limit wait exceeds budget", wait)
                if wait:
                    print(f"[groq-budget] model={model} waiting={wait:.1f}s", flush=True)
                    await self.sleep(wait)
                yield
        finally:
            if not acquired:
                self.foreground_waiters[model] -= 1
            if self.foreground_waiters[model] <= 0:
                self.foreground_waiters.pop(model, None)
            self.active_foreground -= 1


def fit_request(messages, output, limit, purpose):
    """Fit estimated input + reserved output below the learned request ceiling.
    Chat may drop old complete turns; the router may discard optional older
    user-turn context if necessary. Never discard the active task, core rules,
    verified directory/tool state, planner evidence, or images.
    Estimates are not exact token counts.
    """
    fitted = list(messages)
    estimated = estimate_input(fitted)
    if not estimated:
        return fitted, min(output, max(256, limit // 4))
    reserve = max(256, min(512, limit // 8))
    budget = max(256, limit - reserve)
    if purpose == "chat":
        # Drop oldest complete user/assistant turns, not current input.
        while estimate_input(fitted) + min(output, 1024) > budget:
            positions = [i for i,m in enumerate(fitted) if m.get("role") != "system"]
            if len(positions) <= 2:
                break
            first, second = positions[:2]
            if fitted[first].get("role") == "user" and fitted[second].get("role") == "assistant":
                fitted = [m for i,m in enumerate(fitted) if i not in (first,second)]
            else:
                break
    if purpose == "router" and estimate_input(fitted) + min(output, 512) > budget:
        # The router explicitly distinguishes this optional historical note
        # from current user input, verified state and instruction messages.
        # If context is still too large, fail honestly rather than omit rules.
        fitted = [m for m in fitted if not (
            m.get("role") == "system" and str(m.get("content", "")).startswith(
                "Earlier user turns for conversational context only;"))]
    available = budget - estimate_input(fitted)
    return fitted, max(256, min(output, available))
