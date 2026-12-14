"""Offline contracts for generic, bundle-bound GUI primitives."""
from tools.mac import gui, app_control as ac, app_agent as agent

APP = {"name": "Arbitrary Editor", "bundle_id": "test.editor", "file_name": "Arbitrary Editor"}

def main():
    read = gui.snapshot_script(APP, offset=40)
    assert 'bundle identifier is "test.editor"' in read
    assert "MORE CONTROLS" in read and "n > 40" in read
    assert "AXSecureTextField" in read and "MENUS:" in read
    click = gui.select_script(APP, "Save", "AXButton", "Document")
    assert '(count of matches) is not 1' in click
    assert 'elRole is "AXButton"' in click and '"Document"' in click
    assert "if enabled of chosen is not true" in click
    assert "frontmost is not true" in click
    focus = gui.select_script(APP, "Search", focus=True)
    assert 'value of attribute "AXFocused" of chosen is not true' in focus
    menu = gui.menu_script(APP, ["File", "Export"])
    assert "every menu item" in menu and "Menu item disabled" in menu
    assert "click chosen" not in gui.menu_script(APP, ["File"], inspect=True)
    paste = gui.key_script(APP, {"key": "v", "modifiers": ["command"]}, editable=True)
    assert "AXFocusedUIElement" in paste and "AXSecureTextField" in paste
    assert "AXSecureTextField" in gui.key_script(APP, {"key":"return"})
    assert ac.classify_action({"action":"scroll","direction":"down"},{"bundle_id":"com.apple.Terminal"}).level == ac.CONFIRM
    assert paste.index("frontmost of targetProcess") < paste.index('keystroke "v"')
    assert ac.validate_action({"action":"scroll","direction":"down","pages":3})[0]
    assert not ac.validate_action({"action":"scroll","direction":"down","pages":99})[0]
    assert not ac.validate_action({"action":"key","key":"a","modifiers":["unknown"]})[0]
    assert not ac.validate_action({"action":"menu","path":["File"]})[0]
    assert ac.validate_action({"action":"read_menu","path":["File"]})[0]
    assert ac.classify_action({"action":"read_menu","path":["File"]},{"bundle_id":"com.apple.Passwords"}).level == ac.DENY

    class Runner:
        def __init__(self):
            self.calls = []
        def osascript(self, script, timeout=25):
            self.calls.append(script)
            if "click chosen" in script:
                return "CLICK DISPATCHED"
            if "FRONT WINDOW:" in script:
                return "FRONT WINDOW: Saved document"
            return ""
    runner = Runner()
    observation = agent.execute({"action":"press","label":"Save"}, APP, runner)
    assert "CLICK DISPATCHED" in observation and "Saved document" in observation
    assert len(runner.calls) == 3  # activate once, click once, observe once
    class FailedReadback(Runner):
        def osascript(self, script, timeout=25):
            if "FRONT WINDOW:" in script:
                self.calls.append(script)
                raise RuntimeError("unavailable")
            return super().osascript(script, timeout)
    runner = FailedReadback()
    observation = agent.execute({"action":"press","label":"Save"}, APP, runner)
    assert "unverified" in observation and len(runner.calls) == 3
    print("Universal GUI contract checks passed")

if __name__ == "__main__":
    main()
