"""Ask macOS, app by app, to let ELSA control your scriptable apps.

macOS shows "Terminal wants to control <App>" the first time an app is addressed, and only
if that app is running. This walks the scriptable apps in the catalog and does that first
introduction for you, so every question is answered once instead of in the middle of a task.

    cd ELSA && .venv/bin/python -m tools.mac.grant_automation            # apps already running
    cd ELSA && .venv/bin/python -m tools.mac.grant_automation --launch   # also start the others briefly

Apps started by --launch are quit again afterwards; apps that were already open are left alone.
"""
from __future__ import annotations

import sys
import time

from tools.mac import app_catalog
from tools.mac.app_control import AutomationDenied, Runner

SKIP_BUNDLES = {"com.apple.ScriptEditor2", "com.apple.systempreferences", "com.apple.Terminal", "com.apple.keychainaccess",
                "com.apple.Passwords", "com.apple.shortcuts"}      # not worth a prompt (or never automated)


def running_bundles(runner: Runner) -> set[str]:
    raw = runner.osascript('tell application "System Events" to get bundle identifier of every application process')
    return {part.strip() for part in raw.split(",") if part.strip()}


def grant(apps: list[dict], runner: Runner, *, launch: bool = False, only: str = "", wait: float = 3.0) -> list[dict]:
    results: list[dict] = []
    running = running_bundles(runner)
    for app in apps:
        bundle = app.get("bundle_id", "")
        if not (app.get("scriptable") and bundle) or app.get("background_only") or bundle in SKIP_BUNDLES:
            continue
        if only and only.casefold() not in app["name"].casefold():
            continue
        launched = False
        if bundle not in running:
            if not launch:
                results.append({"app": app["name"], "status": "not_running"})
                continue
            try:
                runner.shell(["/usr/bin/open", "-g", "-j", "-b", bundle])     # background, hidden
                time.sleep(wait)
                launched = True
            except Exception as error:
                results.append({"app": app["name"], "status": "error", "detail": str(error)[:120]})
                continue
        try:
            runner.osascript(f'tell application id "{bundle}" to get name', timeout=60)   # the prompt appears here
            status = {"app": app["name"], "status": "allowed"}
        except AutomationDenied:
            status = {"app": app["name"], "status": "denied"}
        except Exception as error:
            status = {"app": app["name"], "status": "error", "detail": str(error)[:120]}
        if launched:
            try:
                runner.osascript(f'tell application id "{bundle}" to quit')
            except Exception:
                pass
        results.append(status)
    return results


def main(argv: list[str]) -> int:
    launch = "--launch" in argv
    only = next((argv[i + 1] for i, a in enumerate(argv) if a == "--only" and i + 1 < len(argv)), "")
    results = grant(app_catalog.load_catalog(), Runner(), launch=launch, only=only)
    labels = {"allowed": "✅ allowed", "denied": "❌ denied", "not_running": "⏸  not running", "error": "⚠️  error"}
    for item in results:
        print(f"{labels[item['status']]:16} {item['app']}" + (f"  ({item['detail']})" if item.get("detail") else ""))
    denied = [r["app"] for r in results if r["status"] == "denied"]
    idle = [r["app"] for r in results if r["status"] == "not_running"]
    if denied:
        print("\nDenied apps: System Settings > Privacy & Security > Automation, switch Terminal on for each:", ", ".join(denied))
    if idle:
        print("\nNot running (no prompt possible yet). Open them, or rerun with --launch:", ", ".join(idle[:12]) + ("…" if len(idle) > 12 else ""))
    return 1 if denied else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
