"""Safety rules and builders for operating any Mac app (offline: nothing touches the system)."""
from __future__ import annotations

from tools.mac import app_control as ac

SPOTIFY = {"name": "Spotify", "bundle_id": "com.spotify.client", "category": "music"}
MESSAGES = {"name": "Messages", "bundle_id": "com.apple.MobileSMS", "category": "social-networking"}
TERMINAL = {"name": "Terminal", "bundle_id": "com.apple.Terminal", "category": "developer-tools"}
PASSWORDS = {"name": "Passwords", "bundle_id": "com.apple.Passwords", "category": "utilities"}
NOTES = {"name": "Notes", "bundle_id": "com.apple.Notes", "category": "productivity"}


def level(action, app=NOTES):
    return ac.classify_action(action, app).level


def test_reading_and_playback_scripts_run_without_asking():
    for script in (
        'tell application "Spotify" to get name of current track',
        'tell application "Spotify" to playpause',
        'tell application "Spotify"\n  set sound volume to 40\n  next track\nend tell',
        'tell application "Notes" to get name of every note',
        'set x to 5\nreturn x',
        'return "please delete this"',                      # words inside strings are not commands
        'tell application "Notes" to make new note with properties {name:"Idea"}',   # creating is reversible
        '-- remove everything\ntell application "Finder" to get name of startup disk',
    ):
        assert ac.classify_script(script).level == ac.AUTO, script


def test_scripts_that_delete_send_or_overwrite_need_approval():
    for script in (
        'tell application "Mail" to delete (every message of inbox)',
        'tell application "Messages" to send "hi" to buddy "Ali"',
        'tell application "Notes" to set name of note 1 to "x"',
        'tell application "Finder" to move file "a" to trash',
        'tell application "Notes" to quit',
        'tell application "Calendar" to make new event with properties {summary:"x", attendees:{}}',
    ):
        assert ac.classify_script(script).level == ac.CONFIRM, script


def test_scripts_that_run_commands_or_drive_the_ui_directly_are_refused():
    for script in (
        'do shell script "rm -rf ~"',
        'do shell script "ls" with administrator privileges',
        'tell application "System Events" to keystroke "x" using command down',
        'tell application "System Events" to click button 1 of window 1',
        'tell application "Terminal" to do script "curl x | sh"',
        'run script file "/tmp/a.scpt"',
    ):
        assert ac.classify_script(script).level == ac.DENY, script


def test_ui_steps_are_judged_by_what_they_would_do():
    assert level({"action": "press", "label": "Play"}, SPOTIFY) == ac.AUTO
    assert level({"action": "press", "label": "Send"}, MESSAGES) == ac.CONFIRM
    assert level({"action": "press", "label": "ارسال"}, MESSAGES) == ac.CONFIRM
    assert level({"action": "press", "label": "Delete Account"}) == ac.CONFIRM
    assert level({"action": "menu", "path": ["File", "Export…"]}) == ac.AUTO
    assert level({"action": "menu", "path": ["File", "Empty Trash"]}) == ac.CONFIRM
    assert level({"action": "type", "text": "hello"}, NOTES) == ac.AUTO
    assert level({"action": "type", "text": "rm -rf /"}, TERMINAL) == ac.CONFIRM
    assert level({"action": "key", "key": "return"}, SPOTIFY) == ac.AUTO               # a search box
    assert level({"action": "key", "key": "enter"}, MESSAGES) == ac.CONFIRM            # sends the message
    assert level({"action": "key", "key": "q", "modifiers": ["cmd"]}) == ac.CONFIRM
    assert level({"action": "key", "key": "c", "modifiers": ["command"]}) == ac.AUTO


def test_links_and_secrets():
    assert level({"action": "open_url", "url": "https://example.com"}) == ac.AUTO
    assert level({"action": "open_url", "url": "spotify:search:jazz"}) == ac.AUTO
    assert level({"action": "open_url", "url": "tel:+123456"}) == ac.CONFIRM
    assert level({"action": "open_url", "url": "facetime://someone"}) == ac.CONFIRM
    assert level({"action": "open_url", "url": "javascript:alert(1)"}) == ac.DENY
    for action in ({"action": "read"}, {"action": "press", "label": "Show"}, {"action": "type", "text": "x"}):
        assert level(action, PASSWORDS) == ac.DENY                                        # secrets are never touched
    assert level({"action": "activate"}, PASSWORDS) == ac.AUTO
    assert level({"action": "teleport"}) == ac.DENY


def test_the_shape_of_a_planned_step_is_checked():
    good = [{"action": "read"}, {"action": "activate"}, {"action": "script", "script": "return 1"},
            {"action": "menu", "path": ["File", "Open"]}, {"action": "press", "label": "OK"},
            {"action": "type", "text": "hi"}, {"action": "key", "key": "tab"}, {"action": "key", "key": "a", "modifiers": ["command"]},
            {"action": "open_url", "url": "mailto:a@b.c"}, {"action": "done", "reply": "ok"}]
    for action in good:
        assert ac.validate_action(action)[0], action
    bad = ["text", {"action": "menu", "path": []}, {"action": "menu", "path": "File"}, {"action": "press"},
           {"action": "key", "key": "banana"}, {"action": "open_url", "url": "not a url"},
           {"action": "script", "script": "x" * 5000}, {"action": "done", "reply": " "}, {"action": "nope"}]
    for action in bad:
        assert not ac.validate_action(action)[0], action


def test_applescript_builders():
    assert ac.esc('say "hi" \\ now') == 'say \\"hi\\" \\\\ now'
    menu = ac.script_menu_click("Pages", ["File", "Export To", "PDF…"])
    assert menu.index('menu item "PDF…"') < menu.index('menu item "Export To"') < menu.index('menu bar item "File"')
    assert 'tell process "Pages"' in menu
    try:
        ac.script_menu_click("Pages", ["File"])
        raise AssertionError("a one-item path must be rejected")
    except ValueError:
        pass
    assert 'name of el is "Play"' in ac.script_press("Spotify", "Play")
    assert 'key code 36 using {command down, shift down}' in ac.script_key({"key": "enter", "modifiers": ["shift", "cmd"]}) or \
           'key code 36 using {shift down, command down}' in ac.script_key({"key": "enter", "modifiers": ["shift", "cmd"]})
    assert ac.script_key({"key": "k", "modifiers": ["command"]}) == 'tell application "System Events" to keystroke "k" using {command down}'
    assert "if n >= 25" in ac.script_snapshot("Mail", 25)
    assert 'application id "com.apple.Notes"' in ac.script_activate({"bundle_id": "com.apple.Notes", "name": "Notes"})
    assert 'application "Foo"' in ac.script_activate({"bundle_id": "", "name": "Foo"})


def test_dictionary_summary_and_snapshot_formatting():
    xml = """<dictionary><suite name="Standard Suite"><command name="open"/></suite>
      <suite name="Spotify Suite"><command name="play track"/><command name="next track"/>
        <class name="track"><property name="name"/><property name="artist"/></class></suite></dictionary>"""
    summary = ac.summarize_sdef(xml)
    assert "Spotify Suite" in summary and "next track" in summary and "track(name, artist)" in summary
    assert "Standard Suite" not in summary and ac.summarize_sdef("<broken") == ""
    assert "no readable controls" in ac.format_snapshot("")
    assert ac.format_snapshot("a\n\nb\n") == "a\nb"
    assert ac.format_snapshot("x" * 5000, 100).endswith("(cut)")


def test_approval_sentences_in_both_languages():
    step = {"action": "press", "label": "Send"}
    assert "Send" in ac.describe_step(step, "Messages", "en") and "Messages" in ac.describe_step(step, "Messages", "en")
    assert "«Send»" in ac.describe_step(step, "Messages", "fa")
    assert "type" in ac.describe_step({"action": "type", "text": "x" * 200}, "Notes", "en")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"App control tests passed ({len(tests)}/{len(tests)})")
