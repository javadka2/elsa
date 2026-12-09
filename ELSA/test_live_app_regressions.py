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
    for wording in ("Play Blue in Green on Studio Editor","Play jazz on Studio Editor","Play music on Studio Editor and open Notes","How can I play music on Studio Editor?"):
        assert Router._deterministic_media_command(wording) is None, wording
    # The fast path must not treat a whole interrogative clause as an app.
    from unittest.mock import AsyncMock
    from conversation.prompts import build_router_prompt
    from tools import specs
    for wording in (
        "What version of macOS am I running?",
        "Which operating system is this computer running?",
        "What macOS version is installed on this Mac?",
        "نسخه سیستم عامل مک من چیه؟",
        "Explain how macOS works",
    ):
        assert Router._deterministic_app_query(wording) is None, wording
        semantic = AsyncMock(return_value={"type": "message"})
        with patch.object(Router, "_route_tool", semantic):
            await Router(NoLLM()).route(wording, [{"role": "user", "content": wording}])
        semantic.assert_awaited_once()
        assert "system_profile ->" in build_router_prompt(wording) or "operating system" in wording
    for wording in ("Is Safari running?", "Studio Editor running?", "Is Studio Editor open?"):
        assert Router._deterministic_app_query(wording)["arguments"]["action"] == "status", wording
    for wording in (
        "Search for a jazz playlist in Spotify without playing it",
        "Look for a jazz playlist in Studio Editor without playing it",
    ):
        with patch.object(specs, "installed_app_names", return_value=["studio editor", "spotify"]):
            semantic = AsyncMock(return_value={"type": "message"})
            with patch.object(Router, "_route_tool", semantic):
                await Router(NoLLM()).route(wording, [{"role": "user", "content": wording}])
            semantic.assert_awaited_once()
            assert "app_do ->" in build_router_prompt(wording)
    from tools.mac import system_profile as profile
    with patch.object(profile, "_hardware", side_effect=AssertionError("Unneeded hardware probe")), \\
         patch.object(profile, "_macos", return_value="macOS 99.1"), \\
         patch.object(profile, "_uptime", return_value="2h"):
        assert "macOS 99.1" in profile.system_profile("software", language="en")
    with patch.object(profile, "_out", return_value=""):
        assert "Couldn't verify the macOS version" in profile.system_profile("software", language="en")
    from conversation.engine import ConversationEngine
    assert ConversationEngine._is_tool_directive_reply('{"tool":"media_control","action":"status","target":"iina"}')
    assert not ConversationEngine._is_tool_directive_reply('{"title":"normal JSON"}')
    print("Live HUD regression contracts passed")

if __name__ == "__main__":
    asyncio.run(main())
