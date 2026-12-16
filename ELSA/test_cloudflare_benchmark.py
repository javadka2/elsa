"""Offline regression tests for the isolated Cloudflare benchmark; no API calls."""
import asyncio
import json
import unittest

import httpx

from eval.run_cloudflare_benchmark import (
    CASES_PATH,
    MODEL_SPECS,
    _merge_tool_call_delta,
    _tool_calls_from_message,
    build_messages,
    estimate_neurons,
    load_cases,
    make_test_png_data_uri,
    parse_models,
    request_chat,
    score_case,
    summarize,
    validate_cases,
)


class CloudflareBenchmarkTests(unittest.TestCase):
    def test_case_file_is_valid_and_covers_all_suites(self):
        cases = load_cases(CASES_PATH)
        validate_cases(cases)
        self.assertEqual(len(cases), 15)
        self.assertEqual({case["suite"] for case in cases}, {"chat", "router", "reasoning", "vision"})

    def test_model_ids_and_neuron_estimates(self):
        self.assertEqual(MODEL_SPECS["glm"]["id"], "@cf/zai-org/glm-4.7-flash")
        self.assertEqual(MODEL_SPECS["gemma"]["id"], "@cf/google/gemma-4-26b-a4b-it")
        self.assertEqual(MODEL_SPECS["granite"]["id"], "@cf/ibm-granite/granite-4.0-h-micro")
        self.assertAlmostEqual(estimate_neurons("granite", 1_000_000, 0), 1542)
        self.assertAlmostEqual(estimate_neurons("glm", 0, 1_000_000), 36400)

    def test_synthetic_image_is_a_png_data_uri(self):
        uri = make_test_png_data_uri()
        self.assertTrue(uri.startswith("data:image/png;base64,"))
        import base64
        import struct
        payload = base64.b64decode(uri.split(",", 1)[1])
        self.assertTrue(payload.startswith(b"\x89PNG\r\n\x1a\n"))
        width, height = struct.unpack(">II", payload[16:24])
        self.assertEqual((width, height), (360, 240))
        vision_case = next(case for case in load_cases() if case["suite"] == "vision")
        messages = build_messages(vision_case)
        self.assertEqual(messages[-1]["content"][1]["type"], "image_url")

    def test_text_and_json_scoring(self):
        case = {"expect_any": ["توکیو", "ژاپن"]}
        self.assertTrue(score_case(case, "آب‌وهوای توکیو در بهار ملایم است.")[0])
        self.assertFalse(score_case(case, "آب‌وهوا معمولاً متغیر است.")[0])
        json_case = {"expect_json": {"red_circle": True, "count": 3}}
        self.assertTrue(score_case(json_case, '{"red_circle":true,"count":3}')[0])
        self.assertFalse(score_case(json_case, '{"red_circle":false,"count":3}')[0])

    def test_tool_call_scoring_and_no_tool_guard(self):
        case = {
            "expect_tool": "app_do",
            "expect_arguments_contains": {"app": "Spotify", "request": "Tabar"},
        }
        calls = [{"name": "app_do", "arguments": {"app": "Spotify", "request": "Play Tabar"}}]
        self.assertTrue(score_case(case, "", calls)[0])
        self.assertFalse(score_case(case, "", [{"name": "web_search", "arguments": {}}])[0])
        self.assertFalse(score_case({"expect_no_tool": True}, "1440", calls)[0])
        self.assertTrue(score_case({"expect_no_tool": True, "expect_any": ["1440"]}, "1440")[0])

    def test_streamed_tool_call_fragments_are_reassembled(self):
        collected = {}
        _merge_tool_call_delta(collected, {
            "tool_calls": [{"index": 0, "id": "call_1", "function": {"name": "app_", "arguments": "{\"app\":"}}],
        })
        _merge_tool_call_delta(collected, {
            "tool_calls": [{"index": 0, "function": {"name": "do", "arguments": "\"Spotify\"}"}}],
        })
        self.assertEqual(collected[0]["function"]["name"], "app_do")
        message = {"tool_calls": [{"function": collected[0]["function"]}]}
        calls = _tool_calls_from_message(message)
        self.assertEqual(calls[0]["arguments"], {"app": "Spotify"})

    def test_model_alias_parsing(self):
        self.assertEqual(parse_models("glm,gemma"), ["glm", "gemma"])
        self.assertEqual(
            parse_models("@cf/ibm-granite/granite-4.0-h-micro"),
            ["granite"],
        )
        with self.assertRaises(Exception):
            parse_models("not-a-model")

    def test_summary_metrics(self):
        rows = [
            {"model": "m", "suite": "chat", "score": True, "status": 200,
             "elapsed_ms": 100.0, "first_token_ms": 20.0, "estimated_neurons": 2.0},
            {"model": "m", "suite": "chat", "score": False, "status": 200,
             "elapsed_ms": 300.0, "first_token_ms": 40.0, "estimated_neurons": 3.0},
        ]
        result = summarize(rows)[0]
        self.assertEqual(result["passed"], 1)
        self.assertEqual(result["accuracy_percent"], 50.0)
        self.assertEqual(result["avg_latency_ms"], 200.0)
        self.assertEqual(result["estimated_neurons"], 5.0)


class CloudflareHTTPMockTests(unittest.TestCase):
    def test_streaming_request_uses_mock_transport_only(self):
        async def run():
            events = (
                'data: {"choices":[{"delta":{"content":"سلام"}}]}\\n\\n'
                'data: {"choices":[{"delta":{"content":" دنیا"}}]}\\n\\n'
                'data: [DONE]\\n\\n'
            )
            async def handler(request):
                self.assertEqual(request.url.path, "/chat/completions")
                self.assertEqual(request.headers["authorization"], "Bearer test-token")
                return httpx.Response(
                    200,
                    headers={"content-type": "text/event-stream", "cf-ray": "test-ray"},
                    content=events.encode("utf-8"),
                )
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            try:
                result = await request_chat(
                    client,
                    "https://example.invalid/chat/completions",
                    "test-token",
                    {"model": "test", "messages": [], "stream": True},
                    streaming=True,
                )
            finally:
                await client.aclose()
            self.assertEqual(result["text"], "سلام دنیا")
            self.assertEqual(result["headers"]["cf-ray"], "test-ray")
            self.assertIsNotNone(result["first_token_ms"])
        asyncio.run(run())

    def test_rate_limit_is_reported_without_retry(self):
        async def run():
            calls = []
            async def handler(request):
                calls.append(request)
                return httpx.Response(
                    429,
                    json={"error": {"code": 3036, "message": "Daily free allocation exhausted"}},
                )
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            try:
                with self.assertRaises(Exception) as caught:
                    await request_chat(
                        client,
                        "https://example.invalid/chat/completions",
                        "test-token",
                        {"model": "test", "messages": [], "stream": True},
                        streaming=True,
                    )
            finally:
                await client.aclose()
            self.assertEqual(len(calls), 1)
            self.assertEqual(getattr(caught.exception, "status", None), 429)
            self.assertEqual(getattr(caught.exception, "code", None), "3036")
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main(verbosity=2)
