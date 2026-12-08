from __future__ import annotations

from collections.abc import Callable

from tools.mac.common import apple_script, esc_applescript, msg
from tools.mac import app_catalog


# Read runtime facts from macOS, not from chat history or the installed-app cache.
# A process may be installed, running in the background, visible, or frontmost;
# these are separate facts and must never be inferred from one another.
_PROCESS_SNAPSHOT_SCRIPT = r'''
tell application "System Events"
    set outputRows to {}
    repeat with p in (every application process)
        try
            set processName to name of p as text
            set bundleID to ""
            set isFrontmost to false
            set isVisible to false
            set isBackgroundOnly to false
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
        end try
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
        truth = lambda value: value.strip().casefold() in {"true", "yes", "1"}
        processes.append({
            "name": name.strip(),
            "bundle_id": bundle_id.strip(),
            "frontmost": truth(frontmost),
            "visible": truth(visible),
            "background_only": truth(background_only),
        })
    return processes


def running_processes(osascript: Callable[..., str] = apple_script) -> list[dict]:
    """Return a live process snapshot. Permission errors deliberately propagate."""
    return parse_process_snapshot(osascript(_PROCESS_SNAPSHOT_SCRIPT, timeout=15))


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
    return (
        bool(process.get("bundle_id")) and process["bundle_id"].casefold() in bundle_ids
    ) or process["name"].casefold() in names


def app_runtime_state(app: dict, osascript: Callable[..., str] = apple_script) -> dict:
    """Live runtime state for a catalog entry; installed does not imply running."""
    processes = running_processes(osascript)
    matches = [p for p in processes if _matches_process("", app, p)]
    active = next((p for p in matches if p["frontmost"]), None)
    visible = any(p["visible"] for p in matches)
    return {
        "installed": True,
        "running": bool(matches),
        "foreground": active is not None,
        "visible": visible,
        "process_name": active["name"] if active else (matches[0]["name"] if matches else ""),
    }


def _find_process(query: str, app: dict | None, processes: list[dict]) -> dict | None:
    return next((p for p in processes if _matches_process(query, app, p)), None)


def app_action(action: str, app_name: str = "", language: str = "fa") -> str:
    action = action.strip().lower()
    app_name = app_name.strip()

    if action in {"list", "status", "foreground"}:
        try:
            processes = running_processes()
        except Exception:
            return msg(
                language,
                "نتونستم وضعیت برنامه‌های در حال اجرا رو از macOS بخونم. اجازه‌ی Automation برای System Events رو در تنظیمات حریم خصوصی مک بررسی کن.",
                "I couldn't read running-app state from macOS. Check the Automation permission for System Events in macOS Privacy & Security.",
            )

        if action == "foreground":
            active = next((p for p in processes if p["frontmost"]), None)
            if not active:
                return msg(language, "برنامه‌ی پیش‌زمینه‌ای پیدا نکردم.", "I couldn't identify a foreground app.")
            return msg(
                language,
                f"برنامه‌ی فعال و جلوی صفحه: {active['name']}",
                f"Foreground app: {active['name']}",
            )

        if action == "list":
            # Hidden apps are still running, but this command intentionally lists
            # only visible GUI apps. The foreground app is marked from live state.
            visible = [p for p in processes if p["visible"] and not p["background_only"]]
            if not visible:
                return msg(language, "برنامه‌ی قابل‌مشاهده‌ای در حال اجرا نیست.", "No visible apps are running.")
            lines = [
                f"- {p['name']}" + (msg(language, " ← فعال", " ← foreground") if p["frontmost"] else "")
                for p in visible
            ]
            return msg(language, "برنامه‌های قابل‌مشاهده‌ی در حال اجرا:\n", "Visible running apps:\n") + "\n".join(lines)

        if not app_name:
            raise ValueError(msg(language, "اسم برنامه لازمه.", "App name is required."))

        # A status question explicitly asks for current installed state, so refresh
        # the catalog instead of trusting a possibly stale 24-hour cache.
        installed = app_catalog.load_catalog(rescan=True)
        entry = app_catalog.find_app(app_name, installed)
        process = _find_process(app_name, entry, processes)
        installed_text = (
            msg(language, "بله", "yes") if entry else
            msg(language, "در فهرست برنامه‌های نصب‌شده پیدا نشد", "not found in the installed-app catalog")
        )
        running_text = msg(language, "بله", "yes") if process else msg(language, "نه", "no")
        foreground_text = msg(language, "بله", "yes") if process and process["frontmost"] else msg(language, "نه", "no")
        visible_text = msg(language, "بله", "yes") if process and process["visible"] else msg(language, "نه", "no")
        display_name = (entry or {}).get("name") or (process or {}).get("name") or app_name
        return msg(
            language,
            f"وضعیت {display_name}:\n- نصب‌شده در فهرست برنامه‌ها: {installed_text}\n- در حال اجرا: {running_text}\n- برنامه‌ی فعال جلوی صفحه: {foreground_text}\n- قابل‌مشاهده: {visible_text}",
            f"{display_name} status:\n- Installed-app catalog: {installed_text}\n- Running: {running_text}\n- Foreground: {foreground_text}\n- Visible: {visible_text}",
        )

    if not app_name:
        raise ValueError(msg(language, "اسم برنامه لازمه.", "App name is required."))

    safe = esc_applescript(app_name)
    if action == "open":
        import subprocess
        subprocess.run(["/usr/bin/open", "-a", app_name], check=True)
        return msg(language, f"آره، {app_name} رو باز کردم.", f"Yep, I opened {app_name}.")
    if action == "activate":
        apple_script(f'tell application "{safe}" to activate')
        return msg(language, f"{app_name} رو آوردم جلو.", f"I brought {app_name} to the front.")
    if action == "hide":
        apple_script(f'tell application "System Events" to set visible of process "{safe}" to false')
        return msg(language, f"{app_name} رو مخفی کردم.", f"I hid {app_name}.")
    if action == "quit":
        apple_script(f'tell application "{safe}" to quit')
        return msg(language, f"{app_name} رو بستم.", f"I quit {app_name}.")

    raise ValueError(msg(language, "عملیات برنامه معتبر نیست.", "Unknown app action."))
