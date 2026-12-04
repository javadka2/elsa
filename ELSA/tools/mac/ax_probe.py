"""Does Accessibility REALLY work for ELSA right now?

AXIsProcessTrusted() only says whether the process is on the allow list. On macOS 27
the permission moved to a per-user channel and developers report apps that are "trusted"
yet receive empty results. So this asks for something real: the menu bar items of Finder
(Finder always runs and always has a menu bar). Reading them needs Accessibility.
"""
from __future__ import annotations

import sys

from tools.mac.common import apple_script

_SCRIPT = 'tell application "System Events" to tell process "Finder" to get name of every menu bar item of menu bar 1'


def probe_accessibility(timeout: int = 10) -> dict:
    """status: working | automation_denied | accessibility_denied | silent_empty | unavailable | error"""
    if sys.platform != "darwin":
        return {"status": "unavailable", "items": 0, "detail": "not macOS"}
    try:
        output = apple_script(_SCRIPT, timeout=timeout)
    except FileNotFoundError:
        return {"status": "unavailable", "items": 0, "detail": "osascript missing"}
    except Exception as error:                                   # RuntimeError carries osascript's stderr
        text = str(error)
        low = text.lower()
        if "-1743" in text or "not authorized to send apple events" in low:
            return {"status": "automation_denied", "items": 0, "detail": text[:200]}
        if "-1719" in text or "-25211" in text or "assistive" in low or "not allowed" in low:
            return {"status": "accessibility_denied", "items": 0, "detail": text[:200]}
        return {"status": "error", "items": 0, "detail": text[:200]}
    items = [part.strip() for part in output.split(",") if part.strip()]
    if len(items) >= 3:                                          # Apple, Finder, File, Edit, ...
        return {"status": "working", "items": len(items), "detail": ""}
    return {"status": "silent_empty", "items": len(items),
            "detail": "The call succeeded but returned nothing: Accessibility is probably not effective for this process."}


def effective_accessibility() -> bool | None:
    status = probe_accessibility()["status"]
    if status == "working":
        return True
    if status in {"unavailable", "error"}:
        return None
    return False


if __name__ == "__main__":
    print(probe_accessibility())
