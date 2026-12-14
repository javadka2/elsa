"""Regression coverage for live installed/running/foreground app state."""
from __future__ import annotations

from unittest.mock import patch

from tools.mac import apps


def _snapshot():
    return [
        {"name": "Finder", "bundle_id": "com.apple.finder", "frontmost": True,
         "visible": True, "background_only": False},
        {"name": "Spotify", "bundle_id": "com.spotify.client", "frontmost": False,
         "visible": True, "background_only": False},
        {"name": "SpotHelper", "bundle_id": "com.spotify.helper", "frontmost": False,
         "visible": False, "background_only": True},
    ]


def test_parse_process_snapshot_keeps_runtime_dimensions_separate():
    raw = (
        "Finder\tcom.apple.finder\ttrue\ttrue\tfalse\n"
        "Spotify\tcom.spotify.client\tfalse\ttrue\tfalse\n"
        "SpotHelper\tcom.spotify.helper\tfalse\tfalse\ttrue\n"
    )
    parsed = apps.parse_process_snapshot(raw)
    assert len(parsed) == 3
    assert parsed[0]["frontmost"] and parsed[0]["visible"]
    assert parsed[1]["visible"] and not parsed[1]["frontmost"]
    assert parsed[2]["background_only"] and not parsed[2]["visible"]


def test_runtime_state_matches_by_bundle_id_and_does_not_confuse_installed_with_running():
    spotify = {"name": "Spotify", "file_name": "Spotify.app",
               "bundle_id": "com.spotify.client"}
    with patch.object(apps, "running_processes", return_value=_snapshot()):
        state = apps.app_runtime_state(spotify)
    assert state == {
        "installed": True, "running": True, "foreground": False,
        "visible": True, "process_name": "Spotify",
    }

    stopped = {"name": "IINA", "file_name": "IINA.app",
               "bundle_id": "com.colliderli.iina"}
    with patch.object(apps, "running_processes", return_value=_snapshot()):
        state = apps.app_runtime_state(stopped)
    assert state["installed"] is True and state["running"] is False
    assert state["foreground"] is False and state["visible"] is False


def test_foreground_and_list_use_live_snapshot():
    with patch.object(apps, "running_processes", return_value=_snapshot()):
        assert "Finder" in apps.app_action("foreground", language="en")
        listing = apps.app_action("list", language="en")
    assert "Finder" in listing and "foreground" in listing
    assert "Spotify" in listing
    assert "SpotHelper" not in listing
    hidden = _snapshot()
    hidden[1]["visible"] = False
    with patch.object(apps,"running_processes",return_value=hidden):
        assert "Spotify (hidden)" in apps.app_action("list",language="en")


def test_status_distinguishes_installed_running_foreground_and_visible():
    catalog = [
        {"name": "Spotify", "file_name": "Spotify.app",
         "bundle_id": "com.spotify.client"},
        {"name": "IINA", "file_name": "IINA.app",
         "bundle_id": "com.colliderli.iina"},
    ]
    with patch.object(apps, "running_processes", return_value=_snapshot()), \
         patch.object(apps.app_catalog, "load_catalog", return_value=catalog):
        spotify = apps.app_action("status", "Spotify", "en")
        iina = apps.app_action("status", "IINA", "en")
    assert spotify == "Yes, Spotify is running."
    assert iina == "No, IINA isn't running."


def test_mutations_require_live_postcondition_and_do_not_repeat():
    entry={"name":"Spotify","file_name":"Spotify","bundle_id":"com.spotify.client"}
    before=_snapshot()
    after=[p for p in before if p["bundle_id"] != entry["bundle_id"]]
    with patch.object(apps.app_catalog,"load_catalog",return_value=[entry]), \
         patch.object(apps,"running_processes",side_effect=[before,after]), \
         patch.object(apps,"apple_script") as command:
        result=apps.app_action("quit","Spotify","en")
        assert result.ok and command.call_count==1
    with patch.object(apps.app_catalog,"load_catalog",return_value=[entry]), \
         patch.object(apps,"running_processes",return_value=before), \
         patch.object(apps,"apple_script") as command, \
         patch.object(apps.time,"sleep"):
        result=apps.app_action("quit","Spotify","en")
        assert not result.ok and command.call_count==1
    conflict={**before[1],"bundle_id":"other.bundle"}
    assert not apps._matches_process("Spotify",entry,conflict)
    assert apps.parse_process_snapshot("Spotify\tcom.spotify.client\tunknown\tunknown\tfalse")[0]["visible"] is None

def test_open_existing_app_brings_it_forward():
    entry={"name":"Example Editor Plus","file_name":"Example Editor Plus","bundle_id":"org.example.Editor","aliases":["Editor"]}
    before=_snapshot()+[{"name":"Editor","bundle_id":entry["bundle_id"],"frontmost":False,"visible":False,"background_only":False}]
    after=[{**p,"frontmost":p["bundle_id"]==entry["bundle_id"],"visible":True} for p in before]
    with patch.object(apps.app_catalog,"load_catalog",return_value=[entry]), \
         patch.object(apps,"running_processes",return_value=after) as state, \
         patch.object(apps.subprocess,"run") as command:
        result=apps.app_action("open","Editor","en")
        assert result.ok and command.call_count==1 and result.text == "I opened Example Editor Plus."
        assert state.call_count == 1
        assert command.call_args.args[0] == ["/usr/bin/open","-b",entry["bundle_id"]]
    assert apps.app_catalog.resolve_launch_target("Example Editor",[entry]) == entry
    assert apps.app_catalog.resolve_launch_target("Editro",[entry]) is None

def test_open_and_show_always_reopen_arbitrary_app():
    entry={"name":"Design Studio Advanced","file_name":"Design Studio Advanced",
           "bundle_id":"org.example.design","aliases":["Design Studio"]}
    base={"name":"Design Studio","bundle_id":entry["bundle_id"],
          "frontmost":False,"visible":False,"background_only":False}
    active={**base,"frontmost":True,"visible":True}
    # Stopped, hidden, running behind another app, and already foreground:
    # each request dispatches exactly one reopen, then verifies live state.
    for prior in ([], [base], [{**base,"visible":True}], [active]):
        for action in ("open","activate"):
            snapshots=[prior,[active]] if prior != [active] else [[active]]
            with patch.object(apps.app_catalog,"load_catalog",return_value=[entry]), \
                 patch.object(apps,"running_processes",side_effect=snapshots), \
                 patch.object(apps.subprocess,"run") as launch, \
                 patch.object(apps.time,"sleep"):
                result=apps.app_action(action,"Design Studio","en")
                assert result.ok, result
                assert launch.call_count==1 and launch.call_args.args[0][-1]==entry["bundle_id"]
    # Reuse the same unique observed short name for hide, not arbitrary guesses.
    with patch.object(apps.app_catalog,"load_catalog",return_value=[entry]), \
         patch.object(apps,"running_processes",side_effect=[[active],[base]]), \
         patch.object(apps,"apple_script") as hide:
        assert apps.app_action("hide","Design","en").ok
        assert hide.call_count==1
    with patch.object(apps.app_catalog,"load_catalog",return_value=[entry]), \
         patch.object(apps.subprocess,"run") as launch:
        assert not apps.app_action("open","Desgin Studio","en").ok
        assert not launch.called
    with patch.object(apps.app_catalog,"load_catalog",return_value=[entry]), \
         patch.object(apps,"running_processes",return_value=[base]), \
         patch.object(apps.subprocess,"run") as launch, patch.object(apps.time,"sleep"):
        assert not apps.app_action("open","Design Studio","en").ok
        assert launch.call_count==1


def test_native_workspace_does_not_send_per_process_events():
    class NativeApp:
        def __init__(self, pid, name, bundle, hidden=False, policy=0):
            self.pid,self.name,self.bundle,self.hidden,self.policy=pid,name,bundle,hidden,policy
        def processIdentifier(self): return self.pid
        def localizedName(self): return self.name
        def bundleIdentifier(self): return self.bundle
        def isHidden(self): return self.hidden
        def isTerminated(self): return False
        def activationPolicy(self): return self.policy
    front=NativeApp(10,"Fresh Editor","org.example.editor")
    hidden=NativeApp(11,"Another App","org.example.other",True)
    helper=NativeApp(12,None,None,False,2)
    class Workspace:
        def frontmostApplication(self): return front
        def runningApplications(self): return [front,hidden,helper]
    rows=apps._workspace_rows(Workspace())
    assert rows[0]["frontmost"] is True and rows[0]["visible"] is True
    assert rows[1]["frontmost"] is False and rows[1]["visible"] is False
    assert rows[2]["background_only"] is True and rows[2]["bundle_id"] == ""

def test_status_rechecks_negative_and_never_guesses_identity():
    entry = {"name": "Spotify", "file_name": "Spotify", "bundle_id": "com.spotify.client"}
    absent = [p for p in _snapshot() if p["bundle_id"] != entry["bundle_id"]]
    with patch.object(apps.app_catalog, "load_catalog", return_value=[entry]), \
         patch.object(apps, "running_processes", side_effect=[absent, _snapshot()]) as state:
        assert apps.app_action("status", "Spotify", "en") == "Yes, Spotify is running."
        assert state.call_count == 2
    conflict = [*absent, {"name":"Spotify","bundle_id":"other.bundle","frontmost":False,"visible":True,"background_only":False}]
    with patch.object(apps.app_catalog, "load_catalog", return_value=[entry]), \
         patch.object(apps, "running_processes", return_value=conflict):
        result = apps.app_action("status", "Spotify", "en")
        assert not result.ok and result.error == "identity_unverified"


def test_own_hud_name_requires_observed_bundle_path():
    from pathlib import Path
    hud = Path(apps.__file__).resolve().parents[3] / "ui/node_modules/electron/dist/Electron.app"
    assert apps._display_process_name({"name":"Electron","bundle_path":str(hud)}) == "ELSA"
    assert apps._display_process_name({"name":"Electron","bundle_path":"/Applications/Another/Electron.app"}) == "Electron"
    assert apps._display_process_name({"name":"Electron"}) == "Electron"


if __name__ == "__main__":
    tests=[fn for name,fn in globals().copy().items() if name.startswith("test_") and callable(fn)]
    for fn in tests:
        fn()
    print(f"App runtime checks passed ({len(tests)})")
