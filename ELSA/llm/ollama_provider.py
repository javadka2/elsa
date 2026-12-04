import json
from typing import Any

import httpx

from config import OLLAMA_URL


class OllamaError(RuntimeError):
    """Readable Ollama failure (server down, model missing, runtime error)."""


def _explain(model: str, status: int | None, body: str) -> str:
    detail = body.strip()
    try:
        detail = str(json.loads(body).get("error") or detail)
    except Exception:
        pass
    if status == 404 or "not found" in detail.lower():
        return f"Model '{model}' isn't installed. Run: ollama pull {model}"
    return f"Ollama error for '{model}': {detail or status}"


class OllamaProvider:
    def __init__(self):
        self.client = httpx.AsyncClient(
            base_url=OLLAMA_URL,
            timeout=httpx.Timeout(180.0, connect=5.0),
        )

    @staticmethod
    def _normalize_keep_alive(value: str | int | None) -> str | int | None:
        if value is None:
            return None

        if isinstance(value, int):
            return value

        stripped = value.strip()

        if stripped == "0":
            return 0

        return stripped

    def _payload(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        stream: bool,
        temperature: float,
        keep_alive: str | int | None,
        num_ctx: int | None,
        json_mode: bool = False,
    ) -> dict[str, Any]:
        options: dict[str, Any] = {"temperature": temperature}
        if num_ctx:
            options["num_ctx"] = num_ctx

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "options": options,
        }

        if json_mode:
            payload["format"] = "json"

        normalized_keep_alive = self._normalize_keep_alive(keep_alive)
        if normalized_keep_alive is not None:
            payload["keep_alive"] = normalized_keep_alive

        return payload

    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = False,
        temperature: float = 0.5,
        keep_alive: str | int | None = None,
        num_ctx: int | None = None,
    ) -> str:
        payload = self._payload(
            model,
            messages,
            stream=False,
            temperature=temperature,
            keep_alive=keep_alive,
            num_ctx=num_ctx,
            json_mode=json_mode,
        )

        try:
            response = await self.client.post("/api/chat", json=payload)
        except httpx.ConnectError as error:
            raise OllamaError(
                f"Can't reach Ollama at {OLLAMA_URL}. Is it running? (ollama serve)"
            ) from error

        if response.status_code >= 400:
            raise OllamaError(_explain(model, response.status_code, response.text))

        data = response.json()
        return data["message"]["content"]

    async def chat_stream(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.5,
        keep_alive: str | int | None = None,
        num_ctx: int | None = None,
    ):
        """Yield Ollama chat text as it is generated (NDJSON streaming)."""
        payload = self._payload(
            model,
            messages,
            stream=True,
            temperature=temperature,
            keep_alive=keep_alive,
            num_ctx=num_ctx,
        )

        try:
            async with self.client.stream(
                "POST",
                "/api/chat",
                json=payload,
            ) as response:
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", "replace")
                    raise OllamaError(_explain(model, response.status_code, body))

                async for line in response.aiter_lines():
                    if not line:
                        continue

                    data = json.loads(line)
                    if data.get("error"):
                        raise OllamaError(_explain(model, None, json.dumps(data)))

                    chunk = str((data.get("message") or {}).get("content") or "")
                    if chunk:
                        yield chunk
                    if data.get("done"):
                        break
        except httpx.ConnectError as error:
            raise OllamaError(
                f"Can't reach Ollama at {OLLAMA_URL}. Is it running? (ollama serve)"
            ) from error

    async def unload(self, model: str) -> None:
        """Best-effort immediate unload from Ollama RAM; model stays on disk."""
        if not model:
            return
        try:
            response = await self.client.post(
                "/api/chat",
                json={
                    "model": model,
                    "messages": [],
                    "stream": False,
                    "keep_alive": 0,
                },
            )
            response.raise_for_status()
        except Exception:
            pass

    async def close(self):
        await self.client.aclose()
