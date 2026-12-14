"""Offline contracts for window selection and coordinate input; no real screenshots."""
from unittest.mock import patch
import time
from tools.mac import visual, app_control as ac

APP = {"name":"Editor", "bundle_id":"test.editor"}
FRAME = "a"*24

def row(pid, wid, x, y, w, h, layer=0):
    return {"kCGWindowOwnerPID":pid, "kCGWindowNumber":wid, "kCGWindowLayer":layer,
            "kCGWindowAlpha":1, "kCGWindowBounds":{"X":x,"Y":y,"Width":w,"Height":h}}

def main():
    rows = [row(3,10,0,0,100,100,3),row(2,20,-500,100,800,400),row(2,21,0,0,500,500)]
    assert visual.choose_window(rows,2)["window"] == 20
    assert visual.point([-500,100,800,400],500,500) == (-100,300)
    assert visual.unobscured(rows,20,[(-100,300)])
    assert not visual.unobscured(rows,20,[(50,100-1)])
    covered = [row(9,99,-200,250,200,100)] + rows
    assert not visual.unobscured(covered,20,[(-100,300)])
    action = {"action":"mouse_click","frame":FRAME,"label":"Play","x":500,"y":500}
    assert ac.validate_action(action)[0]
    for bad in [{**action,"x":1001},{**action,"x":True},{**action,"frame":"guess"},{**action,"label":""}]:
        assert not ac.validate_action(bad)[0]
    assert ac.validate_action({**action,"action":"mouse_scroll","lines":-3})[0]
    assert not ac.validate_action({**action,"action":"mouse_scroll","lines":99})[0]
    assert ac.validate_action({**action,"action":"mouse_drag","to_x":800,"to_y":700})[0]
    with patch.object(visual,"enabled",return_value=False):
        assert ac.classify_action(action,APP).level == ac.DENY
    with patch.object(visual,"enabled",return_value=True):
        assert ac.classify_action(action,APP).level == ac.CONFIRM
        assert ac.classify_action({"action":"look"},APP).level == ac.AUTO
        assert ac.classify_action(action,{"bundle_id":"com.apple.Passwords"}).level == ac.DENY
        assert ac.classify_action(action,{"bundle_id":"com.apple.Terminal"}).level == ac.DENY
    frame = {"bundle":APP["bundle_id"],"frame":FRAME}
    trace = [{"step":{"action":"look"},"visual_frame":frame}]
    assert visual.latest_frame(trace,APP,action) == frame
    assert visual.latest_frame(trace,{"bundle_id":"other"},action) is None
    assert visual.latest_frame(trace+[{"step":{"action":"read"}}],APP,action) is None
    token = "b"*24
    captured = time.monotonic()
    visual.consume_frame(token, captured)
    try:
        visual.consume_frame(token, captured)
        raise AssertionError("frame replay allowed")
    except RuntimeError as exc:
        assert "already consumed" in str(exc)
    print("Visual control contract checks passed")

if __name__ == "__main__":
    main()
