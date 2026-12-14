"""App catalog + verified Accessibility probe. Offline: fake .app bundles, fake osascript."""
from __future__ import annotations

import json
import plistlib
import tempfile
import time
from pathlib import Path

import tools.mac.app_catalog as catalog
import tools.mac.ax_probe as probe


def make_app(root: Path, name: str, plist: dict, *, sdef=False, frameworks=(), intents=False, folder=""):
    app = root / folder / f"{name}.app" if folder else root / f"{name}.app"
    (app / "Contents" / "Resources").mkdir(parents=True)
    with open(app / "Contents" / "Info.plist", "wb") as handle:
        plistlib.dump({"CFBundleName": name, "CFBundleIdentifier": f"com.test.{name.lower()}", **plist}, handle)
    if sdef:
        (app / "Contents" / "Resources" / f"{name}.sdef").write_text("<dictionary/>")
    for framework in frameworks:
        (app / "Contents" / "Frameworks" / framework).mkdir(parents=True)
    if intents:
        (app / "Contents" / "Resources" / "Metadata.appintents").mkdir()
    return app


def build_root(tmp: str) -> Path:
    root = Path(tmp) / "Applications"
    root.mkdir()
    make_app(root, "Pages", {"NSAppleScriptEnabled": True, "CFBundleShortVersionString": "14.0"}, sdef=True, intents=True)
    make_app(root, "Spotify", {"OSAScriptingDefinition": "Spotify.sdef", "CFBundleURLTypes": [{"CFBundleURLSchemes": ["spotify"]}]}, sdef=True)
    make_app(root, "Telegram", {"CFBundleURLTypes": [{"CFBundleURLSchemes": ["tg", "telegram"]}]})
    make_app(root, "Slack", {}, frameworks=["Electron Framework.framework"])
    make_app(root, "MenuHelper", {"LSUIElement": True})
    make_app(root, "Console", {"LSApplicationCategoryType": "public.app-category.developer-tools"}, folder="Utilities")
    make_app(root, "Deep", {}, folder="Vendor/Suite")                      # depth 2: found
    make_app(root, "TooDeep", {}, folder="a/b/c")                           # depth 3: not scanned
    return root


def test_scan_reads_capabilities_from_the_bundles_themselves():
    with tempfile.TemporaryDirectory() as tmp:
        apps = {a["name"]: a for a in catalog.scan_apps([build_root(tmp)])}
        assert set(apps) == {"Pages", "Spotify", "Telegram", "Slack", "MenuHelper", "Console", "Deep"}, set(apps)
        pages, spotify, telegram, slack, helper = (apps[n] for n in ("Pages", "Spotify", "Telegram", "Slack", "MenuHelper"))
        assert pages["scriptable"] and pages["app_intents"] and "applescript" in pages["control_paths"] and pages["version"] == "14.0"
        assert spotify["scriptable"] and spotify["url_schemes"] == ["spotify"]
        assert not telegram["scriptable"] and telegram["url_schemes"] == ["tg", "telegram"]
        assert {"accessibility", "keyboard", "vision"} <= set(telegram["control_paths"])       # every GUI app is reachable
        assert slack["toolkit"] == "electron" and slack["ui_readability"] == "limited"
        assert helper["background_only"] and "accessibility" not in helper["control_paths"] and helper["ui_readability"] == "none"
        assert apps["Console"]["category"] == "developer-tools"


def test_same_app_in_two_places_is_listed_once():
    with tempfile.TemporaryDirectory() as tmp:
        first, second = Path(tmp) / "A", Path(tmp) / "B"
        first.mkdir(); second.mkdir()
        make_app(first, "Notes", {"CFBundleIdentifier": "com.apple.Notes"})
        make_app(second, "Notes", {"CFBundleIdentifier": "com.apple.Notes"})
        assert len(catalog.scan_apps([first, second])) == 1


def test_find_app_matches_names_ids_and_refuses_to_guess():
    with tempfile.TemporaryDirectory() as tmp:
        apps = catalog.scan_apps([build_root(tmp)])
        assert catalog.find_app("pages", apps)["name"] == "Pages"
        assert catalog.find_app("com.test.spotify", apps)["name"] == "Spotify"
        assert catalog.find_app("tele", apps)["name"] == "Telegram"          # unique prefix
        assert catalog.find_app("s", apps) is None                           # Spotify and Slack: ambiguous
        assert catalog.find_app("nothing", apps) is None and catalog.find_app("", apps) is None


def test_catalog_is_cached_and_rescanned_when_stale():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "catalog.json"
        calls = {"n": 0}
        real = catalog.scan_apps

        def counting():
            calls["n"] += 1
            return [{"name": "X", "bundle_id": "x", "file_name": "X"}]
        catalog.scan_apps = counting
        try:
            catalog.load_catalog(path=path)
            catalog.load_catalog(path=path)
            assert calls["n"] == 1                                            # second call used the file
            data = json.loads(path.read_text())
            data["generated_at"] = time.time() - 48 * 3600
            path.write_text(json.dumps(data))
            catalog.load_catalog(path=path)
            assert calls["n"] == 2                                            # stale: rescanned
            catalog.load_catalog(path=path, rescan=True)
            assert calls["n"] == 3
        finally:
            catalog.scan_apps = real


def test_tool_output_summarises_and_filters():
    with tempfile.TemporaryDirectory() as tmp:
        apps = catalog.scan_apps([build_root(tmp)])
        real = catalog.load_catalog
        catalog.load_catalog = lambda **k: apps
        try:
            overview = catalog.app_catalog(language="en")
            assert "7 apps installed" in overview.text and "scriptable" in overview.text
            one = catalog.app_catalog("telegram", language="en")
            assert "Telegram" in one.text and "links:tg,telegram" in one.text and "Pages" not in one.text
            assert "couldn't find" in catalog.app_catalog("zzz", language="en").text
            assert catalog.app_catalog("developer-tools", language="en").data["apps"][0]["name"] == "Console"
        finally:
            catalog.load_catalog = real


def run_probe(output=None, error=None):
    real, real_platform = probe.apple_script, probe.sys.platform

    def fake(script, timeout=20):
        if error:
            raise RuntimeError(error)
        return output
    probe.apple_script, probe.sys.platform = fake, "darwin"
    try:
        return probe.probe_accessibility()["status"], probe.effective_accessibility()
    finally:
        probe.apple_script, probe.sys.platform = real, real_platform


def test_accessibility_probe_distinguishes_real_working_from_flag_only():
    assert run_probe("Apple, Finder, File, Edit, View, Go, Window, Help") == ("working", True)
    assert run_probe("") == ("silent_empty", False)                                 # "trusted" but nothing comes back
    assert run_probe("Apple") == ("silent_empty", False)
    assert run_probe(error="execution error: osascript is not allowed assistive access. (-1719)") == ("accessibility_denied", False)
    assert run_probe(error="Not authorized to send Apple events to System Events. (-1743)") == ("automation_denied", False)
    assert run_probe(error="something odd") == ("error", None)


def test_probe_is_harmless_off_macos():
    from unittest.mock import patch
    with patch.object(probe.sys, "platform", "linux"), patch.object(probe, "apple_script", side_effect=AssertionError("unexpected OS call")):
        assert probe.probe_accessibility()["status"] == "unavailable" and probe.effective_accessibility() is None


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"App catalog tests passed ({len(tests)}/{len(tests)})")
