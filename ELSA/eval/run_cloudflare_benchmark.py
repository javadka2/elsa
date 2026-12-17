#!/usr/bin/env python3
"""Run a small, isolated Cloudflare Workers AI benchmark for ELSA.

This runner never imports or changes ELSA's production provider, router, config,
conversation engine, browser, or macOS app automation. Tool calls are scored
but never executed. Live requests require the explicit --live flag.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import binascii
import json
import math
import os
import re
import struct
import sys
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

HERE = Path(__file__).resolve().parent
CASES_PATH = HERE / "cloudflare_model_cases.jsonl"
QUALIFICATION_CASES_PATH = HERE / "cloudflare_qualification_cases.jsonl"
QUALIFICATION_SUITES = ("router", "summary", "reasoning")

MODEL_SPECS: dict[str, dict[str, Any]] = {
    "glm": {
        "id": "@cf/zai-org/glm-4.7-flash",
        "label": "GLM-4.7 Flash",
        "input_neurons_per_million": 5500,
        "output_neurons_per_million": 36400,
        "vision": False,
    },
    "gemma": {
        "id": "@cf/google/gemma-4-26b-a4b-it",
        "label": "Gemma 4 26B A4B",
        "input_neurons_per_million": 9091,
        "output_neurons_per_million": 27273,
        "vision": True,
    },
    "granite": {
        "id": "@cf/ibm-granite/granite-4.0-h-micro",
        "label": "Granite 4.0 H Micro",
        "input_neurons_per_million": 1542,
        "output_neurons_per_million": 10158,
        "vision": False,
    },
}
MODEL_ALIASES = {spec["id"]: key for key, spec in MODEL_SPECS.items()}
SUITES = ("chat", "router", "reasoning", "vision")
DEFAULT_MODELS = ("glm", "gemma", "granite")
DEFAULT_LIMIT = 3
DEFAULT_NEURON_BUDGET = 2000

# Model rates are based on Cloudflare's published Workers AI pricing page
# (checked 2026-12-14). Keep the dashboard as the source of truth.
TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    "app_do": {
        "type": "function",
        "function": {
            "name": "app_do",
            "description": "Plan a requested action in a named macOS application. Do not execute it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app": {"type": "string", "description": "Application name"},
                    "request": {"type": "string", "description": "The requested action, preserving names and details"},
                },
                "required": ["app", "request"],
                "additionalProperties": False,
            },
        },
    },
    "web_search": {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search public web pages for current information. Do not perform the search here.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    "ask_document": {
        "type": "function",
        "function": {
            "name": "ask_document",
            "description": "Answer a question using a named local document. Do not open the file here.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_name": {"type": "string"},
                    "question": {"type": "string"},
                },
                "required": ["file_name", "question"],
                "additionalProperties": False,
            },
        },
    },
}


class CloudflareAPIError(RuntimeError):
    def __init__(self, status: int, message: str, code: str | int | None = None):
        super().__init__(message)
        self.status = status
        self.code = str(code) if code is not None else None


def load_cases(path: Path = CASES_PATH) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"{path.name}:{line_no}: {error}") from error
        if not isinstance(item, dict):
            raise ValueError(f"{path.name}:{line_no}: each case must be a JSON object")
        cases.append(item)
    return cases


def validate_cases(cases: list[dict[str, Any]], suites: tuple[str, ...] = SUITES) -> None:
    seen: set[str] = set()
    for case in cases:
        case_id = str(case.get("id") or "")
        suite = case.get("suite")
        if not case_id or case_id in seen:
            raise ValueError(f"Missing or duplicate case id: {case_id!r}")
        seen.add(case_id)
        if suite not in suites:
            raise ValueError(f"{case_id}: unsupported suite {suite!r}")
        if not isinstance(case.get("messages"), list) or not case["messages"]:
            raise ValueError(f"{case_id}: messages must be a non-empty list")
        tool_names = set(case.get("tools") or [])
        unknown_tools = tool_names - set(TOOL_SCHEMAS)
        if unknown_tools:
            raise ValueError(f"{case_id}: unknown tools {sorted(unknown_tools)}")
        if case.get("expect_tool") and case["expect_tool"] not in tool_names:
            raise ValueError(f"{case_id}: expect_tool must be present in tools")
        if case.get("image") not in (None, "synthetic_shapes"):
            raise ValueError(f"{case_id}: unsupported image fixture")
    missing = set(suites) - {case["suite"] for case in cases}
    if missing:
        raise ValueError("Missing benchmark suites: " + ", ".join(sorted(missing)))


def estimate_neurons(model_key: str, input_tokens: int, output_tokens: int) -> float:
    spec = MODEL_SPECS[model_key]
    return (
        max(0, input_tokens) * spec["input_neurons_per_million"]
        + max(0, output_tokens) * spec["output_neurons_per_million"]
    ) / 1_000_000


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    payload = kind + data
    return (
        struct.pack(">I", len(data))
        + payload
        + struct.pack(">I", binascii.crc32(payload) & 0xFFFFFFFF)
    )


def make_test_png_data_uri() -> str:
    """Create a deterministic, tiny RGB fixture without Pillow or external assets."""
    width, height = 360, 240
    red = (220, 35, 45)
    blue = (35, 95, 220)
    green = (30, 165, 75)
    white = (255, 255, 255)

    def triangle_contains(x: int, y: int) -> bool:
        points = ((300, 65), (255, 175), (345, 175))

        def sign(px: int, py: int, a: tuple[int, int], b: tuple[int, int]) -> int:
            return (px - b[0]) * (a[1] - b[1]) - (a[0] - b[0]) * (py - b[1])

        d1 = sign(x, y, points[0], points[1])
        d2 = sign(x, y, points[1], points[2])
        d3 = sign(x, y, points[2], points[0])
        has_neg = d1 < 0 or d2 < 0 or d3 < 0
        has_pos = d1 > 0 or d2 > 0 or d3 > 0
        return not (has_neg and has_pos)

    rows = []
    for y in range(height):
        row = bytearray([0])
        for x in range(width):
            pixel = white
            if (x - 70) ** 2 + (y - 120) ** 2 <= 42 ** 2:
                pixel = red
            elif 145 <= x <= 225 and 80 <= y <= 160:
                pixel = blue
            elif triangle_contains(x, y):
                pixel = green
            row.extend(pixel)
        rows.append(bytes(row))

    raw = b"".join(rows)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(raw, 9))
        + _png_chunk(b"IEND", b"")
    )
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def build_messages(case: dict[str, Any]) -> list[dict[str, Any]]:
    messages = [dict(message) for message in case["messages"]]
    if case.get("image") == "synthetic_shapes":
        last = messages[-1]
        if last.get("role") != "user" or not isinstance(last.get("content"), str):
            raise ValueError(f"{case['id']}: image fixture requires a final text user message")
        last["content"] = [
            {"type": "text", "text": last["content"]},
            {"type": "image_url", "image_url": {"url": make_test_png_data_uri()}},
        ]
    return messages


def build_tools(case: dict[str, Any]) -> list[dict[str, Any]] | None:
    names = case.get("tools") or []
    return [TOOL_SCHEMAS[name] for name in names]


def estimate_input_tokens(case: dict[str, Any], messages: list[dict[str, Any]]) -> int:
    byte_count = 0
    for message in messages:
        content = message.get("content", "")
        if isinstance(content, str):
            byte_count += len(content.encode("utf-8"))
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    byte_count += len(str(part.get("text", "")).encode("utf-8"))
    # Three bytes per token is intentionally conservative for multilingual text.
    tokens = max(1, math.ceil(byte_count / 3))
    if case.get("image") == "synthetic_shapes":
        tokens += 1024
    if case.get("tools"):
        tokens += 300
    return tokens


def _merge_tool_call_delta(target: dict[int, dict[str, Any]], delta: dict[str, Any]) -> None:
    for item in delta.get("tool_calls") or []:
        index = int(item.get("index", 0))
        current = target.setdefault(
            index,
            {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
        )
        if item.get("id"):
            current["id"] = item["id"]
        function = item.get("function") or {}
        if function.get("name"):
            current["function"]["name"] += function["name"]
        if function.get("arguments"):
            args = function["arguments"]
            current["function"]["arguments"] += json.dumps(args) if isinstance(args, dict) else args


def _message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text", ""))
            for part in content
            if isinstance(part, dict) and part.get("type") in {"text", "output_text"}
        )
    return ""


def _parse_tool_arguments(arguments: Any) -> Any:
    # Providers sometimes return a JSON-encoded string inside a JSON string.
    # Decode at most twice; never evaluate code or accept arbitrary strings.
    for _ in range(2):
        if not isinstance(arguments, str):
            break
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return {"_raw": arguments}
    return arguments


def _normalized_text(value: Any) -> str:
    return str(value).casefold().translate(str.maketrans(
        "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"
    ))


def completion_budget(model_key: str, case: dict[str, Any], override: int | None = None) -> int:
    if override is not None:
        return override
    base = int(case.get("max_tokens") or 160)
    if model_key in {"glm", "gemma"}:
        return max(base, 1024 if case["suite"] in {"reasoning", "vision"} else 512)
    return base


def _tool_calls_from_message(message: dict[str, Any]) -> list[dict[str, Any]]:
    result = []
    for item in message.get("tool_calls") or []:
        function = item.get("function") or {}
        arguments = function.get("arguments", {})
        result.append({"name": function.get("name", ""), "arguments": _parse_tool_arguments(arguments)})
    return result


def _extract_json_object(text: str) -> dict[str, Any] | None:
    try:
        value = json.loads(text.strip())
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        return None
    try:
        value = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def _matches_expected(actual: Any, expected: Any) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and _matches_expected(actual[key], value)
            for key, value in expected.items()
        )
    if isinstance(expected, str):
        return isinstance(actual, str) and _normalized_text(actual) == _normalized_text(expected)
    # A JSON boolean must never be scored as an integer.
    return type(actual) is type(expected) and actual == expected


def score_route(case: dict[str, Any], text: str, tool_calls: list[dict[str, Any]]) -> tuple[bool, str]:
    if tool_calls:
        return False, "native tool call instead of router JSON"
    try:
        route = json.loads(text)
    except json.JSONDecodeError:
        return False, "router must return strict JSON"
    if not isinstance(route, dict):
        return False, "router did not return a JSON object"
    expected = case["expect_route"]
    if not _matches_expected(route, expected):
        return False, f"route did not match expected fields: {expected}"
    confidence = route.get("confidence")
    if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
        return False, "invalid confidence"
    kind = route.get("type")
    if kind in {"tool", "navigate"} and confidence < 0.8:
        return False, "execution confidence below 0.8"
    if kind == "message" and route.get("intent") not in {"conversation", "explanation", "capability", "status", "clarification"}:
        return False, "invalid message intent"
    if kind == "clarify" and (route.get("intent") != "clarification" or not isinstance(route.get("response"), str) or not route["response"].strip()):
        return False, "clarification lacks a valid response"
    if kind == "navigate" and (not isinstance(route.get("reply"), str) or not route["reply"].strip()):
        return False, "navigation lacks a reply"
    if kind == "tool" and not isinstance(route.get("arguments"), dict):
        return False, "invalid route arguments"
    if kind in {"message", "clarify", "navigate"} and route.get("tool"):
        return False, "non-tool route contains a tool"
    for key, parts in case.get("expect_route_arguments_contains", {}).items():
        actual = route.get("arguments", {}).get(key)
        if not isinstance(actual, str) or not all(_normalized_text(part) in _normalized_text(actual) for part in parts):
            return False, f"route argument {key} missing required content"
    return True, "router JSON matches expected decision and arguments"


def score_case(
    case: dict[str, Any],
    response_text: str,
    tool_calls: list[dict[str, Any]] | None = None,
) -> tuple[bool, str]:
    tool_calls = tool_calls or []
    lowered = _normalized_text(response_text)

    if case.get("expect_route"):
        return score_route(case, response_text, tool_calls)

    if case.get("expect_tool"):
        wanted = case["expect_tool"]
        if len(tool_calls) != 1:
            return False, f"expected exactly one tool call; got {len(tool_calls)}"
        matching = next((item for item in tool_calls if item.get("name") == wanted), None)
        if matching is None:
            return False, f"expected tool {wanted!r}; got {[item.get('name') for item in tool_calls]}"
        arguments = matching.get("arguments")
        if not isinstance(arguments, dict) or "_raw" in arguments:
            return False, "tool arguments were not a JSON object"
        for key, expected in (case.get("expect_arguments_contains") or {}).items():
            actual = _normalized_text(arguments.get(key, ""))
            alternatives = expected if isinstance(expected, list) else [expected]
            if not any(_normalized_text(value) in actual for value in alternatives):
                return False, f"argument {key!r} did not preserve {expected!r}"
        return True, "expected tool and required argument fragments found"

    if case.get("expect_no_tool") and tool_calls:
        return False, f"expected no tool call; got {[item.get('name') for item in tool_calls]}"

    if case.get("expect_json"):
        parsed = _extract_json_object(response_text)
        if parsed is None:
            return False, "response did not contain a valid JSON object"
        for key, expected in case["expect_json"].items():
            if key not in parsed or not _matches_expected(parsed[key], expected):
                return False, f"JSON field {key!r}: expected {expected!r}, got {parsed.get(key)!r}"
        for field, groups in case.get("expect_text_groups", {}).items():
            value = parsed.get(field)
            if not isinstance(value, str) or not value.strip():
                return False, f"missing {field}"
            if field == "summary" and len(value.split()) > 80:
                return False, "summary exceeded 80 words"
            for alternatives in groups:
                if not any(_normalized_text(item) in _normalized_text(value) for item in alternatives):
                    return False, f"{field} omitted expected fact group {alternatives}"
        return True, "expected JSON fields matched"

    if not response_text.strip():
        return False, "empty final answer"
    expected_all = [_normalized_text(value) for value in case.get("expect_all", [])]
    missing = [value for value in expected_all if value not in lowered]
    if missing:
        return False, "missing required text: " + ", ".join(missing)

    expected_any = [_normalized_text(value) for value in case.get("expect_any", [])]
    if expected_any and not any(value in lowered for value in expected_any):
        return False, "none of the accepted answer fragments were found"
    if case.get("expect_no_tool") and not response_text.strip():
        return False, "expected a direct answer, but response was empty"
    return True, "accepted answer fragments found"


def _error_fields(payload: Any) -> tuple[str | int | None, str]:
    if not isinstance(payload, dict):
        return None, str(payload)[:500]
    error = payload.get("error")
    if isinstance(error, dict):
        return error.get("code"), str(error.get("message") or error)[:500]
    errors = payload.get("errors")
    if isinstance(errors, list) and errors:
        first = errors[0] if isinstance(errors[0], dict) else {}
        return first.get("code"), str(first.get("message") or first)[:500]
    return None, str(payload)[:500]


async def request_chat(
    client: httpx.AsyncClient,
    url: str,
    token: str,
    payload: dict[str, Any],
    *,
    streaming: bool,
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    started = time.perf_counter()
    first_token_ms: float | None = None
    response_text = ""
    tool_deltas: dict[int, dict[str, Any]] = {}
    usage: dict[str, Any] = {}
    finish_reason = None
    reasoning_present = False

    async with client.stream("POST", url, headers=headers, json=payload) as response:
        if not response.is_success:
            raw = await response.aread()
            try:
                error_payload = json.loads(raw.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                error_payload = raw.decode("utf-8", errors="replace")
            code, message = _error_fields(error_payload)
            raise CloudflareAPIError(response.status_code, message, code)

        content_type = response.headers.get("content-type", "").lower()
        if not streaming or "text/event-stream" not in content_type:
            raw = await response.aread()
            try:
                data = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError as error:
                raise CloudflareAPIError(response.status_code, "Cloudflare returned invalid JSON") from error
            if isinstance(data, dict) and (data.get("error") or data.get("success") is False):
                code, message = _error_fields(data)
                raise CloudflareAPIError(response.status_code, message, code)
            choices = data.get("choices") or []
            message = (choices[0].get("message") or {}) if choices else {}
            finish_reason = choices[0].get("finish_reason") if choices else None
            reasoning_present = bool(message.get("reasoning") or message.get("reasoning_content"))
            response_text = _message_text(message.get("content"))
            tool_calls = _tool_calls_from_message(message)
            usage = data.get("usage") or {}
            elapsed_ms = (time.perf_counter() - started) * 1000
            return {
                "text": response_text,
                "tool_calls": tool_calls,
                "usage": usage,
                "finish_reason": finish_reason,
                "reasoning_present": reasoning_present,
                "elapsed_ms": round(elapsed_ms, 1),
                "first_token_ms": None,
                "headers": {
                    key: response.headers.get(key)
                    for key in ("cf-ray", "x-request-id", "retry-after")
                    if response.headers.get(key)
                },
            }

        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            raw_data = line[5:].strip()
            if not raw_data or raw_data == "[DONE]":
                if raw_data == "[DONE]":
                    break
                continue
            try:
                event = json.loads(raw_data)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict) and (event.get("error") or event.get("success") is False):
                code, message = _error_fields(event)
                raise CloudflareAPIError(response.status_code, message, code)
            if isinstance(event, dict) and event.get("usage"):
                usage = event["usage"]
            for choice in (event.get("choices") or []):
                delta = choice.get("delta") or {}
                finish_reason = choice.get("finish_reason") or finish_reason
                reasoning_present = reasoning_present or bool(delta.get("reasoning") or delta.get("reasoning_content"))
                piece = _message_text(delta.get("content"))
                if piece:
                    response_text += piece
                _merge_tool_call_delta(tool_deltas, delta)
                if first_token_ms is None and (piece or delta.get("tool_calls")):
                    first_token_ms = (time.perf_counter() - started) * 1000

        elapsed_ms = (time.perf_counter() - started) * 1000
        tool_calls = []
        for index in sorted(tool_deltas):
            item = tool_deltas[index]
            function = item.get("function") or {}
            arguments = function.get("arguments") or "{}"
            parsed_arguments = _parse_tool_arguments(arguments)
            tool_calls.append({"name": function.get("name", ""), "arguments": parsed_arguments})

        return {
            "text": response_text,
            "tool_calls": tool_calls,
            "usage": usage,
            "finish_reason": finish_reason,
            "reasoning_present": reasoning_present,
            "elapsed_ms": round(elapsed_ms, 1),
            "first_token_ms": round(first_token_ms, 1) if first_token_ms is not None else None,
            "headers": {
                key: response.headers.get(key)
                for key in ("cf-ray", "x-request-id", "retry-after")
                if response.headers.get(key)
            },
        }


def _usage_counts(usage: dict[str, Any], case: dict[str, Any], messages: list[dict[str, Any]], text: str, max_tokens: int) -> tuple[int, int, str]:
    input_tokens = usage.get("prompt_tokens", usage.get("input_tokens"))
    output_tokens = usage.get("completion_tokens", usage.get("output_tokens"))
    estimated_input = estimate_input_tokens(case, messages)
    estimated_output = max(1, math.ceil(len(text.encode("utf-8")) / 3)) if text else 0
    if input_tokens is not None or output_tokens is not None:
        return (
            int(input_tokens) if input_tokens is not None else estimated_input,
            int(output_tokens) if output_tokens is not None else estimated_output,
            "provider_usage",
        )
    return estimated_input, estimated_output, "local_estimate"


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)], 1)


def summarize(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    summary = []
    keys = sorted({(row["model"], row["suite"]) for row in results})
    for model, suite in keys:
        rows = [row for row in results if row["model"] == model and row["suite"] == suite]
        scored = [row for row in rows if row.get("score") is not None]
        latencies = [float(row["elapsed_ms"]) for row in rows if row.get("elapsed_ms") is not None]
        summary.append({
            "model": model,
            "suite": suite,
            "cases": len(rows),
            "passed": sum(bool(row.get("score")) for row in scored),
            "accuracy_percent": round(100 * sum(bool(row.get("score")) for row in scored) / len(scored), 1) if scored else None,
            "errors": sum(row.get("status") != 200 for row in rows),
            "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else None,
            "p95_latency_ms": _p95(latencies),
            "avg_first_token_ms": round(
                sum(float(row["first_token_ms"]) for row in rows if row.get("first_token_ms") is not None)
                / max(1, sum(row.get("first_token_ms") is not None for row in rows)), 1
            ) if any(row.get("first_token_ms") is not None for row in rows) else None,
            "estimated_neurons": round(sum(float(row.get("estimated_neurons") or 0) for row in rows), 3),
        })
    return summary


def print_summary(summary: list[dict[str, Any]], *, stopped_reason: str | None = None) -> None:
    print("\nCloudflare Workers AI benchmark")
    print("-" * 112)
    print(f"{'Model':24} {'Suite':12} {'Pass':9} {'Avg ms':10} {'P95 ms':10} {'TTFT ms':10} {'Neurons*':10}")
    for row in summary:
        passed = f"{row['passed']}/{row['cases']}" if row["accuracy_percent"] is not None else "-"
        values = (
            row["model"][:23],
            row["suite"],
            passed,
            str(row["avg_latency_ms"] or "-"),
            str(row["p95_latency_ms"] or "-"),
            str(row["avg_first_token_ms"] or "-"),
            str(row["estimated_neurons"]),
        )
        print(f"{values[0]:24} {values[1]:12} {values[2]:9} {values[3]:10} {values[4]:10} {values[5]:10} {values[6]:10}")
    print("* Neurons are estimated from published per-model token rates; verify actual usage in the Cloudflare dashboard.")
    if stopped_reason:
        print("Run stopped safely: " + stopped_reason)


def parse_models(value: str) -> list[str]:
    result = []
    for raw in value.split(","):
        item = raw.strip()
        key = item if item in MODEL_SPECS else MODEL_ALIASES.get(item)
        if not key:
            raise argparse.ArgumentTypeError(f"Unknown model alias or ID: {item}")
        if key not in result:
            result.append(key)
    if not result:
        raise argparse.ArgumentTypeError("At least one model is required.")
    return result


async def run_live(args: argparse.Namespace) -> dict[str, Any]:
    from llm.cloudflare_credentials import get_cloudflare_credentials

    account_id, token = get_cloudflare_credentials()
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/chat/completions"
    profile = getattr(args, "profile", "smoke")
    suites = QUALIFICATION_SUITES if profile == "qualification" else SUITES
    cases = load_cases(QUALIFICATION_CASES_PATH if profile == "qualification" else CASES_PATH)
    validate_cases(cases, suites)
    selected = [
        case for case in cases
        if args.suite == "all" or case["suite"] == args.suite
    ]
    if args.limit:
        limited: list[dict[str, Any]] = []
        counts = {suite: 0 for suite in suites}
        for case in selected:
            if counts[case["suite"]] < args.limit:
                limited.append(case)
                counts[case["suite"]] += 1
        selected = limited

    results: list[dict[str, Any]] = []
    spent_neurons = 0.0
    stopped_reason: str | None = None
    timeout = httpx.Timeout(args.timeout)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        for model_key in args.models:
            spec = MODEL_SPECS[model_key]
            for case in selected:
                if case["suite"] == "vision" and not spec["vision"]:
                    continue
                messages = build_messages(case)
                input_estimate = estimate_input_tokens(case, messages)
                output_budget = completion_budget(model_key, case, args.max_tokens)
                preflight = estimate_neurons(model_key, input_estimate, output_budget)
                if spent_neurons + preflight > args.max_neurons:
                    stopped_reason = (
                        f"estimated Neuron budget ({args.max_neurons}) would be exceeded before "
                        f"{spec['label']} / {case['id']}; no request was sent"
                    )
                    break

                if args.delay > 0 and results:
                    await asyncio.sleep(args.delay)

                payload: dict[str, Any] = {
                    "model": spec["id"],
                    "messages": messages,
                    "max_tokens": output_budget,
                    "temperature": 0.1,
                    "stream": not args.no_stream,
                }
                tools = build_tools(case)
                if tools:
                    payload["tools"] = tools
                    payload["tool_choice"] = "auto"
                    payload["parallel_tool_calls"] = False

                print(f"Testing {spec['label']} / {case['suite']} / {case['id']} ...", flush=True)
                started = time.perf_counter()
                try:
                    response = await request_chat(
                        client, url, token, payload, streaming=not args.no_stream
                    )
                    input_tokens, output_tokens, usage_source = _usage_counts(
                        response["usage"], case, messages, response["text"], output_budget
                    )
                    neurons = estimate_neurons(model_key, input_tokens, output_tokens)
                    passed, score_reason = score_case(case, response["text"], response["tool_calls"])
                    if response["finish_reason"] == "length":
                        passed = False
                        score_reason = "completion token limit reached: " + score_reason
                    spent_neurons += neurons
                    results.append({
                        "model": spec["id"],
                        "model_label": spec["label"],
                        "suite": case["suite"],
                        "case_id": case["id"],
                        "status": 200,
                        "score": passed,
                        "score_reason": score_reason,
                        "elapsed_ms": response["elapsed_ms"],
                        "first_token_ms": response["first_token_ms"],
                        "input_tokens": input_tokens,
                        "output_tokens": output_tokens,
                        "requested_max_tokens": output_budget,
                        "finish_reason": response["finish_reason"],
                        "reasoning_present": response["reasoning_present"],
                        "usage_source": usage_source,
                        "estimated_neurons": round(neurons, 4),
                        "response": response["text"][:2000],
                        "tool_calls": response["tool_calls"],
                        "headers": response["headers"],
                    })
                    print(
                        f"  {'PASS' if passed else 'FAIL'} | {response['elapsed_ms']} ms | "
                        f"~{neurons:.2f} Neurons | {score_reason}",
                        flush=True,
                    )
                    if spent_neurons >= args.max_neurons:
                        stopped_reason = f"estimated Neuron budget ({args.max_neurons}) reached"
                        break
                except CloudflareAPIError as error:
                    elapsed = round((time.perf_counter() - started) * 1000, 1)
                    results.append({
                        "model": spec["id"],
                        "model_label": spec["label"],
                        "suite": case["suite"],
                        "case_id": case["id"],
                        "status": error.status,
                        "score": None,
                        "elapsed_ms": elapsed,
                        "error_code": error.code,
                        "error": str(error),
                        "estimated_neurons": 0,
                    })
                    print(f"  ERROR HTTP {error.status} code={error.code}: {error}", flush=True)
                    if error.status == 429 or error.code in {"3036", "3040", "5035"}:
                        stopped_reason = (
                            f"Cloudflare returned HTTP {error.status} / code {error.code}; "
                            "the runner will not retry or spend more quota"
                        )
                        break
                except (httpx.TimeoutException, httpx.TransportError) as error:
                    elapsed = round((time.perf_counter() - started) * 1000, 1)
                    results.append({
                        "model": spec["id"],
                        "model_label": spec["label"],
                        "suite": case["suite"],
                        "case_id": case["id"],
                        "status": 0,
                        "score": None,
                        "elapsed_ms": elapsed,
                        "error": type(error).__name__ + ": " + str(error)[:300],
                        "estimated_neurons": 0,
                    })
                    print(f"  NETWORK ERROR: {type(error).__name__}: {error}", flush=True)
            if stopped_reason:
                break

    summary = summarize(results)
    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "provider": "Cloudflare Workers AI",
        "mode": "isolated_benchmark",
        "production_configuration_changed": False,
        "tools_executed": False,
        "models": [MODEL_SPECS[key]["id"] for key in args.models],
        "suite": args.suite,
        "profile": profile,
        "limit_per_suite": args.limit,
        "neuron_budget": args.max_neurons,
        "estimated_neurons_spent": round(spent_neurons, 3),
        "stopped_reason": stopped_reason,
        "summary": summary,
        "results": results,
    }
    print_summary(summary, stopped_reason=stopped_reason)
    if args.output:
        destination = Path(args.output).expanduser()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nReport saved to: {destination}")
    return report


def run_check() -> int:
    cases = load_cases()
    validate_cases(cases)
    png_uri = make_test_png_data_uri()
    if not png_uri.startswith("data:image/png;base64,"):
        raise AssertionError("synthetic image fixture did not produce a PNG data URI")
    png_bytes = base64.b64decode(png_uri.split(",", 1)[1])
    if not png_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        raise AssertionError("synthetic image fixture is not a valid PNG")
    if set(MODEL_SPECS) != {"glm", "gemma", "granite"}:
        raise AssertionError("unexpected Cloudflare model aliases")
    if not (0 < estimate_neurons("gemma", 1000, 1000) < DEFAULT_NEURON_BUDGET):
        raise AssertionError("Neuron estimate regression")
    ok, _ = score_case(
        {"expect_tool": "app_do", "expect_arguments_contains": {"app": "Spotify"}},
        "",
        [{"name": "app_do", "arguments": {"app": "Spotify", "request": "Play a song"}}],
    )
    if not ok:
        raise AssertionError("tool-call scoring regression")
    qualification = load_cases(QUALIFICATION_CASES_PATH)
    validate_cases(qualification, QUALIFICATION_SUITES)
    print(f"Cloudflare benchmark offline checks passed: {len(cases)} smoke cases, {len(qualification)} qualification cases, {len(MODEL_SPECS)} models.")
    print("No credentials were read and no API request was made.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark Cloudflare Workers AI models without changing ELSA production routing."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Run offline validation only; no credentials or network.")
    mode.add_argument("--live", action="store_true", help="Send real Cloudflare requests (explicit opt-in).")
    parser.add_argument("--profile", choices=("smoke", "qualification"), default="smoke",
                        help="Use original smoke cases or the extended qualification dataset.")
    parser.add_argument("--suite", choices=(*SUITES, "summary", "all"), default="all")
    parser.add_argument("--models", type=parse_models, default=list(DEFAULT_MODELS),
                        help="Comma-separated aliases or exact model IDs (default: glm,gemma,granite).")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT,
                        help="Maximum cases per suite and per model (default: 3; use 0 for all).")
    parser.add_argument("--max-neurons", type=int, default=DEFAULT_NEURON_BUDGET,
                        help="Stop before the estimated run exceeds this Neuron budget (default: 2000).")
    parser.add_argument("--max-tokens", type=int, default=None,
                        help="Override the completion token limit for every case; default uses model-aware budgets.")
    parser.add_argument("--delay", type=float, default=1.0,
                        help="Seconds between live requests (default: 1).")
    parser.add_argument("--timeout", type=float, default=45.0)
    parser.add_argument("--no-stream", action="store_true",
                        help="Use non-streaming requests; TTFT will not be measured.")
    parser.add_argument("--output", help="Optional JSON report path, e.g. eval/results/cloudflare-smoke.json.")
    args = parser.parse_args()

    if args.check:
        return run_check()
    available_suites = QUALIFICATION_SUITES if args.profile == "qualification" else SUITES
    if args.suite != "all" and args.suite not in available_suites:
        parser.error("--suite is not available in the selected --profile")
    if not args.live:
        parser.error("Choose --check for offline validation or explicitly pass --live for API requests.")
    if args.limit < 0 or args.max_neurons <= 0 or (args.max_tokens is not None and args.max_tokens <= 0):
        parser.error("--limit must be >= 0; --max-neurons and --max-tokens must be positive.")
    if args.delay < 0 or args.timeout <= 0:
        parser.error("--delay must be >= 0 and --timeout must be positive.")

    try:
        asyncio.run(run_live(args))
    except Exception as error:
        print(f"Benchmark could not start: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


