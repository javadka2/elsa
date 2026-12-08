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
    assert parsed[1]["running"] if "running" in parsed[1] else parsed[1]["visible"] is True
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
    assert "Installed-app catalog: yes" in spotify
    assert "Running: yes" in spotify and "Foreground: no" in spotify
    assert "Installed-app catalog: yes" in iina and "Running: no" in iina
