"""Offline regressions for generic live-HUD routing and renamed bundle identity."""
import asyncio
from unittest.mock import patch
from conversation.router import Router
from tools.mac import app_catalog

class NoLLM:
    async def chat(self, **kw):
        raise AssertionError("Unexpected cloud request")

async def main():
    app={"name":"Studio Editor Pro","file_name":"Studio Editor Pro","aliases":["Editor"],"bundle_id":"org.example.Editor"}
    assert app_catalog.exact_identity("Editor",[app]) == app
    assert app_catalog.resolve_launch_target("Studio Editor",[app]) == app
    assert app_catalog.resolve_launch_target("Editro",[app]) is None
    assert app_catalog.resolve_launch_target("Editor",[{**app,"background_only":True}]) is None
    assert app_catalog.resolve_launch_target("Studio Editor",[app,{**app,"bundle_id":"other.editor"}]) is None
    with patch.object(app_catalog,"load_catalog",return_value=[app]):
        for text, tool, args in [
            ("okay show me Editor","app_action",{"action":"activate","app_name":"editor"}),
            ("Which song is playing in Music?","media_control",{"action":"status","target":"music"}),
            ("What's playing on my laptop?","media_control",{"action":"status","target":"auto"}),
            ("What track is currently playing in New Player?","media_control",{"action":"status","target":"new player"}),
            ("What media is playing right now?","media_control",{"action":"status","target":"auto"}),
            ("Which audio is playing on this Mac?","media_control",{"action":"status","target":"auto"}),
            ("What music is playing in a New Player?","media_control",{"action":"status","target":"a new player"}),
            ("Which application is currently in the foreground?","app_action",{"action":"foreground"}),
        ]:
            result=await Router(NoLLM()).route(text,[{"role":"user","content":text}])
            assert result["tool"] == tool and result["arguments"] == args, (text,result)
    for action, wording in [("play","Can you play music on"),("play","Play music in"),("pause","Pause playback in"),("next","Next track in")]:
        result=await Router(NoLLM()).route(wording+" Studio Editor",[{"role":"user","content":wording+" Studio Editor"}])
        assert result["tool"] == "media_control" and result["arguments"] == {"action":action,"target":"studio editor"}, result
    # "the music" (from a real chat: «resume the music on spotify») is transport, not a track request
    for text, action, target in [("resume the music on spotify","play","spotify"),("Resume the music","play","auto"),
                                 ("continue the song","play","auto"),("pause my music","pause","auto")]:
        result=await Router(NoLLM()).route(text,[{"role":"user","content":text}])
        assert result["tool"] == "media_control" and result["arguments"] == {"action":action,"target":target}, (text,result)
    for wording in ("Play Blue in Green on Studio Editor","Play jazz on Studio Editor","Play music on Studio Editor and open Notes","How can I play music on Studio Editor?"):
        assert Router._deterministic_media_command(wording) is None, wording
    # Local read-only facts require no model, regardless of phrasing.
    for wording in (
        "What version of macOS am I running?",
        "Which operating system is this computer running?",
        "What macOS version is installed on this Mac?",
        "نسخه سیستم عامل مک من چیه؟",
        "OS version?",
        "What's my macOS version?",
        "Check the OS version on my laptop",
    ):
        result = await Router(NoLLM()).route(wording, [{"role": "user", "content": wording}])
        assert result["tool"] == "system_profile" and result["arguments"] == {"section": "os_version"}, (wording, result)
    for wording in ("Explain how macOS works", "What is macOS?", "What is the operating system?", "What version of macOS introduced Stage Manager?"):
        assert Router._deterministic_os_query(wording) is None, wording
    wording = "Explain how macOS works"
    assert await Router(NoLLM()).route(wording, [{"role": "user", "content": wording}]) == {"type": "message"}
    for wording in ("Is Safari running?", "Studio Editor running?", "Is Studio Editor open?"):
        assert Router._deterministic_app_query(wording)["arguments"]["action"] == "status", wording
    for wording in ("What apps are open?", "List running applications", "چه برنامه هایی بازن؟"):
        result = await Router(NoLLM()).route(wording, [{"role": "user", "content": wording}])
        assert result["tool"] == "app_action" and result["arguments"]["action"] == "list", (wording, result)
    spotify = {"name":"Spotify","file_name":"Spotify","bundle_id":"com.spotify.client","aliases":[]}
    with patch.object(app_catalog, "load_catalog", return_value=[app, spotify]):
        for wording, bundle in (
            ("Search for a jazz playlist in Spotify without playing it", "com.spotify.client"),
            ("Find a song in Spotify and play it", "com.spotify.client"),
            ("Look for a jazz playlist in Studio Editor Pro without playing it", "org.example.Editor"),
            ("Play Blue in Green in Spotify", "com.spotify.client"),
        ):
            result = await Router(NoLLM()).route(wording, [{"role": "user", "content": wording}])
            assert result["tool"] == "app_do" and result["arguments"] == {"app": bundle, "request": wording}, (wording, result)
        for wording in ("How do I search in Spotify?", "Find files in Studio Editor Pro", "Search for a song in Uninstalled Player"):
            assert Router._explicit_app_search(wording) is None, wording
    # The user-confirmed simple Spotify fast paths must stay model-free.
    for wording, tool, args in (
        ("open Spotify", "app_action", {"action": "open", "app_name": "Spotify"}),
        ("Start playing music in Spotify", "media_control", {"action": "play", "target": "spotify"}),
        ("Pause playback in Spotify", "media_control", {"action": "pause", "target": "spotify"}),
    ):
        result = await Router(NoLLM()).route(wording, [{"role": "user", "content": wording}])
        assert result["tool"] == tool and result["arguments"] == args, (wording, result)
    from tools.mac import system_profile as profile
    with (
        patch.object(profile, "_hardware", side_effect=AssertionError("Unneeded hardware probe")),
        patch.object(profile, "_macos", return_value="macOS 99.1"),
        patch.object(profile, "_uptime", return_value="2h"),
    ):
        assert "macOS 99.1" in profile.system_profile("software", language="en")
        assert profile.system_profile("os_version", language="en") == "You're running macOS 99.1."
        assert "macOS 99.1" in profile.system_profile("os_version", language="fa")
    with patch.object(profile, "_out", return_value=""):
        assert "Couldn't verify the macOS version" in profile.system_profile("software", language="en")
        assert "couldn't verify" in profile.system_profile("os_version", language="en")
    from conversation.engine import ConversationEngine
    assert ConversationEngine._is_tool_directive_reply('{"tool":"media_control","action":"status","target":"iina"}')
    assert not ConversationEngine._is_tool_directive_reply('{"title":"normal JSON"}')
    print("Live HUD regression contracts passed")

if __name__ == "__main__":
    asyncio.run(main())
