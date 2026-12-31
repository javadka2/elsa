"""Groq Cloud chat provider implementing ELSA's existing LLM interface.

No automatic fallback is performed. API, authentication, quota, and network
failures are surfaced to ELSA so it can report the real state to the user.
"""
from __future__ import annotations

import os
import uuid

import asyncio
import json
import time
import math
import re
from typing import Any

import httpx

from config import (
    GROQ_API_BASE_URL,
    GROQ_ALLOW_IMAGE_UPLOAD,
    GROQ_CHAT_MAX_COMPLETION_TOKENS,
    GROQ_EXPERT_MAX_COMPLETION_TOKENS,
    GROQ_ROUTER_MAX_COMPLETION_TOKENS,
    GROQ_TIMEOUT_SECONDS,
    GROQ_RATE_MAX_WAIT_SECONDS,
    GROQ_INITIAL_REQUEST_BUDGET,
    GROQ_APP_MAX_COMPLETION_TOKENS,
    GROQ_SUMMARY_MAX_COMPLETION_TOKENS,
    GROQ_VISION_MAX_COMPLETION_TOKENS,
    CHAT_MODEL,
    EXPERT_MODEL,
    ROUTER_MODEL,
    VISION_MODEL,
)
from llm.credentials import get_groq_api_key
from llm.rate_budget import RateBudget, AdmissionDeferred, fit_request, estimate_input


class GroqError(RuntimeError):
    """Base class for readable Groq failures."""


class GroqConfigurationError(GroqError):
    pass


class GroqAuthenticationError(GroqError):
    pass


class GroqRateLimitError(GroqError):
    """Temporary request/token throttling. retry_after_seconds is advisory."""

    def __init__(self, message: str, *, retry_after_seconds: float | None = None, code: str | None = None):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
        self.code = code


class GroqQuotaError(GroqError):
    """The account/project has exhausted its API quota or billing allowance."""

    def __init__(self, message: str, *, code: str | None = None):
        super().__init__(message)
        self.code = code


class GroqContextLengthError(GroqError):
    pass


class GroqRequestBudgetError(GroqContextLengthError):
    def __init__(self, limit: int, *, local_estimate: bool = False):
        super().__init__(f"Request exceeds Groq single-request token budget ({limit}).")
        self.limit = limit
        self.local_estimate = local_estimate


class GroqConnectionError(GroqError):
    pass


class GroqPrivacyError(GroqError):
    pass


class GroqAPIError(GroqError):
    pass


class GroqEmptyResponseError(GroqAPIError):
    """The stream finished without any answer text (often an error hidden in the stream,
    or the whole output budget spent on reasoning)."""


class GroqToolCallError(GroqAPIError):
    """gpt-oss tried to call a tool (browser/search/python) although this chat has none.
    Groq answers HTTP 400 "Tool choice is none, but model called a tool". It is
    intermittent and mostly happens on "where is / find / look up" style questions."""


class GroqInvalidJSONError(GroqAPIError):
    """JSON mode produced output Groq itself rejected (HTTP 400 json_validate_failed).

    This is intermittent with the gpt-oss models and is not a service outage, so
    callers that only need a best-effort JSON answer (the router) can retry once
    and then fall back instead of showing the user an API error."""


def _with_status(error: "GroqError", status: int) -> "GroqError":
    error.status_code = status
    return error


class GroqProvider:
    """OpenAI-compatible Groq Chat Completions client using existing httpx."""

    is_remote = True

    def __init__(
        self,
        api_key: str | None = None,
        *,
        client: httpx.AsyncClient | None = None,
        transport: Any = None,
        proxy_url: str | None = None,
        allow_image_upload: bool | None = None,
    ):
        # Credential lookup is lazy so importing the engine and running offline
        # tests never requires a real API key.
        self._budget = RateBudget()
        self._api_key = api_key
        self._client = client
        self._transport = transport
        self.proxy_url = (proxy_url or "").strip() or None
        self.allow_image_upload = (
            GROQ_ALLOW_IMAGE_UPLOAD if allow_image_upload is None else bool(allow_image_upload)
        )

    def _rate_budget(self) -> RateBudget:
        # Lazy fallback also supports the existing offline fake providers.
        if not hasattr(self, "_budget"):
            self._budget = RateBudget()
        return self._budget

    def usage_snapshot(self) -> dict:
        """Actual API-reported usage since this provider started (not billing)."""
        return self._rate_budget().snapshot()

    # Hooks so other OpenAI-compatible providers (Cloudflare) reuse the same client,
    # retry and error handling while talking to their own endpoint with their own key.
    def _client_base_url(self) -> str:
        return GROQ_API_BASE_URL

    def _client_api_key(self) -> str:
        try:
            return self._api_key or get_groq_api_key()
        except Exception as error:
            from llm.credentials import GroqCredentialError
            if isinstance(error, GroqCredentialError):
                raise GroqConfigurationError(str(error)) from error
            raise

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            key = self._client_api_key()
            client_options: dict[str, Any] = {
                "base_url": self._client_base_url(),
                "headers": {
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                "timeout": httpx.Timeout(GROQ_TIMEOUT_SECONDS, connect=10.0),
            }
            if self.proxy_url:
                # Only the LLM providers receive this proxy. Never set global proxy
                # environment variables, so browser/YouTube traffic is untouched.
                client_options["proxy"] = self.proxy_url
                client_options["trust_env"] = False
            if self._transport is not None:
                client_options["transport"] = self._transport
            self._client = httpx.AsyncClient(**client_options)
        return self._client

    STT_MODEL = os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo").strip() or "whisper-large-v3-turbo"

    async def transcribe(self, audio: bytes, *, language: str | None = None,
                         model: str | None = None, filename: str = "speech.wav") -> str:
        """Speech to text with Groq Whisper (OpenAI-compatible endpoint).

        Same client, key and VPN proxy as chat. Fails fast (short timeout, no retry):
        the caller falls back to a local model, and waiting here would delay the user.
        """
        boundary = "----elsa" + uuid.uuid4().hex
        fields = {"model": model or self.STT_MODEL, "response_format": "json", "temperature": "0"}
        if language:
            fields["language"] = language
        parts = [
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
            for name, value in fields.items()
        ]
        parts.append(
            (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
             "Content-Type: audio/wav\r\n\r\n").encode() + bytes(audio) + f"\r\n--{boundary}--\r\n".encode()
        )
        try:
            response = await self._get_client().post(
                "/audio/transcriptions",
                content=b"".join(parts),
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                timeout=httpx.Timeout(20.0, connect=8.0),
            )
        except GroqError:
            raise
        except Exception as error:
            if error.__class__.__module__.startswith("httpx"):
                raise self._connection_error(error) from error
            raise
        if response.status_code >= 400:
            raise self._error_from_response(response.status_code, response.text, response.headers)
        try:
            return str(response.json().get("text") or "").strip()
        except (ValueError, AttributeError) as error:
            raise GroqAPIError("Groq returned an invalid transcription response.") from error

    @staticmethod
    def _normalize_messages(
        messages: list[dict[str, Any]],
        *,
        allow_image_upload: bool,
    ) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for original in messages:
            message = dict(original)
            images = message.pop("images", None)
            content = message.get("content", "")

            if images:
                if not allow_image_upload:
                    raise GroqPrivacyError(
                        "ارسال تصویر به Groq غیرفعال است. برای فعال‌سازی آگاهانه، "
                        "GROQ_ALLOW_IMAGE_UPLOAD=true را در فایل ELSA/.env قرار بده."
                    )
                image_values = images if isinstance(images, (list, tuple)) else [images]
                parts: list[dict[str, Any]] = [{"type": "text", "text": str(content)}]
                for image in image_values:
                    value = str(image).strip()
                    if not value:
                        continue
                    if value.startswith(("https://", "http://", "data:")):
                        url = value
                    else:
                        url = f"data:image/jpeg;base64,{value}"
                    parts.append({"type": "image_url", "image_url": {"url": url}})
                message["content"] = parts
            elif isinstance(content, list):
                contains_image = any(
                    isinstance(part, dict) and part.get("type") in {"image_url", "input_image"}
                    for part in content
                )
                if contains_image and not allow_image_upload:
                    raise GroqPrivacyError(
                        "ارسال تصویر به Groq غیرفعال است. برای فعال‌سازی آگاهانه، "
                        "GROQ_ALLOW_IMAGE_UPLOAD=true را در فایل ELSA/.env قرار بده."
                    )
            normalized.append(message)
        return normalized

    @staticmethod
    def _max_completion_tokens(model: str) -> int:
        if model == ROUTER_MODEL:
            return GROQ_ROUTER_MAX_COMPLETION_TOKENS
        if model == EXPERT_MODEL:
            return GROQ_EXPERT_MAX_COMPLETION_TOKENS
        if model == VISION_MODEL:
            return GROQ_VISION_MAX_COMPLETION_TOKENS
        return GROQ_CHAT_MAX_COMPLETION_TOKENS

    @staticmethod
    def _reasoning_effort(model: str) -> str | None:
        # Groq documents low/medium/high for GPT-OSS. Keep the router quick,
        # normal answers balanced, and explicit expert rewrites more deliberate.
        if not model.startswith("openai/gpt-oss-"):
            return None
        if model == ROUTER_MODEL:
            return "low"
        # Chat and expert currently share GPT-OSS 120B, so keep one consistent
        # effort level rather than guessing the role from an identical model ID.
        return "medium"

    def _fit_budget(self, model, messages, purpose):
        output = self._max_completion_tokens(model)
        if purpose == "router":
            output = min(output, 768)
        if purpose == "chat":
            output = GROQ_CHAT_MAX_COMPLETION_TOKENS
        elif purpose == "expert":
            output = GROQ_EXPERT_MAX_COMPLETION_TOKENS
        if purpose == "app_agent":
            output = min(output, GROQ_APP_MAX_COMPLETION_TOKENS)
        elif purpose == "emotion":
            output = min(output, 384)
        elif purpose == "summary":
            output = min(output, GROQ_SUMMARY_MAX_COMPLETION_TOKENS)
        elif purpose == "web_search":
            output = min(output, 1536)
        budget = self._rate_budget().budgets[model]
        limit = budget.limit or GROQ_INITIAL_REQUEST_BUDGET
        fit_limit = min(limit, budget.fit_ceiling or limit)
        fitted, cap = fit_request(messages, output, fit_limit, purpose)
        estimated = estimate_input(fitted)
        if estimated and estimated + cap > fit_limit:
            print(f"[groq-budget] local estimate rejected model={model} purpose={purpose} input_estimate={estimated} output_cap={cap} ceiling={fit_limit}", flush=True)
            raise GroqRequestBudgetError(limit, local_estimate=True)
        return fitted, cap

    def _payload(
        self,
        model: str,
        messages: list[dict[str, Any]],
        *,
        stream: bool,
        temperature: float,
        json_mode: bool = False,
        purpose: str = "chat",
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": self._normalize_messages(
                messages,
                allow_image_upload=self.allow_image_upload,
            ),
            "stream": stream,
            "temperature": min(2.0, max(0.0000001, float(temperature))),
            "max_completion_tokens": self._max_completion_tokens(model),
        }
        fitted, cap = self._fit_budget(model, messages, purpose)
        payload["messages"] = self._normalize_messages(fitted, allow_image_upload=self.allow_image_upload)
        payload["max_completion_tokens"] = cap
        effort = self._reasoning_effort(model)
        if effort and purpose in {"app_agent", "emotion", "summary", "web_search"}:
            effort = "low"
        if effort:
            payload["reasoning_effort"] = effort
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        return payload

    @staticmethod
    def _error_from_response(
        status: int,
        body: str,
        headers: Any = None,
    ) -> GroqError:
        detail = body.strip()
        error_code = ""
        error_type = ""
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                error = parsed.get("error", parsed)
                if isinstance(error, dict):
                    detail = str(error.get("message") or error.get("code") or detail)
                    error_code = str(error.get("code") or "").strip().lower()
                    error_type = str(error.get("type") or "").strip().lower()
                else:
                    detail = str(error or detail)
        except Exception:
            pass

        lowered = detail.lower()
        if status in {401, 403}:
            return GroqAuthenticationError(
                "Groq authentication failed. Check the API key saved in macOS Keychain."
            )
        if status in {400, 413, 429} and "too large" in lowered and ("tokens per minute" in lowered or "(tpm)" in lowered):
            limit = re.search(r"\blimit\s+([\d,]+)", lowered)
            if limit:
                return GroqRequestBudgetError(int(limit.group(1).replace(",", "")))
        if status == 429:
            quota_codes = {
                "insufficient_quota", "billing_hard_limit_reached", "quota_exceeded",
            }
            quota_markers = (
                "exceeded your current quota",
                "check your plan and billing",
                "billing hard limit",
            )
            if error_code in quota_codes or error_type in quota_codes or any(
                marker in lowered for marker in quota_markers
            ):
                return GroqQuotaError(
                    "Groq account quota or billing allowance is exhausted.",
                    code=error_code or error_type or "insufficient_quota",
                )

            retry_after_seconds = None
            if headers is not None:
                raw_retry_after = str(headers.get("retry-after") or "").strip()
                if raw_retry_after:
                    try:
                        retry_after_seconds = max(0.0, float(raw_retry_after))
                    except ValueError:
                        # Retry-After may also be an HTTP date. Parse it without
                        # making assumptions about the user's local timezone.
                        try:
                            from email.utils import parsedate_to_datetime
                            from datetime import datetime, timezone
                            retry_at = parsedate_to_datetime(raw_retry_after)
                            if retry_at.tzinfo is None:
                                retry_at = retry_at.replace(tzinfo=timezone.utc)
                            retry_after_seconds = max(
                                0.0, (retry_at - datetime.now(timezone.utc)).total_seconds()
                            )
                        except (TypeError, ValueError, OverflowError):
                            retry_after_seconds = None
            daily = any(marker in lowered for marker in ("tokens per day", "requests per day", "daily token", "daily request"))
            if retry_after_seconds is not None and not math.isfinite(retry_after_seconds):
                retry_after_seconds = None
            return GroqRateLimitError(
                "Groq daily limit reached." if daily else "Groq temporarily throttled this request.",
                retry_after_seconds=retry_after_seconds,
                code="daily_limit" if daily else error_code or error_type or "rate_limit_exceeded",
            )
        if status == 404:
            return _with_status(GroqAPIError(f"Groq model or endpoint was not found: {detail[:500]}"), status)
        if (
            error_code == "tool_use_failed"
            or error_type == "tool_use_failed"
            or ("tool choice is none" in lowered and "called a tool" in lowered)
        ):
            return _with_status(
                GroqToolCallError("The model tried to call a tool that does not exist in this chat."), status
            )
        if error_code == "json_validate_failed" or error_type == "json_validate_failed":
            return GroqInvalidJSONError(
                "Groq could not produce valid JSON for this request. Please try again."
            )
        if status in {400, 413} and any(
            marker in lowered
            for marker in (
                "context length", "context window", "context_length", "too large",
                "maximum length", "reduce the length",
            )
        ):
            return GroqContextLengthError(
                f"Groq rejected the request size/context: {detail[:700]}"
            )
        if status >= 500:
            return _with_status(GroqAPIError(f"Groq service error ({status}): {detail[:500]}"), status)
        return _with_status(GroqAPIError(f"Groq API error ({status}): {detail[:700]}"), status)

    @staticmethod
    def _connection_error(error: Exception) -> GroqConnectionError:
        name = error.__class__.__name__.lower()
        if "timeout" in name:
            return GroqConnectionError(
                "Groq request timed out. Check the internet connection and try again."
            )
        return GroqConnectionError(
            "ELSA could not reach Groq. Check the internet connection; no local-model fallback was attempted."
        )

    async def _chat_once(
        self,
        model: str,
        messages: list[dict[str, Any]],
        *,
        json_mode: bool = False,
        temperature: float = 0.5,
        keep_alive: str | int | None = None,
        num_ctx: int | None = None,
        purpose: str = "chat",
    ) -> str:
        # keep_alive and num_ctx remain accepted for drop-in compatibility with
        # the previous Ollama interface; they are not meaningful for cloud APIs.
        payload = self._payload(
            model,
            messages,
            stream=False,
            temperature=temperature,
            json_mode=json_mode,
            purpose=purpose,
        )
        try:
            response = await self._get_client().post("/chat/completions", json=payload)
        except GroqError:
            raise
        except Exception as error:
            if error.__class__.__module__.startswith("httpx"):
                raise self._connection_error(error) from error
            raise

        budget = self._rate_budget()
        budget.observe_headers(model, response.headers)
        if response.status_code >= 400:
            budget.usage(model, purpose, response.status_code)
            raise self._error_from_response(response.status_code, response.text, response.headers)

        try:
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("Completion response must be an object")
            budget.usage(model, purpose, response.status_code, data.get("usage"))
            choices = data.get("choices") or []
            message = choices[0].get("message") if choices else None
            content = message.get("content") if isinstance(message, dict) else None
        except (ValueError, KeyError, TypeError, IndexError) as error:
            raise GroqAPIError("Groq returned an invalid chat-completion response.") from error
        return str(content or "")

    async def _chat_stream_once(
        self,
        model: str,
        messages: list[dict[str, Any]],
        *,
        temperature: float = 0.5,
        keep_alive: str | int | None = None,
        num_ctx: int | None = None,
        purpose: str = "chat",
    ):
        payload = self._payload(
            model,
            messages,
            stream=True,
            temperature=temperature,
            purpose=purpose,
        )
        try:
            async with self._get_client().stream(
                "POST", "/chat/completions", json=payload
            ) as response:
                budget = self._rate_budget()
                budget.observe_headers(model, response.headers)
                if response.status_code >= 400:
                    budget.usage(model, purpose, response.status_code)
                    body = (await response.aread()).decode("utf-8", "replace")
                    raise self._error_from_response(
                        response.status_code, body, response.headers
                    )

                produced = False
                finish_reason = None
                usage = None
                try:
                    async for line in response.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data_text = line[5:].strip()
                        if data_text == "[DONE]":
                            break
                        try:
                            data = json.loads(data_text)
                        except json.JSONDecodeError as error:
                            raise GroqAPIError("Groq returned an invalid streaming event.") from error
                        if isinstance(data, dict) and data.get("error"):
                            # Groq can fail AFTER sending 200 OK: the error arrives as an event.
                            raise self._stream_error(data["error"])
                        if isinstance(data, dict):
                            extra = data.get("x_groq")
                            reported = data.get("usage") or (extra.get("usage") if isinstance(extra, dict) else None)
                            if isinstance(reported, dict):
                                usage = reported
                        if not isinstance(data, dict):
                            raise GroqAPIError("Groq returned an invalid streaming event.")
                        choices = data.get("choices") or []
                        if not choices:
                            continue
                        finish_reason = choices[0].get("finish_reason") or finish_reason
                        delta = choices[0].get("delta") or {}
                        chunk = delta.get("content")
                        if chunk:
                            produced = True
                            yield str(chunk)
                finally:
                    budget.usage(model, purpose, response.status_code, usage)
                if not produced:
                    raise GroqEmptyResponseError(
                        f"Groq returned no answer text (finish_reason={finish_reason or 'none'})."
                    )
        except GroqError:
            raise
        except Exception as error:
            if error.__class__.__module__.startswith("httpx"):
                raise self._connection_error(error) from error
            raise

    @classmethod
    def _stream_error(cls, error: Any) -> "GroqError":
        if not isinstance(error, dict):
            error = {"message": str(error)}
        code = str(error.get("code") or "").lower()
        kind = str(error.get("type") or "").lower()
        message = str(error.get("message") or "").lower()
        if "rate_limit" in code or "rate_limit" in kind or "rate limit" in message:
            status = 429
        else:
            try:
                status = int(error.get("status_code") or 500)
            except (TypeError, ValueError):
                status = 500
        return cls._error_from_response(status, json.dumps({"error": error}), None)

    # Short throttles (RPM/TPM) and transient failures (5xx, connection drops, empty
    # streams) are retried automatically BEFORE any text reaches the user. Long waits
    # (daily limits), bad requests and authentication problems are reported at once.
    AUTO_RETRY_MAX_WAIT_SECONDS = GROQ_RATE_MAX_WAIT_SECONDS
    TRANSIENT_RETRY_DELAYS = (0.8, 2.0)

    @classmethod
    def _short_wait(cls, error: "GroqRateLimitError") -> float | None:
        wait = getattr(error, "retry_after_seconds", None)
        if error.code == "daily_limit" or wait is None or wait + .3 > cls.AUTO_RETRY_MAX_WAIT_SECONDS:
            return None
        return wait + 0.3

    NO_TOOLS_NOTE = (
        "You have no tools in this conversation: no browser, no web search, no code execution, "
        "no functions. Never try to call one. Answer directly in plain text, using only the "
        "conversation and the context you were given (or the exact JSON format already requested). "
        "If you cannot find or know something, say so plainly."
    )

    @classmethod
    def _with_no_tools_note(cls, messages: list) -> list:
        if any(isinstance(m, dict) and m.get("content") == cls.NO_TOOLS_NOTE for m in messages):
            return messages
        return list(messages) + [{"role": "system", "content": cls.NO_TOOLS_NOTE}]

    @classmethod
    def _retry_wait(cls, error: "GroqError", attempt: int, *, allow_empty: bool) -> float | None:
        if isinstance(error, GroqToolCallError):
            return 0.3 if attempt < 2 else None
        if isinstance(error, GroqRateLimitError):
            return cls._short_wait(error) if attempt < 2 else None
        transient = (
            isinstance(error, GroqConnectionError)
            or (allow_empty and isinstance(error, GroqEmptyResponseError))
            or (isinstance(error, GroqAPIError) and getattr(error, "status_code", 0) >= 500)
        )
        if transient and attempt < len(cls.TRANSIENT_RETRY_DELAYS):
            return cls.TRANSIENT_RETRY_DELAYS[attempt]
        return None

    @staticmethod
    def _log_failure(error: "GroqError", note: str = "") -> None:
        # Never include the request or the key; the error text carries Groq's own message.
        print(f"[groq] {type(error).__name__}: {str(error)[:400]}{note}", flush=True)

    @staticmethod
    def _admission_error(error: AdmissionDeferred) -> GroqRateLimitError:
        return GroqRateLimitError(str(error), retry_after_seconds=error.retry_after,
                                  code="daily_limit" if str(error) == "daily request limit" else "admission_deferred")

    def _purpose(self, model: str, purpose: str | None) -> str:
        # Explicit role labels avoid confusing Chat and Expert sharing a model.
        if purpose in {"router", "chat", "expert", "vision", "app_agent", "emotion", "summary", "search", "web_search"}:
            return purpose
        return "router" if model == ROUTER_MODEL else "vision" if model == VISION_MODEL else "chat"

    async def chat(self, model, messages, **kwargs) -> str:
        purpose = self._purpose(model, kwargs.pop("purpose", None))
        background = purpose in {"emotion", "summary"}
        budget = self._rate_budget()
        attempt = 0
        wait_spent = 0.0
        resized = False
        while True:
            rate_retry = False
            try:
                started = time.monotonic()
                fitted, output_cap = self._fit_budget(model, messages, purpose)
                async with budget.slot(model, fitted, background=background,
                                       preemptible=(purpose == "emotion"),
                                       max_wait=max(0.0, self.AUTO_RETRY_MAX_WAIT_SECONDS - wait_spent),
                                       estimated_output=output_cap):
                    wait_spent += time.monotonic() - started
                    try:
                        return await self._chat_once(model, messages, purpose=purpose, **kwargs)
                    except GroqRateLimitError as error:
                        budget.throttle(model, error.retry_after_seconds)
                        raise
            except AdmissionDeferred as error:
                raise self._admission_error(error) from error
            except GroqRequestBudgetError as error:
                if resized or background or error.local_estimate:
                    raise
                budget.budgets[model].limit = error.limit
                budget.budgets[model].fit_ceiling = max(512, int(error.limit * .7))
                resized = True
                continue
            except GroqError as error:
                wait = None if background else self._retry_wait(error, attempt, allow_empty=False)
                # A planner/router tool-use failure is a formatting error, not
                # permission to repeatedly resend the same expensive prompt.
                if purpose in {"router", "app_agent", "web_search"} and isinstance(error, GroqToolCallError) and attempt >= 1:
                    wait = None
                rate_retry = isinstance(error, GroqRateLimitError)
                if wait is None or (rate_retry and wait_spent + wait > self.AUTO_RETRY_MAX_WAIT_SECONDS):
                    self._log_failure(error)
                    raise
                self._log_failure(error, f" -> retrying in {wait:.1f}s")
                if isinstance(error, GroqToolCallError):
                    messages = self._with_no_tools_note(messages)
            attempt += 1
            # A known rate throttle is already in the shared admission budget.
            # Let the next slot wait once; do not sleep twice.
            if not rate_retry:
                await asyncio.sleep(wait)

    async def chat_stream(self, model, messages, **kwargs):
        purpose = self._purpose(model, kwargs.pop("purpose", None))
        budget = self._rate_budget()
        attempt = 0
        wait_spent = 0.0
        resized = False
        while True:
            yielded = False
            rate_retry = False
            try:
                started = time.monotonic()
                fitted, output_cap = self._fit_budget(model, messages, purpose)
                async with budget.slot(model, fitted, max_wait=max(0.0, self.AUTO_RETRY_MAX_WAIT_SECONDS - wait_spent),
                                       estimated_output=output_cap):
                    wait_spent += time.monotonic() - started
                    try:
                        async for chunk in self._chat_stream_once(model, messages, purpose=purpose, **kwargs):
                            yielded = True
                            yield chunk
                        return
                    except GroqRateLimitError as error:
                        budget.throttle(model, error.retry_after_seconds)
                        raise
            except AdmissionDeferred as error:
                raise self._admission_error(error) from error
            except GroqRequestBudgetError as error:
                if resized or yielded or error.local_estimate:
                    raise
                budget.budgets[model].limit = error.limit
                budget.budgets[model].fit_ceiling = max(512, int(error.limit * .7))
                resized = True
                continue
            except GroqError as error:
                wait = None if yielded else self._retry_wait(error, attempt, allow_empty=True)
                rate_retry = isinstance(error, GroqRateLimitError)
                if wait is None or (rate_retry and wait_spent + wait > self.AUTO_RETRY_MAX_WAIT_SECONDS):
                    self._log_failure(error)
                    raise
                self._log_failure(error, f" -> retrying in {wait:.1f}s")
                if isinstance(error, GroqToolCallError):
                    messages = self._with_no_tools_note(messages)
            attempt += 1
            if not rate_retry:
                await asyncio.sleep(wait)

    async def unload(self, model: str) -> None:
        """Cloud models are not resident in the Mac's RAM; nothing to unload."""
        return None

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
