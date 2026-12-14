"""Discover playback commands from installed apps, never from a per-app fallback list.

Direct execution is deliberately limited to application-level commands declared
in the scripting dictionary. More complex or UI-only requests use app_do.
No private MediaRemote API, global media keys, or guessed playback state.
"""
from __future__ import annotations

import asyncio
import re
import time
import xml.etree.ElementTree as ET

from tools.mac import app_catalog, apps
from tools.mac.app_control import Runner, PROTECTED_BUNDLES, TERMINAL_BUNDLES, esc
from tools.mac.common import msg
from tools.result import ToolResult

# Generic operation vocabulary, not application-specific commands or answers.
COMMANDS = {"play": ("play",), "pause": ("pause",), "play_pause": ("playpause", "play pause"),
            "next": ("next track",), "previous": ("previous track",)}
MEDIA_CATEGORIES = {"music", "video", "entertainment"}


def playback_profile(xml: str) -> dict:
    root = ET.fromstring(xml)
    properties = {}
    classes = {}
    for node in root.iter():
        if node.tag == "class":
            classes.setdefault(node.get("name", ""), set()).update(p.get("name") for p in node.findall("property"))
        if ((node.tag == "class" and node.get("name") == "application") or
                (node.tag == "class-extension" and node.get("extends") == "application")):
            properties.update({p.get("name"): p.get("type") or "" for p in node.findall("property")})
    commands = set()
    for node in root.iter("command"):
        # A required object or parameter means the command is not safe to
        # issue at application level without inspecting the app's documents.
        params = node.findall("direct-parameter") + node.findall("parameter")
        if all(p.get("optional") == "yes" for p in params):
            commands.add(node.get("name", ""))
    track_properties = classes.get(properties.get("current track", ""), set())
    return {"commands": commands, "state": "player state" in properties,
            "track_name": "name" in track_properties, "artist": "artist" in track_properties}


def _target(app: dict) -> str:
    return 'application id "' + esc(app["bundle_id"]) + '"'


def _read(app: dict, profile: dict, runner: Runner) -> dict:
    state = {"app": app["name"], "bundle_id": app["bundle_id"], "state": "unknown"}
    if not profile["state"]:
        return state
    target = _target(app)
    try:
        raw = runner.osascript(f"tell {target} to get player state", timeout=5).strip().lower()
        if raw in {"playing", "paused", "stopped"}:
            state["state"] = raw
    except Exception:
        return state
    if state["state"] in {"playing", "paused"}:
        for field, term in (("track_name", "name"), ("artist", "artist")):
            if profile[field]:
                try:
                    value = runner.osascript(f"tell {target} to get {term} of current track", timeout=5).strip()
                    if value and value != "missing value":
                        state[field] = value
                except Exception:
                    pass
    return state


def _profile(app: dict, runner: Runner) -> dict:
    if not app.get("path") or not (app.get("scriptable") or app.get("sdef")):
        return {}
    try:
        # Prefer the declared dictionary when readable; fall back to sdef.
        from pathlib import Path
        declared = app.get("sdef")
        if declared:
            try:
                return playback_profile(Path(declared).read_text(encoding="utf-8"))
            except (OSError, ValueError, ET.ParseError):
                pass
        return playback_profile(runner.sdef(app["path"]))
    except Exception:
        return {}


def _eligible(app: dict) -> bool:
    bundle = app.get("bundle_id", "")
    return bool(bundle) and bundle not in PROTECTED_BUNDLES and bundle not in TERMINAL_BUNDLES and not app.get("background_only")


def _live(app: dict, processes: list[dict]) -> bool:
    return any(p.get("bundle_id") == app.get("bundle_id") for p in processes)


def _line(state: dict, language: str) -> str:
    labels = {"playing": ("در حال پخش", "playing"), "paused": ("متوقف موقت", "paused"),
              "stopped": ("متوقف", "stopped"), "unknown": ("نامشخص", "unknown")}
    label = msg(language, *labels[state["state"]])
    title = " — ".join(state[k] for k in ("track_name", "artist") if state.get(k))
    return f"{state['app']}: {label}" + (f" — {title}" if title else "")


def _direct(action: str, target: str, language: str, runner: Runner, catalog: list[dict],
            processes: list[dict]) -> ToolResult | dict:
    """Return a verified result, or an explicit app descriptor for generic planning.
    A failed or unverified mutation is NEVER retried through the generic agent.
    """
    auto = target.casefold() == "auto"
    if auto:
        candidates = [a for a in catalog if _eligible(a) and _live(a, processes)]
    else:
        app = app_catalog.exact_identity(target, catalog)
        if not app or not _eligible(app):
            return ToolResult(ok=False, error="app_not_found",
                              text=msg(language, "برنامهٔ مقصد پیدا نشد یا قابل کنترل نیست.", "The requested app was not found or cannot be controlled."))
        if not _live(app, processes):
            if action == "status":
                return ToolResult(text=msg(language, f"{app['name']} در حال اجرا نیست.", f"{app['name']} is not running."),
                                  data={"app": app["name"], "running": False})
            return app if action == "play" else ToolResult(ok=False, error="not_running",
                              text=msg(language, f"{app['name']} در حال اجرا نیست.", f"{app['name']} is not running."))
        candidates = [app]
    observed = []
    unknown = []
    for app in candidates:
        profile = _profile(app, runner)
        if not profile.get("state"):
            if not auto:
                return app
            if app.get("category") in MEDIA_CATEGORIES or (profile and profile["commands"] & {"play", "pause", "playpause"}):
                unknown.append(app["name"])
            continue
        state = _read(app, profile, runner)
        observed.append((app, profile, state))
        if state["state"] == "unknown":
            unknown.append(app["name"])
    if auto:
        if action == "status":
            lines = [_line(s, language) for _, _, s in observed]
            if not any(s["state"] == "playing" for _, _, s in observed):
                lines.insert(0, msg(language, "در رابط‌های قابل خواندن، پخش فعالی تأیید نشد.", "No active playback was confirmed through readable interfaces."))
            if unknown:
                lines.append(msg(language, "وضعیت تأیید نشد: ", "Unverified: ") + ", ".join(unknown))
            lines.append(msg(language, "این گزارش فقط اپ‌های دارای رابط پخش قابل خواندن را پوشش می‌دهد؛ پخش در مرورگر یا اپ‌های دیگر ممکن است دیده نشود.",
                             "This report covers readable playback interfaces only; browser and other app playback may not be visible."))
            return ToolResult(text="\n".join(lines), data={"states": [s for _, _, s in observed], "unverified": unknown, "scope": "scriptable_apps"})
        # For an untargeted change, don't select an app merely because it runs.
        playing = [row for row in observed if row[2]["state"] == "playing"]
        if len(playing) != 1 or unknown:
            return ToolResult(ok=False, error="ambiguous",
                              text=msg(language, "مقصد پخش مشخص نیست؛ اسم برنامه را بگو.", "The playback target is unclear; tell me which app."))
        app, profile, before = playing[0]
    else:
        app, profile, before = observed[0]
        if action == "status":
            if before["state"] == "unknown":
                return app
            return ToolResult(text=_line(before, language), data=before)
    command = next((c for c in COMMANDS[action] if c in profile["commands"]), None)
    if not command or before["state"] == "unknown":
        if not auto:
            return app
        return ToolResult(ok=False, error="unsupported", text=msg(language, "کنترل مستقیم این پخش تأیید نشد؛ اسم اپ را بگو.", "Direct playback control is unavailable; specify the app."))
    try:
        runner.osascript(f"tell {_target(app)} to {command}", timeout=10)
        time.sleep(0.4)
        after = _read(app, profile, runner)
    except Exception:
        return ToolResult(ok=False, error="unverified", text=msg(language, "نتیجهٔ فرمان پخش تأیید نشد؛ دوباره خودکار اجرا نمی‌کنم.", "Playback command outcome is unverified; I won't retry automatically."))
    if action == "play":
        verified = after["state"] == "playing"
    elif action == "pause":
        verified = after["state"] == "paused"
    elif action == "play_pause":
        verified = (before["state"], after["state"]) in {("playing", "paused"), ("paused", "playing"), ("stopped", "playing")}
    else:
        verified = bool(before.get("track_name") and after.get("track_name") and
                        (before["track_name"], before.get("artist")) != (after["track_name"], after.get("artist")))
    return ToolResult(ok=verified, error=None if verified else "unverified",
                      text=_line(after, language) if verified else msg(language, "فرمان ارسال شد ولی نتیجه قابل تأیید نیست: ", "Command sent, but outcome is unverified: ") + _line(after, language),
                      data={"before": before, "after": after, "verified": verified})


def _window_status(app: dict, language: str, runner: Runner) -> ToolResult:
    bundle = esc(app["bundle_id"])
    # Do not activate, start playback, inspect text fields, or infer playback
    # state from a window title. A title is only a local observation.
    script = f'''tell application "System Events"
    set candidates to every application process whose bundle identifier is "{bundle}"
    if (count of candidates) is not 1 then error "App process missing or ambiguous"
    set targetProcess to item 1 of candidates
    tell targetProcess to set names to name of every window
    set AppleScript's text item delimiters to linefeed
    return names as text
end tell'''
    titles = []
    try:
        raw = runner.osascript(script, timeout=3)
        titles = [line.strip()[:160] for line in raw.splitlines() if line.strip() and line.strip() != "missing value"][:5]
    except Exception:
        pass
    text = msg(language, f"وضعیت پخش {app['name']} قابل تأیید نیست.",
               f"I can't verify playback in {app['name']}.")
    if titles:
        text += msg(language, "\nعنوان پنجره‌های قابل خواندن (نه الزاماً رسانه در حال پخش): ",
                    "\nObserved window titles (not confirmed playing media): ") + " | ".join(titles)
    return ToolResult(ok=False, error="playback_unverified", text=text,
                      data={"app":app["name"],"state":"unknown","window_titles":titles})


async def media_control(action: str, target: str = "auto", language: str = "fa") -> ToolResult:
    action = action.strip().lower()
    target = target.strip() or "auto"
    if action == "toggle":
        action = "play_pause"
    if action not in {*COMMANDS, "status"}:
        return ToolResult(ok=False, error="invalid", text=msg(language, "عملیات مدیا معتبر نیست.", "Unknown media action."))
    runner = Runner()
    try:
        catalog = await asyncio.to_thread(app_catalog.load_catalog, max_age_hours=1/12)
        if target.casefold() != "auto" and not app_catalog.exact_identity(target, catalog):
            catalog = await asyncio.to_thread(app_catalog.load_catalog, rescan=True)
        processes = await asyncio.to_thread(apps.running_processes)
        if action == "play" and target.casefold() != "auto":
            entry = app_catalog.exact_identity(target, catalog)
            if entry and _eligible(entry) and not _live(entry, processes):
                profile = await asyncio.to_thread(_profile, entry, runner)
                if profile.get("state") and "play" in profile.get("commands", set()):
                    # No cloud planner needed to launch a declared player.
                    launched = await asyncio.to_thread(apps.app_action, "open", entry["bundle_id"], language)
                    processes = await asyncio.to_thread(apps.running_processes)
                    if not _live(entry, processes):
                        return ToolResult(ok=False, error="launch_unverified", text=msg(language, f"باز شدن {entry['name']} تأیید نشد.", f"I couldn’t verify that {entry['name']} opened."))
        result = await asyncio.to_thread(_direct, action, target, language, runner, catalog, processes)
    except Exception:
        return ToolResult(ok=False, error="unavailable", text=msg(language, "خواندن وضعیت زندهٔ اپ‌ها ممکن نشد.", "Could not read live app state."))
    if isinstance(result, ToolResult):
        return result
    if action == "status":
        # A simple status query must not activate a player or run a multi-step
        # cloud planner when no readable playback dictionary exists. Collect
        # window titles locally, distinguish them from actual playing media.
        return await asyncio.to_thread(_window_status, result, language, runner)
    # The explicit app is known, but its direct interface is insufficient.
    # Preserve the existing permission-aware generic planner, not another app.
    from tools.mac.app_agent import run_app_task
    request = {"status": "Read the current playback state and title, if available. Do not start playback.",
               "play": "Resume playback.", "pause": "Pause playback.",
               "play_pause": "Toggle playback.", "next": "Go to the next track.",
               "previous": "Go to the previous track."}[action]
    request += " Use only the requested app; verify the result from its real state."
    from llm.groq_provider import GroqRequestBudgetError, GroqInvalidJSONError
    try:
        return await run_app_task(request, result["bundle_id"], language, apps=catalog, runner=runner,
                                  locked_bundle=result["bundle_id"], read_only_ui=action == "status")
    except (GroqRequestBudgetError, GroqInvalidJSONError):
        return ToolResult(ok=False, error="planner_unavailable", text=msg(language,
                          f"کنترل مستقیم پخش در {result['name']} در دسترس نبود و مسیر هوشمند هم نتونست فرمان رو آماده کنه.",
                          f"I couldn’t prepare a playback command for {result['name']}. Its direct controls were unavailable."))
