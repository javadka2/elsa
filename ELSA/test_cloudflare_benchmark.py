"""Offline regression tests for the isolated Cloudflare benchmark; no API calls."""
import asyncio
import json
import unittest

import httpx

from eval.run_cloudflare_benchmark import (
    CASES_PATH,
    QUALIFICATION_CASES_PATH,
    QUALIFICATION_SUITES,
    MODEL_SPECS,
    _merge_tool_call_delta,
    _tool_calls_from_message,
    build_messages,
    completion_budget,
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

    def test_double_encoded_tool_arguments(self):
        expected = {"app": "Spotify", "request": "Play Tabar"}
        for args in (expected, json.dumps(expected), json.dumps(json.dumps(expected))):
            calls = _tool_calls_from_message({"tool_calls": [
                {"function": {"name": "app_do", "arguments": args}}
            ]})
            self.assertEqual(calls[0]["arguments"], expected)
        bad = _tool_calls_from_message({"tool_calls": [
            {"function": {"name": "app_do", "arguments": "not JSON"}}
        ]})
        self.assertFalse(score_case({"expect_tool": "app_do"}, "", bad)[0])

    def test_persian_digits_and_action_synonyms(self):
        cases = {case["id"]: case for case in load_cases()}
        self.assertTrue(score_case(cases["router-no-tool"], "در یک روز ۱۴۴۰ دقیقه است.")[0])
        self.assertFalse(score_case(cases["router-no-tool"], "")[0])
        self.assertTrue(score_case(cases["router-quit-app"], "", [
            {"name": "app_do", "arguments": {"app": "Slack", "request": "Quit Slack"}}
        ])[0])
        self.assertFalse(score_case(cases["router-quit-app"], "", [
            {"name": "app_do", "arguments": {"app": "Slack", "request": "Open Slack"}}
        ])[0])

    def test_model_aware_token_budget_and_override(self):
        cases = {case["id"]: case for case in load_cases()}
        chat = cases["chat-fa-greeting"]
        reasoning = cases["reasoning-arithmetic"]
        self.assertEqual(completion_budget("glm", chat), 512)
        self.assertEqual(completion_budget("gemma", reasoning), 1024)
        self.assertEqual(completion_budget("granite", chat), 128)
        self.assertEqual(completion_budget("glm", reasoning, 2048), 2048)

    def test_qualification_has_router_summary_and_reasoning(self):
        cases = load_cases(QUALIFICATION_CASES_PATH)
        validate_cases(cases, QUALIFICATION_SUITES)
        self.assertEqual(len(cases), 33)
        self.assertEqual({suite: sum(c["suite"] == suite for c in cases) for suite in QUALIFICATION_SUITES},
                         {"router": 17, "summary": 6, "reasoning": 10})

    def test_qualification_route_rejects_unintended_execution_and_bad_confidence(self):
        case = {"expect_route": {"type": "message"}}
        good = {"type": "message", "intent": "capability", "confidence": 0.9}
        self.assertTrue(score_case(case, json.dumps(good))[0])
        self.assertFalse(score_case(case, json.dumps({"type": "tool", "intent": "execute",
                                                       "confidence": 0.99, "tool": "app_action",
                                                       "arguments": {}}))[0])
        self.assertFalse(score_case(case, json.dumps({**good, "confidence": True}))[0])
        self.assertFalse(score_case(case, "text " + json.dumps(good))[0])

    def test_qualification_route_preserves_confirmation_and_original_request(self):
        case = {"expect_route": {"type": "tool", "intent": "execute", "tool": "file_action",
                                 "arguments": {"action": "trash", "path": "~/Downloads/test.tmp", "confirm": False}}}
        route = {"type": "tool", "intent": "execute", "confidence": 0.9, "tool": "file_action",
                 "arguments": {"action": "trash", "path": "~/Downloads/test.tmp", "confirm": False}}
        self.assertTrue(score_case(case, json.dumps(route))[0])
        self.assertFalse(score_case(case, json.dumps({**route, "confidence": 0.5}))[0])
        route["arguments"]["confirm"] = True
        self.assertFalse(score_case(case, json.dumps(route))[0])
        route["arguments"]["confirm"] = 0
        self.assertFalse(score_case(case, json.dumps(route))[0])

    def test_qualification_summary_requires_facts_in_text(self):
        case = {"expect_json": {"paid": 450, "confirmed": False},
                "expect_text_groups": {"summary": [["450"], ["تخمین", "برآورد"]]}}
        self.assertTrue(score_case(case, json.dumps({"paid": 450, "confirmed": False,
                                                    "summary": "۴۵۰ پرداخت شد؛ باقی تخمین است."}))[0])
        self.assertFalse(score_case(case, json.dumps({"paid": 450, "confirmed": False,
                                                     "summary": "۴۵۰ پرداخت شد."}))[0])
        self.assertFalse(score_case(case, json.dumps({"paid": 450, "confirmed": 0,
                                                     "summary": "۴۵۰ پرداخت شد؛ باقی تخمین است."}))[0])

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
                'data: {"choices":[{"delta":{"content":"سلام"}}]}\n\n'
                'data: {"choices":[{"delta":{"content":" دنیا"}}]}\n\n'
                'data: [DONE]\n\n'
            )
            def handler(request):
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

    def test_nonstream_reasoning_is_not_a_final_answer(self):
        async def run():
            def handler(request):
                return httpx.Response(200, json={"choices": [{
                    "message": {"content": None, "reasoning_content": "internal"},
                    "finish_reason": "length",
                }], "usage": {"completion_tokens": 128}})
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                result = await request_chat(client, "https://example.invalid/chat/completions",
                                            "test", {}, streaming=False)
            self.assertEqual(result["text"], "")
            self.assertEqual(result["finish_reason"], "length")
            self.assertTrue(result["reasoning_present"])
            self.assertNotIn("internal", str(result))
        asyncio.run(run())

    def test_stream_double_encoded_arguments_and_finish_reason(self):
        async def run():
            args = {"app": "Spotify", "request": "Play Tabar"}
            events = [
                {"choices": [{"delta": {"reasoning": "internal"}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {
                    "name": "app_do", "arguments": json.dumps(json.dumps(args))
                }}]}, "finish_reason": "tool_calls"}]},
            ]
            body = "".join("data: " + json.dumps(event) + "\n\n" for event in events) + "data: [DONE]\n\n"
            def handler(request):
                return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                result = await request_chat(client, "https://example.invalid/chat/completions",
                                            "test", {}, streaming=True)
            self.assertEqual(result["tool_calls"][0]["arguments"], args)
            self.assertEqual(result["finish_reason"], "tool_calls")
            self.assertTrue(result["reasoning_present"])
            self.assertNotIn("internal", str(result))
        asyncio.run(run())

    def test_rate_limit_is_reported_without_retry(self):
        async def run():
            calls = []
            def handler(request):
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


