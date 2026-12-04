"""The app tool is offered when it is relevant, and the automation walk-through behaves."""
from __future__ import annotations

import tools.specs as specs
from conversation.prompts import build_router_prompt
from tools.mac import grant_automation as ga
from tools.mac.app_control import AutomationDenied, Runner


def test_app_tool_is_offered_for_app_requests_only():
    assert "app_do ->" in build_router_prompt("play some jazz on Spotify")
    assert "app_do ->" in build_router_prompt("پخش کن")
    assert "INSIDE an installed app" in build_router_prompt("send a message in Telegram")
    for text in ("hi", "what's your name", "I want a wake word for you", "write me a poem"):
        assert "app_do ->" not in build_router_prompt(text), text


def test_any_installed_app_name_brings_the_tool_in():
    saved = specs.installed_app_names
    specs.installed_app_names = lambda: ["notes", "windsurf", "finder"]
    try:
        assert "app_do ->" in build_router_prompt("add this to Notes")
        assert "app_do ->" in build_router_prompt("what is open in Windsurf")
        assert "apps" in specs.select_categories("what is open in Windsurf")
        assert "app_do ->" not in build_router_prompt("hello there")
    finally:
        specs.installed_app_names = saved


class WalkRunner(Runner):
    def __init__(self, running, denied=()):
        self.running, self.denied, self.scripts, self.opened = running, set(denied), [], []

    def osascript(self, script, timeout=25):
        self.scripts.append(script)
        if "get bundle identifier of every application process" in script:
            return ", ".join(self.running)
        for bundle in self.denied:
            if bundle in script and "to get name" in script:
                raise AutomationDenied("-1743")
        return "name"

    def shell(self, args, timeout=10, stdin=None):
        self.opened.append(args[-1])
        self.running.append(args[-1])
        return ""


APPS = [
    {"name": "Notes", "bundle_id": "com.apple.Notes", "scriptable": True},
    {"name": "Mail", "bundle_id": "com.apple.mail", "scriptable": True},
    {"name": "Telegram", "bundle_id": "ru.keepcoder.Telegram", "scriptable": False},
    {"name": "Passwords", "bundle_id": "com.apple.Passwords", "scriptable": True},
    {"name": "Hidden", "bundle_id": "x.hidden", "scriptable": True, "background_only": True},
]


def test_automation_walk_only_touches_running_apps_by_default():
    runner = WalkRunner(["com.apple.Notes"], denied=["com.apple.mail"])
    got = {r["app"]: r["status"] for r in ga.grant(APPS, runner)}
    assert got == {"Notes": "allowed", "Mail": "not_running"}                  # no launches, secrets/unscriptable/background skipped
    assert runner.opened == []


def test_launch_mode_starts_quits_and_reports_denials():
    runner = WalkRunner(["com.apple.Notes"], denied=["com.apple.mail"])
    got = {r["app"]: r["status"] for r in ga.grant(APPS, runner, launch=True, wait=0)}
    assert got == {"Notes": "allowed", "Mail": "denied"}
    assert runner.opened == ["com.apple.mail"]                                  # Notes was already open: left alone
    assert any('application id "com.apple.mail" to quit' in s for s in runner.scripts)
    assert not any('application id "com.apple.Notes" to quit' in s for s in runner.scripts)
    only = ga.grant(APPS, WalkRunner(["com.apple.Notes"]), only="note")
    assert [r["app"] for r in only] == ["Notes"]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"App routing tests passed ({len(tests)}/{len(tests)})")
