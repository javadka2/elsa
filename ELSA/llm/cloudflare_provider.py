"""Cloudflare Workers AI through its OpenAI-compatible chat endpoint.

Reuses GroqProvider's client, retry, streaming and error handling (the wire
format is the same) and only changes what differs: endpoint, credentials,
a few payload fields and the wording/classification of Cloudflare errors.

Free plan: 10,000 neurons per day shared by every model, so ELSA treats a
daily-allocation error as "this provider is empty until 00:00 UTC".
"""
from __future__ import annotations

from typing import Any

from llm.cloudflare_credentials import CloudflareCredentialError, get_cloudflare_credentials
from llm.groq_provider import (
    GroqAuthenticationError,
    GroqConfigurationError,
    GroqProvider,
    GroqRateLimitError,
)

CLOUDFLARE_JSON_HINT = "Return only one valid JSON object. No markdown fences and no commentary."


class CloudflareProvider(GroqProvider):
    def __init__(self, *args, proxy_url: str | None = None, **kwargs):
        # Only Groq goes through the VPN/proxy. Cloudflare is reached directly,
        # so a proxy URL passed in by mistake is deliberately discarded.
        super().__init__(*args, proxy_url=None, **kwargs)

    def _client_base_url(self) -> str:
        account_id, _token = self._credentials()
        return f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1"

    def _client_api_key(self) -> str:
        return self._credentials()[1]

    def _credentials(self) -> tuple[str, str]:
        try:
            return get_cloudflare_credentials()
        except CloudflareCredentialError as error:
            raise GroqConfigurationError(str(error)) from error

    @staticmethod
    def _reasoning_effort(model: str) -> str | None:
        return None   # Cloudflare models do not take Groq's reasoning_effort field

    def _payload(self, model, messages, *, stream, temperature, json_mode=False, purpose="chat") -> dict[str, Any]:
        wants_json = json_mode
        payload = super()._payload(
            model, messages, stream=stream, temperature=temperature,
            json_mode=False, purpose=purpose,
        )
        # The benchmark-proven field name for Workers AI is max_tokens.
        payload["max_tokens"] = payload.pop("max_completion_tokens")
        payload.pop("reasoning_effort", None)
        if wants_json:
            # Not every Workers AI model honours response_format, so ask in words.
            payload["messages"] = [*payload["messages"], {"role": "system", "content": CLOUDFLARE_JSON_HINT}]
        return payload

    @staticmethod
    def _error_from_response(status: int, body: str, headers: Any = None):
        lowered = str(body or "").lower()
        if status in {401, 403}:
            return GroqAuthenticationError(
                "Cloudflare authentication failed. Check CLOUDFLARE_API_TOKEN and its Workers AI permission."
            )
        if status == 429 and ("neuron" in lowered or "daily free allocation" in lowered or "daily" in lowered):
            return GroqRateLimitError(
                "Cloudflare daily free allocation is used up.", retry_after_seconds=None, code="daily_limit")
        return GroqProvider._error_from_response(status, body, headers)
