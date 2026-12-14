"""Generic media contracts; no real app launches or LLM calls."""
from tools.mac.media import playback_profile, _direct
from tools.mac.app_catalog import find_app
from tools.result import ToolResult

XML = '''<dictionary><suite name="Playback">
<class name="application"><property name="player state" type="player state"/>
<property name="current track" type="track"/></class>
<class name="track"><property name="name" type="text"/><property name="artist" type="text"/></class>
<command name="play"/><command name="pause"/><command name="next track"/>
<command name="previous track"><direct-parameter type="document"/></command>
</suite></dictionary>'''

def app(name, bundle, scriptable=True):
    return {"name": name, "file_name": name, "bundle_id": bundle, "path": "/tmp/" + name + ".app",
            "scriptable": scriptable, "category": "music"}

class FakeRunner:
    def __init__(self):
        self.state = "playing"
        self.scripts = []
    def sdef(self, path):
        return XML
    def osascript(self, script, timeout=5):
        self.scripts.append(script)
        if script.endswith("to pause"):
            self.state = "paused"
        if script.endswith("get player state"):
            return self.state
        if script.endswith("get name of current track"):
            return "A real observed title"
        if script.endswith("get artist of current track"):
            return "An observed artist"
        return ""

def main():
    profile = playback_profile(XML)
    assert profile["state"] and profile["track_name"] and profile["artist"]
    assert "pause" in profile["commands"] and "previous track" not in profile["commands"]
    player = app("New Player", "test.new")
    other = app("Other Player", "test.other", False)
    catalog = [player, other]
    live = [{"bundle_id": "test.new"}, {"bundle_id": "test.other"}]
    runner = FakeRunner()
    result = _direct("pause", "New Player", "en", runner, catalog, live)
    assert result.ok and result.data["verified"] and result.data["after"]["state"] == "paused"
    assert all('application id "test.new"' in script for script in runner.scripts)
    assert _direct("play", "Other Player", "en", runner, catalog, live) == other
    assert _direct("play", "Missing Player", "en", runner, catalog, live).error == "app_not_found"
    assert _direct("play", "New", "en", runner, catalog, live).error == "app_not_found"
    assert _direct("pause", "auto", "en", runner, catalog, live).error == "ambiguous"
    assert _direct("status", "New Player", "en", runner, catalog, []).data["running"] is False
    assert find_app("Duplicate", [app("Duplicate", "test.a"), app("Duplicate", "test.b")]) is None
    from tools.mac.media import _window_status
    class WindowRunner:
        def osascript(self, script, timeout=5):
            assert "activate" not in script and 'test.other' in script
            assert timeout <= 3
            return "Observed video title"
    result = _window_status(other, "en", WindowRunner())
    assert not result.ok and result.data["state"] == "unknown"
    assert result.data["window_titles"] == ["Observed video title"]
    assert "not confirmed playing" in result.text
    print("Media discovery regression checks passed.")

if __name__ == "__main__":
    main()
