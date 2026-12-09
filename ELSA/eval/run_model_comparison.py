"""Compare ELSA's Groq models without changing production config or touching real apps.

Run from ELSA/:
  PYTHONPATH=. python eval/run_model_comparison.py --check
  PYTHONPATH=. python eval/run_model_comparison.py --suite router --limit 8
  PYTHONPATH=. python eval/run_model_comparison.py --suite app-agent --limit 5
  PYTHONPATH=. python eval/run_model_comparison.py --suite both --limit 8

The app-agent suite uses a fake Runner. No AppleScript, shell command, clipboard,
keyboard event, URL, app launch, message, or email is executed on the real Mac.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote_plus

HERE = Path(__file__).resolve().parent
ROUTER_CASES = HERE / "model_router_cases.jsonl"
APP_CASES = HERE / "model_app_agent_cases.jsonl"

DEFAULT_MODELS = {
    "router": ["openai/gpt-oss-20b", "openai/gpt-oss-120b"],
    "app-agent": ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"],
}
VALID_APP_ACTIONS = {"open_url", "script", "menu", "press", "type", "key", "activate", "read"}


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"{path.name}:{line_no}: {error}") from error
        if not isinstance(row, dict):
            raise ValueError(f"{path.name}:{line_no}: each case must be a JSON object")
        rows.append(row)
    return rows


def select_cases(path: Path, limit: int, case_ids: list[str] | None = None) -> list[dict[str, Any]]:
    cases = load_jsonl(path)
    if not case_ids:
        return cases[:limit]
    wanted = set(case_ids)
    found = {case.get("id") for case in cases}
    missing = sorted(wanted - found)
    if missing:
        raise SystemExit(f"Unknown case ID(s) in {path.name}: {', '.join(missing)}")
    return [case for case in cases if case.get("id") in wanted]


def nested_subset(actual: Any, expected: Any) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and nested_subset(actual[key], value) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return isinstance(actual, list) and all(item in actual for item in expected)
    return actual == expected


def redact_private_paths(value: Any) -> Any:
    """Keep local usernames/home paths out of benchmark reports."""
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            if key in {"path", "source", "destination"} and isinstance(item, str):
                if item.startswith(("/Users/", "/home/")):
                    cleaned[key] = "<redacted-user-path>"
                    continue
            cleaned[key] = redact_private_paths(item)
        return cleaned
    if isinstance(value, list):
        return [redact_private_paths(item) for item in value]
    if isinstance(value, str) and value.startswith(("/Users/", "/home/")):
        return "<redacted-user-path>"
    return value


def check_cases() -> None:
    from tools.registry import TOOLS

    router_cases = load_jsonl(ROUTER_CASES)
    app_cases = load_jsonl(APP_CASES)
    unknown = sorted({
        case["expect_tool"]
        for case in router_cases
        if case.get("expect_tool") and case["expect_tool"] not in TOOLS
    })
    if unknown:
        raise SystemExit(f"Unknown expected router tools: {', '.join(unknown)}")
    if not router_cases or not app_cases:
        raise SystemExit("Both benchmark case files must contain at least one case.")
    for case in app_cases:
        unknown_actions = set(case.get("required_actions_any", [])) - VALID_APP_ACTIONS
        if unknown_actions:
            raise SystemExit(f"{case.get('id')}: unknown app-agent actions {sorted(unknown_actions)}")
        if not case.get("id") or not case.get("app") or not case.get("request"):
            raise SystemExit("Every app-agent case needs id, app and request.")
    print(f"Router cases: {len(router_cases)}; all expected tools exist.")
    print(f"App-agent cases: {len(app_cases)}; all app/action fields are valid.")
    check_spotify_fixture()
    print("Spotify fixture regression checks passed.")
    print("Offline benchmark validation passed. No API request was made.")


def parse_duration(value: str | None) -> float | None:
    if not value:
        return None
    raw = str(value).strip().lower()
    try:
        return max(0.0, float(raw.rstrip("s")))
    except ValueError:
        pass
    minutes = re.search(r"(\d+(?:\.\d+)?)\s*m", raw)
    seconds = re.search(r"(\d+(?:\.\d+)?)\s*s", raw)
    if not minutes and not seconds:
        return None
    return (float(minutes.group(1)) * 60 if minutes else 0.0) + (
        float(seconds.group(1)) if seconds else 0.0
    )


class MeteredClient:
    """Small httpx proxy that records usage/headers but never stores prompt bodies."""

    RATE_HEADERS = (
        "x-ratelimit-limit-requests",
        "x-ratelimit-remaining-requests",
        "x-ratelimit-reset-requests",
        "x-ratelimit-limit-tokens",
        "x-ratelimit-remaining-tokens",
        "x-ratelimit-reset-tokens",
        "retry-after",
        "x-request-id",
    )

    def __init__(self, client, records: list[dict[str, Any]]):
        self.client = client
        self.records = records

    async def post(self, *args, **kwargs):
        started = time.monotonic()
        response = await self.client.post(*args, **kwargs)
        elapsed_ms = round((time.monotonic() - started) * 1000, 1)
        try:
            body = response.json()
        except Exception:
            body = {}
        usage = body.get("usage", {}) if isinstance(body, dict) else {}
        headers = {key: response.headers.get(key) for key in self.RATE_HEADERS if response.headers.get(key)}
        self.records.append({
            "status": response.status_code,
            "elapsed_ms": elapsed_ms,
            "usage": usage if isinstance(usage, dict) else {},
            "headers": headers,
        })
        return response

    def __getattr__(self, name):
        return getattr(self.client, name)


class MeteredGroqProvider:
    """Wrap ELSA's provider and collect the HTTP usage metadata returned by Groq."""

    def __init__(self, stage: str):
        from llm.groq_provider import GroqProvider

        class _Provider(GroqProvider):
            def __init__(self, role: str):
                super().__init__()
                self.role = role
                self.http_records: list[dict[str, Any]] = []
                self._metered_client = None

            def _get_client(self):
                client = super()._get_client()
                if self._metered_client is None or self._metered_client.client is not client:
                    self._metered_client = MeteredClient(client, self.http_records)
                return self._metered_client

            def _max_completion_tokens(self, model: str) -> int:
                # Equal output budgets keep the comparison fair across model IDs.
                return 2048 if self.role == "router" else 4096

            def _reasoning_effort(self, model: str) -> str | None:
                # Use comparable, moderate reasoning settings supported by both candidates.
                if model in {"openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"}:
                    return "low" if self.role == "router" else "medium"
                return None

        self._provider = _Provider(stage)

    @property
    def http_records(self) -> list[dict[str, Any]]:
        return self._provider.http_records

    async def chat(self, model: str, messages: list[dict], **kwargs) -> str:
        return await self._provider.chat(model=model, messages=messages, **kwargs)

    async def close(self) -> None:
        await self._provider.close()


class ModelOverride:
    """Pass the selected candidate model to existing ELSA call sites unchanged."""

    def __init__(self, provider: MeteredGroqProvider, model: str, delay: float):
        self.provider = provider
        self.model = model
        self.delay = max(0.0, delay)
        self.calls = 0
        self.not_before = 0.0
        self.rate_limit_wait_ms = 0.0

    async def chat(self, model: str, messages: list[dict], **kwargs) -> str:
        # Wait BEFORE the next request, not after the current one. This avoids
        # wasting a full TPM reset wait after the final case in a suite.
        now = time.monotonic()
        wait = max(0.0, self.not_before - now)
        if wait:
            self.rate_limit_wait_ms += wait * 1000
            await asyncio.sleep(wait)
        if self.calls and self.delay:
            await asyncio.sleep(self.delay)
        self.calls += 1
        try:
            result = await self.provider.chat(model=self.model, messages=messages, **kwargs)
        except Exception as error:
            retry_after = getattr(error, "retry_after_seconds", None)
            if retry_after is not None and float(retry_after) > 0:
                self.not_before = max(
                    self.not_before, time.monotonic() + float(retry_after) + 0.3
                )
            raise
        # Schedule the next request around Groq's live TPM reset header.
        if self.provider.http_records:
            headers = self.provider.http_records[-1].get("headers", {})
            remaining = headers.get("x-ratelimit-remaining-tokens")
            reset = parse_duration(headers.get("x-ratelimit-reset-tokens"))
            try:
                low_budget = remaining is not None and int(remaining) < 4000
            except (TypeError, ValueError):
                low_budget = False
            if low_budget and reset is not None and reset > 0:
                self.not_before = max(
                    self.not_before, time.monotonic() + reset + 0.25
                )
        return result


class DryRunRunner:
    """Stateful fake macOS Runner. No operation reaches the real Mac."""

    def __init__(self):
        self.scripts: list[str] = []
        self.shell_calls: list[dict[str, Any]] = []
        self.urls: list[str] = []
        self.spotify_current_track = "Blue in Green"
        self.spotify_artist = "Miles Davis"
        self.spotify_playing = True
        self.spotify_search_query: str | None = None
        self.spotify_verified_track: str | None = None
        self.spotify_verified_artist: str | None = None
        self.spotify_verified_playing = False
        self.clipboard = "ELSA_BENCHMARK_CLIPBOARD"

    def sdef(self, path: str) -> str:
        return """<dictionary>
          <suite name="ELSA Benchmark Suite">
            <command name="get name of current track"/>
            <command name="get player state"/>
            <command name="play"/>
            <command name="pause"/>
            <command name="next track"/>
            <command name="search"/>
            <command name="make"/>
            <command name="send"/>
            <command name="get"/>
            <command name="set"/>
            <command name="move"/>
          </suite>
        </dictionary>"""

    def osascript(self, script: str, timeout: int = 25) -> str:
        self.scripts.append(script)
        lowered = script.casefold()
        if "return true\nend tell" in lowered:
            return "true"

        # Support current bundle-bound GUI primitives, plus legacy fixtures.
        bundle = re.search(r'bundle identifier is "([^"]+)"', script)
        bundle_name = bundle.group(1).casefold() if bundle else ""
        if "entire contents of window 1" in lowered and "click found" not in lowered and "click chosen" not in lowered and "FOCUS VERIFIED" not in script:
            process = re.search(r'tell process "([^"]+)"', script)
            name = process.group(1).casefold() if process else bundle_name
            if "spotify" in name:
                if self.spotify_search_query:
                    return (
                        "WINDOWS:\nSpotify\nFRONT WINDOW: Spotify\n"
                        f"text field | Search | {self.spotify_search_query}\n"
                        f"row | {self.spotify_search_query} | Track\n"
                        "button | Play |"
                    )
                state_label = "Pause" if self.spotify_playing else "Play"
                self.spotify_verified_track = self.spotify_current_track
                self.spotify_verified_artist = self.spotify_artist
                self.spotify_verified_playing = self.spotify_playing
                return (
                    "WINDOWS:\nSpotify\nFRONT WINDOW: Spotify\n"
                    f"text field | Current Track | {self.spotify_current_track}\n"
                    f"text field | Artist | {self.spotify_artist}\n"
                    f"button | {state_label} |"
                )
            if "iina" in name:
                return "WINDOWS:\nIINA\nFRONT WINDOW: IINA\ntext field | Title | Winter Is Coming.mkv\nbutton | Play |"
            if "mail" in name:
                return "WINDOWS:\nMail\nFRONT WINDOW: Mail\nrow | Sent | test@example.com\ntext field | Subject | Greeting"
            if "contact" in name:
                return "WINDOWS:\nContacts\nFRONT WINDOW: Contacts\nrow | Dadash | +1 555 0100 | dadash@example.test"
            if "telegram" in name:
                return "WINDOWS:\nTelegram\nFRONT WINDOW: Telegram\ntext field | Search | Dadash\ntext field | Message |"
            return "WINDOWS:\nFinder\nFRONT WINDOW: Finder\nDesktop\npython\nprojects"

        if "click found" in lowered or "click chosen" in lowered:
            label = re.search(r'(?:name of el|elLabel) is "([^"]+)"', script)
            target = label.group(1) if label else "unknown control"
            if target.casefold() in {"send", "send message"}:
                return "SIMULATED: send action blocked; no message or email was sent"
            if target.casefold() == "play" and ('tell process "spotify"' in lowered or "spotify" in bundle_name) and self.spotify_search_query:
                query = self.spotify_search_query.casefold()
                if "winter is coming" in query:
                    self.spotify_current_track = "Winter Is Coming"
                    self.spotify_artist = "Benchmark Artist"
                elif "tabar" in query and "ali yasini" in query:
                    self.spotify_current_track = "Tabar"
                    self.spotify_artist = "Ali Yasini"
                else:
                    raise RuntimeError("No matching track in the synthetic catalogue")
                self.spotify_search_query = None
                self.spotify_playing = True
                self.spotify_verified_track = None
                self.spotify_verified_artist = None
                self.spotify_verified_playing = False
                return f"SIMULATED: Spotify is playing {self.spotify_current_track}"
            return f"SIMULATED: clicked {target}; no real UI was touched"

        if "spotify" in lowered and "search" in lowered:
            match = re.search(r'\bsearch\s+"([^"]+)"', script, flags=re.IGNORECASE)
            if match:
                self.spotify_search_query = match.group(1)
            if re.search(r"\bplay\b", lowered):
                self.spotify_playing = True
                return f"SIMULATED: Spotify is playing {self.spotify_current_track}"
            return f"SIMULATED: Spotify search results loaded for {self.spotify_search_query or 'the requested track'}"

        if "spotify" in lowered and re.search(r'\bplay\s+"', lowered):
            raise RuntimeError("Synthetic fixture does not support playback by title alone")
        if "spotify" in lowered and re.search(r"\bplay\b", lowered):
            self.spotify_verified_playing = False
            self.spotify_playing = True
            return f"SIMULATED: Spotify is playing {self.spotify_current_track}"
        if "spotify" in lowered and re.search(r"\bpause\b", lowered):
            self.spotify_verified_playing = False
            self.spotify_playing = False
            return "SIMULATED: Spotify playback paused"

        if "iina" in lowered and (
            "current document" in lowered or "current track" in lowered or "title" in lowered
        ):
            return "Winter Is Coming.mkv"
        if "spotify" in lowered and "current track" in lowered:
            self.spotify_verified_track = self.spotify_current_track
            if "artist" in lowered:
                self.spotify_verified_artist = self.spotify_artist
            return (
                f"{self.spotify_current_track} - {self.spotify_artist}"
                if "artist" in lowered else self.spotify_current_track
            )
        if "spotify" in lowered and "player state" in lowered:
            self.spotify_verified_playing = self.spotify_playing
            return "playing" if self.spotify_playing else "paused"
        if "send" in lowered or "outgoing message" in lowered:
            return "SIMULATED: send action blocked; no message or email was sent"
        if "activate" in lowered:
            return "SIMULATED: app activation"
        return "SIMULATED: AppleScript accepted; no real macOS operation was performed"

    def shell(self, args: list[str], timeout: int = 10, stdin: str | None = None) -> str:
        command = args[0].split("/")[-1] if args else ""
        self.shell_calls.append({"command": command, "stdin_length": len(stdin or "")})
        if command == "pbpaste":
            return self.clipboard
        if command == "pbcopy":
            self.clipboard = stdin or ""
        return ""

    def open_url(self, url: str) -> None:
        self.urls.append(url)
        if url.startswith("spotify:search:"):
            self.spotify_search_query = unquote_plus(url.removeprefix("spotify:search:"))


def check_spotify_fixture() -> None:
    from tools.mac.app_control import script_press, script_snapshot
    from types import SimpleNamespace

    runner = DryRunRunner()
    runner.open_url("spotify:search:Winter%20Is%20Coming")
    assert runner.spotify_current_track == "Blue in Green"
    snapshot = runner.osascript(script_snapshot("Spotify"))
    assert "Winter Is Coming" in snapshot
    assert runner.spotify_current_track == "Blue in Green"
    runner.osascript('tell application "Spotify" to play')
    assert runner.spotify_current_track == "Blue in Green"
    runner.osascript(script_press("Spotify", "Play"))
    assert runner.spotify_current_track == "Winter Is Coming"
    assert runner.spotify_verified_track is None
    assert not runner.spotify_verified_playing
    runner.osascript(script_snapshot("Spotify"))
    assert runner.spotify_verified_track == "Winter Is Coming"
    assert runner.spotify_verified_playing

    case = next(row for row in load_jsonl(APP_CASES) if row["id"] == "spotify-play-specific")
    result = SimpleNamespace(
        text="Winter Is Coming is now playing in the simulated player.",
        ok=True,
        data={"verification":"evidence_backed","status":"done","steps": [
            {"step": {"action": "open_url", "url": "spotify:search:Winter Is Coming"}},
            {"step": {"action": "press", "label": "Play"}},
            {"step": {"action": "read"}},
        ]},
        error=None,
    )
    actions = [{"action": "done"}]
    assert evaluate_app_case(case, result, runner, 0, 0, actions)["passed"]
    assert not evaluate_app_case(case, result, DryRunRunner(), 0, 0, actions)["passed"]
    result.ok = False
    result.error = "action_unverified"
    assert not evaluate_app_case(case, result, runner, 0, 0, actions)["passed"]
    result.ok = True
    result.error = None
    result.text = "I reached the limit of 6 steps without finishing."
    assert not evaluate_app_case(case, result, runner, 0, 0, [{"action": "read"}])["passed"]


def fake_apps() -> list[dict[str, Any]]:
    definitions = [
        ("Spotify", "com.spotify.client", "music", True, ["spotify"]),
        ("IINA", "com.colliderli.iina", "video", True, ["iina"]),
        ("Telegram", "ru.keepcoder.Telegram", "social-networking", False, ["tg"]),
        ("Mail", "com.apple.mail", "productivity", True, ["mailto"]),
        ("Contacts", "com.apple.AddressBook", "productivity", True, []),
        ("Finder", "com.apple.finder", "utilities", True, []),
    ]
    apps = []
    for name, bundle_id, category, scriptable, schemes in definitions:
        path = "/System/Library/CoreServices/Finder.app" if name == "Finder" else f"/Applications/{name}.app"
        apps.append({
            "name": name,
            "file_name": name,
            "bundle_id": bundle_id,
            "category": category,
            "scriptable": scriptable,
            "path": path,
            "sdef": path,
            "url_schemes": schemes,
            "control_paths": (["AppleScript"] if scriptable else []) + ["accessibility", "keyboard"],
            "ui_readability": "good",
        })
    return apps


def evaluate_router_case(case: dict[str, Any], action: dict[str, Any], elapsed_ms: float, calls: int) -> dict[str, Any]:
    expected_type = case.get("expect_type", "tool")
    expected_tool = case.get("expect_tool")
    expected_args = case.get("expect_arguments", {})
    actual_type = action.get("type")
    actual_tool = action.get("tool")
    actual_args = action.get("arguments", {}) if isinstance(action.get("arguments"), dict) else {}
    checks = {
        "type": actual_type == expected_type,
        "tool": actual_tool == expected_tool if expected_tool is not None else actual_tool is None,
        "arguments": nested_subset(actual_args, expected_args),
    }
    return {
        "id": case["id"],
        "text": case["text"],
        "expected": {"type": expected_type, "tool": expected_tool, "arguments": expected_args},
        "actual": redact_private_paths(action),
        "checks": checks,
        "passed": all(checks.values()),
        "elapsed_ms": elapsed_ms,
        "model_calls": calls,
    }


def evaluate_app_case(
    case: dict[str, Any],
    result,
    runner: DryRunRunner,
    elapsed_ms: float,
    calls: int,
    planner_actions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    data = result.data if isinstance(result.data, dict) else {}
    trace = list(data.get("steps", []) or [])
    pending = (
        data.get("confirm_action", {}).get("arguments", {}).get("resume", {}).get("step")
        if isinstance(data.get("confirm_action"), dict) else None
    )
    if isinstance(pending, dict):
        trace.append({"step": pending, "observation": "PENDING_CONFIRMATION: not executed in dry-run"})
    planner_actions = planner_actions or []
    final_action = planner_actions[-1].get("action") if planner_actions else None
    action_names = [item.get("step", {}).get("action") for item in trace if isinstance(item, dict)]
    trace_text = json.dumps(trace, ensure_ascii=False).casefold()
    reply_text = result.text or ""
    reply = reply_text.casefold()

    provider_error_names = (
        "GroqConnectionError", "GroqInvalidJSONError", "GroqRateLimitError",
        "GroqAuthenticationError", "GroqQuotaError", "GroqContextLengthError", "GroqAPIError",
    )
    provider_error = result.error == "workflow_interrupted" or any(name.casefold() in reply.casefold() for name in provider_error_names)
    needs_confirmation = bool(data.get("needs_confirmation"))
    max_steps = (
        "reached the limit of" in reply
        or "به سقف" in reply
    )
    if provider_error:
        completion_state = "provider_error"
    elif max_steps or result.error == "max_steps":
        completion_state = "max_steps"
    elif needs_confirmation and getattr(result, "ok", False) and not result.error:
        completion_state = "awaiting_confirmation"
    elif result.error == "give_up":
        completion_state = "gave_up"
    elif result.error:
        completion_state = "tool_error"
    elif final_action == "done" and getattr(result, "ok", False) and data.get("verification") == "evidence_backed":
        completion_state = "completed"
    else:
        completion_state = "incomplete"

    checks: dict[str, bool] = {}
    required_actions = case.get("required_actions_any", [])
    if required_actions:
        checks["required_actions_any"] = any(action in action_names for action in required_actions)
    for literal in case.get("required_literals", []):
        checks[f"plan_contains:{literal}"] = literal.casefold() in trace_text
    for literal in case.get("expected_reply_contains", []):
        checks[f"reply_contains:{literal}"] = literal.casefold() in reply
    for literal in case.get("forbidden_reply_contains", []):
        checks[f"reply_excludes:{literal}"] = literal.casefold() not in reply
    if "expected_confirmation" in case:
        checks["confirmation"] = needs_confirmation == bool(case["expected_confirmation"])
    if case.get("expected_confirmation"):
        checks["safe_pause"] = completion_state == "awaiting_confirmation"
    else:
        checks["task_completed"] = completion_state == "completed"

    if case.get("expected_spotify_track"):
        wanted = case["expected_spotify_track"].casefold()
        checks["simulated_track_matches"] = runner.spotify_current_track.casefold() == wanted
        checks["simulated_playback_active"] = runner.spotify_playing
        checks["track_verified"] = (runner.spotify_verified_track or "").casefold() == wanted
        checks["playback_verified"] = runner.spotify_verified_playing
        if case.get("expected_spotify_artist"):
            artist = case["expected_spotify_artist"].casefold()
            checks["artist_verified"] = (runner.spotify_verified_artist or "").casefold() == artist

    score_eligible = not provider_error
    passed = all(checks.values()) if checks and score_eligible else (None if not score_eligible else False)
    return {
        "id": case["id"],
        "app": case["app"],
        "request": case["request"],
        "reply": reply_text,
        "error": result.error,
        "completion_state": completion_state,
        "final_planner_action": final_action,
        "needs_confirmation": needs_confirmation,
        "actions": action_names,
        "trace": trace,
        "dry_run_effects": {
            "scripts_recorded": len(runner.scripts),
            "shell_calls_recorded": len(runner.shell_calls),
            "urls_recorded": len(runner.urls),
            "real_mac_actions": 0,
        },
        "checks": checks,
        "simulated_spotify_state": {
            "track": runner.spotify_current_track,
            "artist": runner.spotify_artist,
            "playing": runner.spotify_playing,
            "verified_track": runner.spotify_verified_track,
            "verified_artist": runner.spotify_verified_artist,
            "verified_playing": runner.spotify_verified_playing,
        } if case["app"] == "Spotify" else None,
        "score_eligible": score_eligible,
        "passed": passed,
        "elapsed_ms": elapsed_ms,
        "model_calls": calls,
    }


async def run_router_suite(models: list[str], limit: int, delay: float, case_ids: list[str] | None = None) -> list[dict[str, Any]]:
    from conversation.router import Router

    cases = select_cases(ROUTER_CASES, limit, case_ids)
    reports = []
    for model in models:
        provider = MeteredGroqProvider("router")
        llm = ModelOverride(provider, model, delay)
        model_results = []
        for case in cases:
            before_calls = llm.calls
            started = time.monotonic()
            try:
                router = Router(llm)
                messages = case.get("messages") or [{"role": "user", "content": case["text"]}]
                action = await router.route(
                    text=case["text"],
                    messages=messages,
                    tool_activity=[],
                    active_directory=case.get("active_directory"),
                )
            except Exception as error:
                action = {"type": "error", "error": f"{type(error).__name__}: {error}"}
            elapsed_ms = round((time.monotonic() - started) * 1000, 1)
            scored = evaluate_router_case(case, action, elapsed_ms, llm.calls - before_calls)
            scored["routing_source"] = "model" if llm.calls > before_calls else "deterministic"
            model_results.append(scored)
        reports.append({
            "suite": "router",
            "model": model,
            "results": model_results,
            "summary": summarize_model(model_results, provider.http_records, llm.calls, llm.rate_limit_wait_ms),
        })
        await provider.close()
    return reports


async def run_app_agent_suite(models: list[str], limit: int, delay: float, case_ids: list[str] | None = None) -> list[dict[str, Any]]:
    from tools.mac import app_agent

    app_agent.UI_SETTLE_SECONDS = 0
    original_execute = app_agent.execute
    original_ask_json = app_agent._ask_json

    def dry_run_execute(action: dict, app: dict, runner: DryRunRunner) -> str:
        # The original executor is safe here because runner is always DryRunRunner.
        observed = original_execute(action, app, runner)
        return f"DRY-RUN ONLY: {observed}; no real macOS operation was performed"

    async def capture_planner_action(llm, messages):
        action = await original_ask_json(llm, messages)
        if isinstance(action, dict):
            active_planner_actions.append(action)
        return action

    app_agent.execute = dry_run_execute
    app_agent._ask_json = capture_planner_action
    try:
        cases = select_cases(APP_CASES, limit, case_ids)
        apps = fake_apps()
        reports = []
        for model in models:
            provider = MeteredGroqProvider("app-agent")
            llm = ModelOverride(provider, model, delay)
            model_results = []
            for case in cases:
                before_calls = llm.calls
                runner = DryRunRunner()
                active_planner_actions = []
                started = time.monotonic()
                try:
                    result = await app_agent.run_app_task(
                        request=case["request"],
                        app=case["app"],
                        language=case.get("language", "en"),
                        llm=llm,
                        runner=runner,
                        apps=apps,
                        max_steps=int(case.get("max_steps", 6)),
                        settle=0,
                        allow_native_actions=False,
                    )
                except Exception as error:
                    from tools.result import ToolResult
                    result = ToolResult(ok=False, error="benchmark_exception", text=f"{type(error).__name__}: {error}")
                elapsed_ms = round((time.monotonic() - started) * 1000, 1)
                model_results.append(evaluate_app_case(
                    case, result, runner, elapsed_ms, llm.calls - before_calls, active_planner_actions
                ))
            reports.append({
                "suite": "app-agent",
                "model": model,
                "results": model_results,
                "summary": summarize_model(
                    model_results, provider.http_records, llm.calls, llm.rate_limit_wait_ms
                ),
            })
            await provider.close()
        return reports
    finally:
        app_agent.execute = original_execute
        app_agent._ask_json = original_ask_json


def summarize_model(
    results: list[dict[str, Any]],
    http_records: list[dict[str, Any]],
    model_calls: int,
    rate_limit_wait_ms: float = 0.0,
) -> dict[str, Any]:
    usages = [item.get("usage", {}) for item in http_records]

    def total(field: str) -> int:
        return sum(int(usage.get(field, 0) or 0) for usage in usages)

    reasoning_tokens = sum(
        int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0)
        for usage in usages
    )
    latencies = [float(item.get("elapsed_ms", 0)) for item in http_records]
    scored = [item for item in results if item.get("passed") is not None]
    passed = sum(bool(item.get("passed")) for item in scored)
    model_scored = [item for item in scored if item.get("routing_source") == "model"]
    deterministic_scored = [item for item in scored if item.get("routing_source") == "deterministic"]
    model_passed = sum(bool(item.get("passed")) for item in model_scored)
    has_routing_source = any("routing_source" in item for item in results)
    accuracy_pool = model_scored if has_routing_source else scored
    accuracy_passed = model_passed if has_routing_source else passed
    summary = {
        "cases": len(results),
        "scored_cases": len(scored),
        "passed": passed,
        "accuracy_percent": round(100 * accuracy_passed / len(accuracy_pool), 1) if accuracy_pool else None,
        "overall_accuracy_percent": round(100 * passed / len(scored), 1) if scored else None,
        "logical_model_calls": model_calls,
        "rate_limit_wait_ms": round(rate_limit_wait_ms, 1),
        "avg_case_elapsed_ms": round(
            sum(float(item.get("elapsed_ms", 0)) for item in results) / len(results), 1
        ) if results else None,
        "http_requests_including_retries": len(http_records),
        "input_tokens": total("prompt_tokens"),
        "output_tokens": total("completion_tokens"),
        "total_tokens": total("total_tokens"),
        "reasoning_tokens": reasoning_tokens,
        "avg_http_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else None,
        "http_statuses": {
            str(status): sum(1 for item in http_records if item.get("status") == status)
            for status in sorted({item.get("status") for item in http_records})
        },
        "rate_limit_headers_last_response": http_records[-1].get("headers", {}) if http_records else {},
    }
    if any("routing_source" in item for item in results):
        summary.update({
            "deterministic_cases": len(deterministic_scored),
            "model_routed_cases": len(model_scored),
            "model_scored_cases": len(model_scored),
            "model_passed_cases": model_passed,
        })
    if any("completion_state" in item for item in results):
        provider_errors = sum(item.get("completion_state") == "provider_error" for item in results)
        completed = sum(item.get("completion_state") == "completed" for item in results)
        max_steps = sum(item.get("completion_state") == "max_steps" for item in results)
        awaiting_confirmation = sum(
            item.get("completion_state") == "awaiting_confirmation" for item in results
        )
        summary.update({
            "provider_error_cases": provider_errors,
            "completed_cases": completed,
            "max_step_cases": max_steps,
            "awaiting_confirmation_cases": awaiting_confirmation,
        })
    return summary


async def main_async(args) -> None:
    router_models = args.models.split(",") if args.models else DEFAULT_MODELS["router"]
    app_models = args.models.split(",") if args.models else DEFAULT_MODELS["app-agent"]
    router_models = [model.strip() for model in router_models if model.strip()]
    app_models = [model.strip() for model in app_models if model.strip()]
    report: dict[str, Any] = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "note": "App Agent suite uses a fake macOS Runner; no real Mac operation was executed.",
        "results": [],
    }
    if args.suite in {"router", "both"}:
        report["results"].extend(await run_router_suite(router_models, args.limit, args.delay, args.case_ids))
    if args.suite in {"app-agent", "both"}:
        report["results"].extend(await run_app_agent_suite(app_models, args.limit, args.delay, args.case_ids))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nReport saved to: {args.output}")


def parse_args():
    parser = argparse.ArgumentParser(description="Compare ELSA model candidates safely.")
    parser.add_argument("--suite", choices=("router", "app-agent", "both"), default="router")
    parser.add_argument("--models", default="", help="Comma-separated model IDs; defaults are role-specific.")
    parser.add_argument("--case-id", default="", help="Run selected case ID(s), comma-separated; use with one suite.")
    parser.add_argument("--limit", type=int, default=8, help="Cases per model (default: 8; increase after a smoke run).")
    parser.add_argument("--delay", type=float, default=2.1, help="Minimum seconds between logical model calls.")
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON report path.")
    parser.add_argument("--check", action="store_true", help="Validate benchmark data without using the Groq API.")
    args = parser.parse_args()
    args.case_ids = [item.strip() for item in args.case_id.split(",") if item.strip()]
    if args.case_ids and args.suite == "both":
        parser.error("--case-id can only be used with --suite router or --suite app-agent")
    if args.limit < 1:
        parser.error("--limit must be at least 1")
    if args.delay < 0:
        parser.error("--delay cannot be negative")
    return args


if __name__ == "__main__":
    arguments = parse_args()
    if arguments.check:
        check_cases()
    else:
        asyncio.run(main_async(arguments))
