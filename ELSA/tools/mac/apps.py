from __future__ import annotations

import subprocess
import time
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


def running_processes(osascript: Callable[..., str] | None = None) -> list[dict]:
    """Refuse an empty or malformed live process snapshot."""
    raw = (osascript or apple_script)(_PROCESS_SNAPSHOT_SCRIPT, timeout=15)
    rows = parse_process_snapshot(raw)
    if not rows or len(rows) != len([line for line in raw.splitlines() if line.strip()]):
        raise RuntimeError("Incomplete process snapshot")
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
            return msg(
                language,
                f"برنامه‌ی فعال و جلوی صفحه: {active['name']}",
                f"Foreground app: {active['name']}",
            )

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
                lines.append(f"- {p['name']}" + suffix)
            return msg(language, "برنامه‌های در حال اجرا:\n", "Running apps:\n") + "\n".join(lines)

        if not app_name:
            raise ValueError(msg(language, "اسم برنامه لازمه.", "App name is required."))

        # A status question explicitly asks for current installed state, so refresh
        # the catalog instead of trusting a possibly stale 24-hour cache.
        installed = app_catalog.load_catalog(rescan=True)
        entry = app_catalog.find_app(app_name, installed)
        state = app_runtime_state(entry, processes=processes, query=app_name)
        installed_text = (
            msg(language, "بله", "yes") if state["installed"] else
            msg(language, "در فهرست برنامه‌های نصب‌شده پیدا نشد", "not found in the installed-app catalog")
        )
        running_text = msg(language, "بله", "yes") if state["running"] else msg(language, "نه", "no")
        def label(value):
            return msg(language,"نامشخص","unknown") if value is None else msg(language,"بله","yes") if value else msg(language,"نه","no")
        foreground_text = label(state["foreground"])
        visible_text = label(state["visible"])
        display_name = (entry or {}).get("name") or state["process_name"] or app_name
        return msg(
            language,
            f"وضعیت {display_name}:\n- نصب‌شده در فهرست برنامه‌ها: {installed_text}\n- در حال اجرا: {running_text}\n- برنامه‌ی فعال جلوی صفحه: {foreground_text}\n- قابل‌مشاهده: {visible_text}",
            f"{display_name} status:\n- Installed-app catalog: {installed_text}\n- Running: {running_text}\n- Foreground: {foreground_text}\n- Visible: {visible_text}",
        )

    if not app_name:
        raise ValueError(msg(language, "اسم برنامه لازمه.", "App name is required."))

    if action not in {"open", "activate", "hide", "quit"}:
        raise ValueError(msg(language, "عملیات برنامه معتبر نیست.", "Unknown app action."))
    # Non-destructive lifecycle actions use the same unique observed identity.
    # Quit still requires an exact name/alias/bundle, not a prefix guess.
    resolve = app_catalog.resolve_launch_target if action in {"open", "activate", "hide"} else workflow.exact_app
    catalog = app_catalog.load_catalog(max_age_hours=1/60)
    entry = resolve(app_name, catalog)
    if entry is None:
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
            "open": (f"{name} باز و جلوی صفحه است.", f"{name} is open and in the foreground."),
            "activate": (f"{name} جلوی صفحه است.", f"{name} is foreground."),
            "hide": (f"{name} مخفی است.", f"{name} is hidden."),
            "quit": (f"{name} دیگر در حال اجرا نیست.", f"{name} is no longer running."),
        }
        return ToolResult(text=msg(language,*phrases[action]),data={"verification":"runtime_state","bundle_id":bundle,"action":action,"already":already})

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
        # Poll only the read-only postcondition, never reissue the mutation.
        # Launches can take longer than a hide/quit. Do not re-launch during
        # polling. A fast app returns immediately; slow apps get extra time.
        deadline = time.monotonic() + (5.0 if action in {"open", "activate"} else 2.0)
        for _ in range(16 if action in {"open", "activate"} else 5):
            if achieved(snapshot()):
                return success(False)
            if time.monotonic() >= deadline:
                break
            time.sleep(.25)
    except Exception:
        pass
    return ToolResult(ok=False,error="action_unverified",text=msg(language,
                      f"نتیجهٔ عملیات {name} تأیید نشد؛ فرمان رو خودکار تکرار نمی‌کنم.",
                      f"The outcome for {name} could not be verified; I will not automatically repeat the command."),
                      data={"bundle_id":bundle,"action":action,"verification":"unverified"})
