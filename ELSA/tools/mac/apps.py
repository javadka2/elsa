from __future__ import annotations

import subprocess
import json
import time
from pathlib import Path
from collections.abc import Callable

from tools.mac.common import apple_script, esc_applescript, msg
from tools.mac import app_catalog, workflow
from tools.result import ToolResult


# Read runtime facts from macOS, not from chat history or the installed-app cache.
# A process may be installed, running in the background, visible, or frontmost;
# these are separate facts and must never be inferred from one another.
_PROCESS_SNAPSHOT_SCRIPT = r'''
tell application "System Events"
    set outputRows to {}
    repeat with p in (every application process)
            set processName to name of p as text
            set bundleID to ""
            set isFrontmost to "unknown"
            set isVisible to "unknown"
            set isBackgroundOnly to "unknown"
            try
                set bundleID to bundle identifier of p as text
            end try
            try
                set isFrontmost to frontmost of p
            end try
            try
                set isVisible to visible of p
            end try
            try
                set isBackgroundOnly to background only of p
            end try
            set rowText to processName & (ASCII character 9) & bundleID & (ASCII character 9) & (isFrontmost as text) & (ASCII character 9) & (isVisible as text) & (ASCII character 9) & (isBackgroundOnly as text)
            set end of outputRows to rowText
    end repeat
    set AppleScript's text item delimiters to linefeed
    set resultText to outputRows as text
    set AppleScript's text item delimiters to ""
    return resultText
end tell
'''


def parse_process_snapshot(raw: str) -> list[dict]:
    """Parse the stable tab-separated process snapshot returned by System Events."""
    processes: list[dict] = []
    for line in (raw or "").splitlines():
        fields = line.split("\t")
        if len(fields) != 5 or not fields[0].strip():
            continue
        name, bundle_id, frontmost, visible, background_only = fields
        def truth(value):
            value = value.strip().casefold()
            return True if value in {"true", "yes", "1"} else False if value in {"false", "no", "0"} else None
        processes.append({
            "name": name.strip(),
            "bundle_id": "" if bundle_id.strip().casefold() == "missing value" else bundle_id.strip(),
            "frontmost": truth(frontmost),
            "visible": truth(visible),
            "background_only": truth(background_only),
        })
    return processes


def _workspace_rows(workspace) -> list[dict]:
    """One local NSWorkspace snapshot; no per-process Apple Events."""
    front = workspace.frontmostApplication()
    front_pid = int(front.processIdentifier()) if front is not None else None
    rows = []
    for app in workspace.runningApplications():
        if app.isTerminated():
            continue
        pid = int(app.processIdentifier())
        bundle = str(app.bundleIdentifier() or "")
        bundle_path = ""
        try:
            url = app.bundleURL()
            bundle_path = str(url.path() or "") if url is not None else ""
        except (AttributeError, TypeError):
            pass
        rows.append({"name": str(app.localizedName() or bundle or f"PID {pid}"),
                     "bundle_id": bundle, "bundle_path": bundle_path, "frontmost": pid == front_pid if front_pid is not None else None,
                     "visible": not bool(app.isHidden()),
                     "background_only": int(app.activationPolicy()) == 2})
    return rows


# Same public AppKit API for installations without PyObjC. One subprocess,
# bounded timeout, no Accessibility permission or per-process Apple Events.
_WORKSPACE_JXA = r'''
ObjC.import('AppKit');
var ws = $.NSWorkspace.sharedWorkspace;
var front = ws.frontmostApplication;
function unwrap(v) { try { return ObjC.unwrap(v); } catch (_) { return null; } }
var frontPID = null;
try {
    var currentPID = Number(front.processIdentifier);
    if (isFinite(currentPID) && currentPID > 0) frontPID = currentPID;
} catch (_) {}
var apps = ws.runningApplications;
var rows = [];
for (var i = 0; i < Number(apps.count); i++) {
    var a = apps.objectAtIndex(i);
    if (a.isTerminated) continue;
    var pid = Number(a.processIdentifier);
    var bundle = unwrap(a.bundleIdentifier) || "";
    var bundlePath = "";
    try { bundlePath = unwrap(a.bundleURL.path) || ""; } catch (_) {}
    rows.push({name: unwrap(a.localizedName) || bundle || ("PID " + pid),
               bundle_id: bundle, bundle_path: bundlePath, frontmost: frontPID === null ? null : pid === frontPID,
               visible: !a.isHidden, background_only: Number(a.activationPolicy) === 2});
}
JSON.stringify(rows);
'''


def running_processes(osascript: Callable[..., str] | None = None) -> list[dict]:
    """Live runtime facts, independent of Accessibility and the app catalog.

    The injected AppleScript path is retained for existing parser fixtures;
    production never falls back to the slow per-process System Events loop.
    """
    if osascript is not None:
        raw = osascript(_PROCESS_SNAPSHOT_SCRIPT, timeout=15)
        rows = parse_process_snapshot(raw)
        if len(rows) != len([line for line in raw.splitlines() if line.strip()]):
            raise RuntimeError("Incomplete process snapshot")
    else:
        try:
            from AppKit import NSWorkspace
        except ImportError:
            proc = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", _WORKSPACE_JXA],
                                  capture_output=True, text=True, timeout=3, check=True)
            rows = json.loads(proc.stdout)
        else:
            from objc import autorelease_pool
            with autorelease_pool():
                rows = _workspace_rows(NSWorkspace.sharedWorkspace())
        if not isinstance(rows, list) or not all(isinstance(p, dict) and isinstance(p.get("name"), str)
                  and isinstance(p.get("bundle_id"), str)
                  and all(p.get(k) is None or type(p.get(k)) is bool for k in ("frontmost","visible","background_only")) for p in rows):
            raise RuntimeError("Invalid native process snapshot")
    if not rows:
        raise RuntimeError("Empty process snapshot")
    return rows


def _matches_process(query: str, app: dict | None, process: dict) -> bool:
    names = {str(query or "").strip().casefold()}
    bundle_ids: set[str] = set()
    if app:
        names.update({
            str(app.get("name") or "").casefold(),
            str(app.get("file_name") or "").casefold(),
        })
        if app.get("bundle_id"):
            bundle_ids.add(str(app["bundle_id"]).casefold())
    if bundle_ids and process.get("bundle_id"):
        return process["bundle_id"].casefold() in bundle_ids
    return process["name"].casefold() in names


def app_runtime_state(
    app: dict | None,
    osascript: Callable[..., str] | None = None,
    *,
    processes: list[dict] | None = None,
    query: str = "",
) -> dict:
    """Keep installed-catalog membership separate from live process state."""
    processes = processes if processes is not None else running_processes(osascript)
    matches = [p for p in processes if _matches_process(query, app, p)]
    active = next((p for p in matches if p["frontmost"]), None)
    def flag(key):
        values = [p.get(key) for p in matches]
        if any(v is True for v in values):
            return True
        if any(v is None for v in values):
            return None
        return False
    visible = flag("visible")
    return {
        "installed": app is not None,
        "running": bool(matches),
        "foreground": flag("frontmost"),
        "visible": visible,
        "process_name": active["name"] if active else (matches[0]["name"] if matches else ""),
    }


def _display_process_name(process: dict) -> str:
    # The development Electron binary belongs to ELSA only if its observed
    # bundle path is this repository's actual HUD binary, not just its name.
    raw = process.get("bundle_path")
    if raw:
        hud = Path(__file__).resolve().parents[3] / "ui" / "node_modules" / "electron" / "dist" / "Electron.app"
        try:
            if Path(raw).resolve() == hud.resolve():
                return "ELSA"
        except (OSError, RuntimeError):
            pass
    return process["name"]


def app_action(action: str, app_name: str = "", language: str = "fa") -> str | ToolResult:
    action = action.strip().lower()
    app_name = app_name.strip()

    if action in {"list", "status", "foreground"}:
        try:
            processes = running_processes()
        except Exception:
            return ToolResult(ok=False,error="state_unavailable",text=msg(
                language,
                "نتونستم وضعیت برنامه‌های در حال اجرا رو از macOS بخونم. اجازه‌ی Automation برای System Events رو در تنظیمات حریم خصوصی مک بررسی کن.",
                "I couldn't read running-app state from macOS. Check the Automation permission for System Events in macOS Privacy & Security.",
            ))

        if action == "foreground":
            active = next((p for p in processes if p["frontmost"]), None)
            if not active:
                return ToolResult(ok=False,error="state_unavailable",text=msg(language, "برنامه‌ی پیش‌زمینه‌ای پیدا نکردم.", "I couldn't identify a foreground app."))
            name = _display_process_name(active)
            return msg(language, f"الان {name} جلوی صفحه‌ست.", f"{name} is currently in the foreground.")

        if action == "list":
            # Hidden foreground-capable apps are still running. Unknown
            # background classification is reported, not silently excluded.
            running = [p for p in processes if p["background_only"] is not True]
            if not running:
                return msg(language, "برنامه گرافیکی در حال اجرا پیدا نشد.", "No running GUI apps found.")
            lines = []
            for p in running:
                suffix = msg(language," ← فعال"," ← foreground") if p["frontmost"] is True else ""
                if p["visible"] is False:
                    suffix += msg(language," (مخفی)"," (hidden)")
                elif p["visible"] is None:
                    suffix += msg(language," (نمایش نامشخص)"," (visibility unknown)")
                lines.append(f"- {_display_process_name(p)}" + suffix)
            return msg(language, "برنامه‌های در حال اجرا:\n", "Running apps:\n") + "\n".join(lines)

        if not app_name:
            raise ValueError(msg(language, "اسم برنامه لازمه.", "App name is required."))

        # A status question explicitly asks for current installed state, so refresh
        # the catalog instead of trusting a possibly stale 24-hour cache.
        installed = app_catalog.load_catalog(max_age_hours=1/12)
        entry = app_catalog.exact_identity(app_name, installed)
        if entry is None:
            entry = app_catalog.exact_identity(app_name, app_catalog.load_catalog(rescan=True))
        state = app_runtime_state(entry, processes=processes, query=app_name)
        # A negative result immediately after opening may be a transient
        # workspace observation. Recheck once, without launching or guessing.
        if entry is not None and not state["running"]:
            try:
                fresh = running_processes()
                state = app_runtime_state(entry, processes=fresh, query=app_name)
                processes = fresh
            except Exception:
                return ToolResult(ok=False, error="state_unavailable", text=msg(language,
                    "نتونستم وضعیت برنامه رو با اطمینان بررسی کنم.", "I couldn't verify whether the app is running."))
        display_name = (entry or {}).get("name") or state["process_name"] or app_name
        if not state["running"]:
            if entry is None:
                return ToolResult(ok=False, error="app_not_found", text=msg(language,
                    f"برنامه‌ای با نام {app_name} پیدا نکردم.", f"I couldn't identify an app named {app_name}."))
            # Same visible name with a different bundle is ambiguous, not a
            # reason to trust a name over a verified identity.
            names = app_catalog.identity_names(entry)
            if any(p.get("name", "").casefold() in names and p.get("bundle_id") != entry.get("bundle_id") for p in processes):
                return ToolResult(ok=False, error="identity_unverified", text=msg(language,
                    f"نتونستم وضعیت واقعی {display_name} رو تأیید کنم.", f"I couldn't verify whether {display_name} is running."))
        print(f"[app-state] installed={state['installed']} running={state['running']} foreground={state['foreground']} snapshot_count={len(processes)}", flush=True)
        return msg(language,
            f"آره، {display_name} بازه." if state["running"] else f"نه، {display_name} باز نیست.",
            f"Yes, {display_name} is running." if state["running"] else f"No, {display_name} isn't running.",
        )

    if not app_name:
        raise ValueError(msg(language, "اسم برنامه لازمه.", "App name is required."))

    if action not in {"open", "activate", "hide", "quit"}:
        raise ValueError(msg(language, "عملیات برنامه معتبر نیست.", "Unknown app action."))
    # Non-destructive lifecycle actions use the same unique observed identity.
    # Quit still requires an exact name/alias/bundle, not a prefix guess.
    resolve = app_catalog.resolve_launch_target if action in {"open", "activate", "hide"} else workflow.exact_app
    catalog = app_catalog.load_catalog(max_age_hours=1/12)
    entry = resolve(app_name, catalog)
    if entry is None or (entry.get("path") and not Path(entry["path"]).is_dir()):
        entry = resolve(app_name, app_catalog.load_catalog(rescan=True))
    if not entry or not entry.get("bundle_id"):
        return ToolResult(ok=False, error="app_not_found",
                          text=msg(language, "برنامه با این نام دقیق پیدا نشد؛ اسم دقیقش رو بگو.", "No unique app with that exact name was found."))
    bundle = entry["bundle_id"]
    safe = esc_applescript(bundle)
    name = entry["name"]

    def snapshot():
        rows = running_processes()
        matches = [p for p in rows if p.get("bundle_id") == bundle]
        ambiguous = any(not p.get("bundle_id") and _matches_process(app_name, entry, p) for p in rows)
        if ambiguous:
            raise RuntimeError("Process identity could not be verified")
        return matches

    def achieved(rows):
        if action in {"open", "activate"}:
            return any(p.get("frontmost") is True and p.get("visible") is True for p in rows)
        if action == "hide":
            return bool(rows) and all(p.get("visible") is False for p in rows)
        return not rows

    def success(already):
        phrases = {
            "open": (f"{name} رو باز کردم.", f"I opened {name}."),
            "activate": (f"{name} رو آوردم جلوی صفحه.", f"I brought {name} to the front."),
            "hide": (f"{name} رو مخفی کردم." if not already else f"{name} از قبل مخفی بود.", f"I hid {name}." if not already else f"{name} was already hidden."),
            "quit": (f"{name} رو بستم." if not already else f"{name} از قبل بسته بود.", f"I closed {name}." if not already else f"{name} was already closed."),
        }
        return ToolResult(text=msg(language,*phrases[action]),data={"verification":"runtime_state","bundle_id":bundle,"action":action,"already":already})

    dispatched = False
    last_rows = None
    began = time.monotonic()
    try:
        # Open is a LaunchServices reopen request, even for an already active
        # process. A foreground app can still have no open document window.
        # Do not spend a full pre-action process scan on this unconditional
        # non-destructive request. Verify visibility and foreground afterward.
        if action in {"open", "activate"}:
            subprocess.run(["/usr/bin/open", "-b", bundle], check=True, timeout=15)
        else:
            before = snapshot()
            if achieved(before):
                return success(True)
            if action == "hide" and not before:
                return ToolResult(ok=False,error="not_running",text=msg(language,f"{name} در حال اجرا نیست.",f"{name} is not running."))
        if action == "hide":
            apple_script(f'tell application "System Events" to set visible of every application process whose bundle identifier is "{safe}" to false')
        elif action == "quit":
            apple_script(f'tell application id "{safe}" to quit')
        dispatched = True
        print(f"[app-latency] action={action} dispatch_ms={(time.monotonic()-began)*1000:.0f}", flush=True)
        # Poll only the read-only postcondition, never reissue the mutation.
        # Launches can take longer than a hide/quit. Do not re-launch during
        # polling. A fast app returns immediately; slow apps get extra time.
        deadline = time.monotonic() + (5.0 if action in {"open", "activate"} else 2.0)
        for _ in range(16 if action in {"open", "activate"} else 5):
            last_rows = snapshot()
            if achieved(last_rows):
                print(f"[app-latency] action={action} verified_ms={(time.monotonic()-began)*1000:.0f}", flush=True)
                return success(False)
            if time.monotonic() >= deadline:
                break
            time.sleep(.25)
    except Exception:
        pass
    if dispatched and action in {"open", "activate"} and last_rows:
        return ToolResult(ok=False,error="foreground_unverified",text=msg(language,
                          f"{name} در حال اجراست؛ درخواست نمایش ارسال شد اما پیش‌زمینه تأیید نشد.",
                          f"{name} is running. The show request was sent, but foreground could not be verified."),
                          data={"bundle_id":bundle,"verification":"running_only"})
    return ToolResult(ok=False,error="action_unverified",text=msg(language,
                      f"نتیجهٔ عملیات {name} تأیید نشد؛ فرمان رو خودکار تکرار نمی‌کنم.",
                      f"The outcome for {name} could not be verified; I will not automatically repeat the command."),
                      data={"bundle_id":bundle,"action":action,"verification":"unverified"})
