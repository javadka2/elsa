"""Local multi-app workflow state and verified file handoffs.

A handoff is an existing regular document, not arbitrary shell code or a
launchable installer. File existence is verified locally; opening a document
is not proof that its contents were edited or saved.
"""
from __future__ import annotations

import os
import re
import stat
import threading
import time
from pathlib import Path

APPROVAL_TTL = 300.0
MULTI_APP_STEPS = 12
_USED: dict[str, float] = {}
_LOCK = threading.Lock()
_BLOCKED_SUFFIXES = {".app", ".command", ".sh", ".scpt", ".applescript", ".pkg",
                     ".mpkg", ".dmg", ".workflow", ".terminal", ".tool", ".exe",
                     ".bat", ".ps1", ".desktop", ".webloc", ".url", ".inetloc",
                     ".py", ".rb", ".pl", ".js", ".jar"}


def claim_approval(nonce: str, issued_at: float) -> bool:
    now = time.monotonic()
    if not isinstance(nonce, str) or not nonce or type(issued_at) not in (int, float):
        return False
    if not 0 <= now - issued_at <= APPROVAL_TTL:
        return False
    with _LOCK:
        for key in list(_USED):
            if now - _USED[key] > APPROVAL_TTL:
                del _USED[key]
        if nonce in _USED:
            return False
        _USED[nonce] = issued_at
    return True


def exact_app(query: str, apps: list[dict]) -> dict | None:
    wanted = query.strip().casefold()
    if not wanted:
        return None
    ids = [a for a in apps if str(a.get("bundle_id", "")).casefold() == wanted]
    if ids:
        return ids[0] if len(ids) == 1 else None
    hits = [a for a in apps if wanted in {str(a.get(k, "")).casefold() for k in ("name", "file_name")}]
    return hits[0] if len(hits) == 1 else None


def mentioned_apps(request: str, apps: list[dict]) -> list[dict]:
    hits = []
    for app in apps:
        name = str(app.get("name", "")).strip()
        if len(name) < 3 or app.get("background_only"):
            continue
        match = re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", request, re.I)
        if match:
            hits.append((match.start(), -len(name), app))
    hits.sort(key=lambda hit: (hit[0], hit[1]))
    return [hit[2] for hit in hits]


def search_apps(query: str, apps: list[dict]) -> str:
    q = query.strip().casefold()
    if not q:
        raise ValueError("Specify an app name or category")
    matches = [a for a in apps if not a.get("background_only") and
               any(q in str(a.get(key, "")).casefold() for key in ("name", "file_name", "bundle_id", "category"))]
    return "\n".join(f"{a['name']} | {a['bundle_id']} | {a.get('category', '')}" for a in matches[:12]) or "No matching installed apps in catalog."


def fingerprint(path: str) -> dict:
    p = Path(path).expanduser()
    if not p.is_absolute():
        raise ValueError("Document path must be absolute")
    resolved = p.resolve(strict=True)
    s = resolved.stat()
    if (not stat.S_ISREG(s.st_mode) or s.st_mode & 0o111
            or p.suffix.casefold() in _BLOCKED_SUFFIXES
            or resolved.suffix.casefold() in _BLOCKED_SUFFIXES
            or any(part.casefold().endswith((".app", ".framework", ".bundle", ".pkg")) for part in resolved.parts)):
        raise ValueError("Handoff requires a regular non-executable document")
    return {"path": str(resolved), "device": s.st_dev, "inode": s.st_ino,
            "size": s.st_size, "mtime_ns": s.st_mtime_ns}


def handoff_source(action: dict, request: str, trace: list[dict]) -> dict:
    path = action["path"]
    source = action.get("source_step")
    # Exact string from the original user or a specific earlier observation.
    # This provenance is not authorization: the open is separately confirmed.
    if source is None:
        if path not in request:
            raise ValueError("Document path must come from the request or an observed step")
    else:
        if type(source) is not int or not 1 <= source <= len(trace):
            raise ValueError("Unknown source step")
        record = trace[source - 1]
        if record.get("status") != "observed" or record.get("step", {}).get("action") != "script":
            raise ValueError("Source must be a successful script observation containing the exact path")
        if path not in str(record.get("observation", "")).splitlines():
            raise ValueError("Exact path was not returned by the source step")
    return fingerprint(path)


def open_document(app: dict, handoff: dict, runner) -> str:
    from tools.mac import gui
    from tools.mac.app_control import PROTECTED_BUNDLES, TERMINAL_BUNDLES
    bundle = app.get("bundle_id")
    if not bundle or bundle in PROTECTED_BUNDLES | TERMINAL_BUNDLES or app.get("background_only"):
        raise ValueError("Document destination not permitted")
    if fingerprint(handoff["path"]) != handoff:
        raise RuntimeError("Document changed since approval; inspect again")
    runner.shell(["/usr/bin/open", "-b", bundle, handoff["path"]], timeout=15)
    # Dispatch to an explicit bundle; not the default handler. Verify foreground
    # without launching another app or reissuing the open.
    for _ in range(5):
        time.sleep(.2)
        try:
            if runner.osascript(gui.frontmost_script(app), timeout=5).strip().lower() == "true":
                return "DOCUMENT OPEN DISPATCHED to " + bundle + "; foreground verified. Document load/content still needs readback."
        except Exception:
            pass
    raise RuntimeError("Document open dispatched but destination foreground could not be verified")


def record_step(trace: list[dict], step: dict, app: dict, observation: str, **extra) -> dict:
    status = "refused" if observation.startswith("REFUSED:") else "error" if observation.startswith("ERROR:") or "READBACK UNAVAILABLE:" in observation else "observed"
    return {"number": len(trace)+1, "step": step, "bundle": app.get("bundle_id", ""),
            "app": app.get("name", ""), "status": status, "observation": observation, **extra}


def observation_message(record: dict) -> str:
    return f"Observation: {record['observation']}\n[step {record.get('number', '?')}; app {record.get('app', '?')}; bundle {record.get('bundle', '?')}; {record.get('status', 'unknown')}]"


def visited_apps(trace: list[dict]) -> list[str]:
    return list(dict.fromkeys(r["bundle"] for r in trace if r.get("bundle") and r.get("status") == "observed"))
