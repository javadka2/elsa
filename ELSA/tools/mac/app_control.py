"""Primitives for operating ANY Mac app, and the safety rules that guard them.

No per-app code lives here. The app agent (app_agent.py) lets the model plan with a few
generic primitives; this module turns each into a concrete macOS call and decides, before
anything runs, whether it may run (AUTO), needs the user's approval (CONFIRM) or is refused
(DENY). Everything that touches the system goes through ``Runner`` so tests can fake it.
"""
from __future__ import annotations

import re
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass

AUTO, CONFIRM, DENY = "auto", "confirm", "deny"


@dataclass(frozen=True)
class Decision:
    level: str
    reason: str = ""


# ----------------------------------------------------------------------------- apps that need extra care
# Communication apps: pressing Return there usually SENDS something to a person.
OUTWARD_BUNDLES = {
    "com.apple.mail", "com.apple.MobileSMS", "com.apple.FaceTime", "com.apple.mobilephone",
    "ru.keepcoder.Telegram", "net.whatsapp.WhatsApp", "com.tinyspeck.slackmacgap", "com.hnc.Discord",
    "org.whispersystems.signal-desktop", "com.microsoft.teams2", "us.zoom.xos",
}
# Anything typed into these is a command that will run.
TERMINAL_BUNDLES = {"com.apple.Terminal", "com.googlecode.iterm2", "dev.warp.Warp-Stable", "net.kovidgoyal.kitty"}
# Secrets live here: never read, never driven.
PROTECTED_BUNDLES = {"com.apple.Passwords", "com.apple.keychainaccess"}

# ----------------------------------------------------------------------------- AppleScript analysis
_DENY_SCRIPT = [
    (r"\bdo shell script\b", "runs a shell command"),
    (r"\badministrator privileges\b", "asks for administrator rights"),
    (r"\b(?:run|load|store) script\b", "runs another script"),
    (r"\bdo script\b", "runs a command in a terminal"),
    (r"\bkeystroke\b|\bkey code\b|\bclick\b|\bperform action\b", "drives the UI directly (use the key/press/menu actions so they are checked)"),
]
_CONFIRM_SCRIPT = [
    (r"\bdelete\b|\bremove\b|\berase\b|\bempty\b|\btrash\b", "deletes things"),
    (r"\bsend\b", "sends something to someone"),
    (r"\bquit\b|\brestart\b|\bshut down\b|\blog out\b|\bsleep\b", "quits an app or changes the Mac's power state"),
    (r"\beject\b|\bunmount\b", "ejects a disk"),
    (r"\bmove\b|\breplace\b|\boverwrite\b", "moves or overwrites things"),
    (r"\bclose\b", "closes windows or documents"),
    (r"\battendees?\b", "invites other people"),
]
# `set <these> ...` is fine (playback, volume); `set <anything else> of ... to ...` changes data.
_ACT_PROPERTIES = ("sound volume", "output volume", "player position", "shuffling", "repeating", "mute", "volume")


def _strip_script(script: str) -> str:
    text = re.sub(r"\(\*.*?\*\)", " ", script, flags=re.S)
    text = re.sub(r"--[^\n]*", " ", text)
    text = re.sub(r'"(?:\\.|[^"\\])*"', '""', text)             # string contents can't be commands
    return text.lower()


def classify_script(script: str) -> Decision:
    text = _strip_script(script)
    for pattern, why in _DENY_SCRIPT:
        if re.search(pattern, text):
            return Decision(DENY, why)
    for pattern, why in _CONFIRM_SCRIPT:
        if re.search(pattern, text):
            return Decision(CONFIRM, why)
    for line in text.splitlines():
        match = re.search(r"\bset\s+(.+?)\s+to\b", line)
        if not match:
            continue
        target = match.group(1).strip()
        if re.fullmatch(r"(?:the\s+)?\w+", target):               # a local variable
            continue
        if any(prop in target for prop in _ACT_PROPERTIES):
            continue
        return Decision(CONFIRM, "changes a property of something in the app")
    return Decision(AUTO)


# ----------------------------------------------------------------------------- UI action analysis
_RISKY_LABEL = re.compile(
    r"\b(?:delete|remove|erase|empty|trash|discard|clear all|reset|format|uninstall|quit|close all|log ?out|sign ?out|"
    r"shut ?down|restart|sleep|send|post|publish|share|submit|buy|purchase|pay|order|subscribe|unsubscribe|follow|unfollow|"
    r"block|report|leave|overwrite|replace|don.?t save|print|install|allow|grant|authorize|confirm)\b"
    r"|ارسال|فرستادن|بفرست|حذف|پاک|خرید|پرداخت|خروج|بستن|خاموش|ریستارت|نصب",
    re.IGNORECASE,
)
_RISKY_KEYS = {("q", ("command",)), ("w", ("command",)), ("delete", ("command",)), ("backspace", ("command",)),
               ("q", ("command", "option")), ("delete", ("command", "option"))}
_ALWAYS_CONFIRM_SCHEMES = {"tel", "facetime", "facetime-audio", "sms", "imessage", "file", "ssh", "telnet", "vnc", "smb", "afp"}
_DENIED_SCHEMES = {"javascript", "data", "vbscript"}
_KEY_ALIASES = {"enter": "return", "backspace": "delete", "esc": "escape", "cmd": "command", "opt": "option", "alt": "option", "ctrl": "control"}


def normalize_key(action: dict) -> tuple[str, tuple[str, ...]]:
    key = _KEY_ALIASES.get(str(action.get("key", "")).strip().lower(), str(action.get("key", "")).strip().lower())
    mods = tuple(sorted({_KEY_ALIASES.get(str(m).strip().lower(), str(m).strip().lower()) for m in action.get("modifiers") or []}))
    return key, mods


def classify_action(action: dict, app: dict | None) -> Decision:
    """Decide whether one planned step may run. `app` is the catalog entry (may be empty)."""
    kind = action.get("action")
    bundle = (app or {}).get("bundle_id", "")
    category = (app or {}).get("category", "")
    if kind in {"done", "give_up", "activate"}:
        return Decision(AUTO)
    if bundle in PROTECTED_BUNDLES:
        return Decision(DENY, "this app holds passwords and secrets; ELSA never reads or operates it")
    if kind in {"look", "mouse_click", "mouse_scroll", "mouse_drag"}:
        from tools.mac.visual import allowed, enabled
        if not enabled() or not allowed(app or {}):
            return Decision(DENY, "window vision is disabled or this app is excluded")
        if kind == "look":
            return Decision(AUTO)
        return Decision(CONFIRM, "coordinate input is estimated from an image; the control's meaning is not independently verified")
    if kind in {"terminal_probe", "package_info", "package_install", "installation_check"}:
        if kind == "installation_check":
            return Decision(AUTO)
        if bundle not in TERMINAL_BUNDLES:
            return Decision(DENY, "package and terminal diagnostics require an explicit terminal target")
        return Decision(CONFIRM, "installs an exact observed Homebrew package") if kind == "package_install" else Decision(AUTO)
    if kind in {"read", "read_menu", "find_apps", "verify_file"}:
        return Decision(AUTO)
    # Store navigation uses ordinary AX inspection; clicks and keys may start
    # a purchase or install even when a label is a price or a localized icon.
    if bundle == "com.apple.AppStore":
        if kind in {"script", "open_url"}:
            return Decision(DENY, "use the App Store's visible interface")
        if kind in {"menu", "press", "key"}:
            return Decision(CONFIRM, "App Store input may initiate a download, purchase or account action")
    if kind == "open_document":
        if not bundle or bundle in TERMINAL_BUNDLES or (app or {}).get("background_only"):
            return Decision(DENY, "document destination not permitted")
        return Decision(CONFIRM, "opens a verified local document in the specified app")
    if kind in {"focus", "scroll"}:
        if bundle in TERMINAL_BUNDLES:
            return Decision(CONFIRM, "interacts with a terminal input or view")
        return Decision(AUTO)
    if kind == "script":
        verdict = classify_script(str(action.get("script", "")))
        if verdict.level == AUTO and bundle in TERMINAL_BUNDLES:
            return Decision(CONFIRM, "this would run in a terminal")
        return verdict
    if kind in {"menu", "press"}:
        label = " > ".join(action.get("path") or []) if kind == "menu" else str(action.get("label", ""))
        if _RISKY_LABEL.search(label):
            return Decision(CONFIRM, f"“{label}” can send, delete or change something that is hard to undo")
        return Decision(AUTO)
    if kind == "type":
        if bundle in TERMINAL_BUNDLES:
            return Decision(CONFIRM, "typing into a terminal prepares a command")
        if len(str(action.get("text", ""))) > 4000:
            return Decision(DENY, "text is too long to type safely")
        return Decision(AUTO)
    if kind == "key":
        key, mods = normalize_key(action)
        if bundle in TERMINAL_BUNDLES:
            return Decision(CONFIRM, "a key press in a terminal can run a command")
        if (key, mods) in _RISKY_KEYS:
            return Decision(CONFIRM, "this shortcut closes or deletes")
        if key == "return" and (bundle in OUTWARD_BUNDLES or category == "social-networking"):
            return Decision(CONFIRM, "pressing Return in a messaging app sends what is typed")
        return Decision(AUTO)
    if kind == "open_url":
        scheme = str(action.get("url", "")).split(":", 1)[0].lower()
        if scheme in _DENIED_SCHEMES:
            return Decision(DENY, "this kind of link can run code")
        if scheme in _ALWAYS_CONFIRM_SCHEMES:
            return Decision(CONFIRM, f"a {scheme}: link starts a call, a message or opens files")
        return Decision(AUTO)
    return Decision(DENY, f"unknown action '{kind}'")


def validate_action(action: object) -> tuple[bool, str]:
    """Shape check for whatever the model produced."""
    if not isinstance(action, dict):
        return False, "the step must be a JSON object"
    kind = action.get("action")
    if kind in {"done", "give_up"}:
        return (isinstance(action.get("reply"), str) and bool(action["reply"].strip())), "done/give_up needs a non-empty reply"
    if kind in {"activate", "look"}:
        return True, ""
    if kind in {"mouse_click", "mouse_scroll", "mouse_drag"}:
        from tools.mac.visual import validate_mouse
        return validate_mouse(action)
    if kind in {"package_info", "package_install"}:
        from tools.mac.install import valid_package
        valid = valid_package(action.get("kind"), action.get("token"))
        if kind == "package_install":
            valid = valid and type(action.get("source_step")) is int and action["source_step"] > 0
        return bool(valid), "package action needs exact cask/formula token and install source step"
    if kind == "terminal_probe":
        from tools.mac.install import PROBES
        return isinstance(action.get("probe"), str) and action["probe"] in {*PROBES, "homebrew"}, "unknown diagnostic"
    if kind == "installation_check":
        name = action.get("name")
        return isinstance(name,str) and 0 < len(name.strip()) <= 160, "installation_check needs exact name or bundle ID"
    if kind == "find_apps":
        query = action.get("query")
        return isinstance(query, str) and 0 < len(query.strip()) <= 80, "find_apps needs an app name or category"
    if kind in {"open_document", "verify_file"}:
        path, source = action.get("path"), action.get("source_step")
        return (isinstance(path, str) and 0 < len(path) <= 4096 and (source is None or type(source) is int and source > 0)), "open_document needs exact path and optional source step"
    if kind == "read":
        offset = action.get("offset", 0)
        return (type(offset) is int and 0 <= offset <= 300), "read offset must be an integer from 0 to 300"
    if kind == "scroll":
        pages = action.get("pages", 1)
        return (action.get("direction") in ("up", "down") and type(pages) is int and 1 <= pages <= 3), "scroll needs up/down and 1-3 pages"
    if kind == "script":
        script = action.get("script")
        return (isinstance(script, str) and 0 < len(script) <= 4000), "script must be a string up to 4000 characters"
    if kind in {"menu", "read_menu"}:
        path = action.get("path")
        ok = isinstance(path, list) and (1 if kind == "read_menu" else 2) <= len(path) <= 6 and all(isinstance(p, str) and 0 < len(p) <= 80 for p in path)
        return ok, "menu needs a path list like [\"File\", \"Export…\"]"
    if kind in {"press", "focus"}:
        label = action.get("label")
        ok = isinstance(label, str) and 0 < len(label.strip()) <= 120
        ok = ok and all(isinstance(action.get(k, ""), str) and len(action.get(k, "")) <= 120 for k in ("role", "window"))
        return ok, "press/focus needs a label and optional observed role/window"
    if kind == "type":
        return (isinstance(action.get("text"), str) and bool(action["text"])), "type needs text"
    if kind == "key":
        mods = action.get("modifiers", [])
        if not isinstance(mods, list) or not all(isinstance(m, str) for m in mods):
            return False, "modifiers must be a list of strings"
        key, normalized = normalize_key(action)
        return (bool(key) and (key in KEY_CODES or len(key) == 1) and all(m in _MODIFIERS for m in normalized)), "invalid key or modifier"
    if kind == "open_url":
        url = action.get("url")
        return (isinstance(url, str) and re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", url) is not None and len(url) <= 600), "open_url needs a full URL"
    return False, f"unknown action '{kind}'"


# ----------------------------------------------------------------------------- AppleScript builders
KEY_CODES = {"return": 36, "tab": 48, "space": 49, "delete": 51, "escape": 53, "left": 123, "right": 124,
             "down": 125, "up": 126, "home": 115, "end": 119, "pageup": 116, "pagedown": 121, "forwarddelete": 117}
_MODIFIERS = {"command": "command down", "option": "option down", "control": "control down", "shift": "shift down"}


def esc(text: str) -> str:
    """Escape for an AppleScript string literal."""
    return str(text).replace("\\", "\\\\").replace('"', '\\"')


def script_activate(app: dict) -> str:
    target = f'application id "{esc(app["bundle_id"])}"' if app.get("bundle_id") else f'application "{esc(app["name"])}"'
    return f"tell {target} to activate"


def script_menu_click(process: str, path: list[str]) -> str:
    """Click File > Export… (any depth) in a running app's menu bar."""
    top, *rest = path
    if not rest:
        raise ValueError("a menu path needs at least a menu and an item")
    reference = f'menu bar item "{esc(top)}" of menu bar 1'
    for label in rest:                       # File > Export > PDF  ->  item PDF of menu 1 of item Export of menu 1 of bar item File
        reference = f'menu item "{esc(label)}" of menu 1 of {reference}'
    return (f'tell application "System Events"\n  tell process "{esc(process)}"\n    click {reference}\n  end tell\nend tell\nreturn "clicked"')


def script_press(process: str, label: str) -> str:
    """Click the first UI element of the front window whose name, title or description is `label`."""
    wanted = esc(label)
    return f'''tell application "System Events"
  tell process "{esc(process)}"
    set found to missing value
    set pool to entire contents of window 1
    repeat with el in pool
      try
        if (name of el is "{wanted}") or (title of el is "{wanted}") or (description of el is "{wanted}") then
          set found to el
          exit repeat
        end if
      end try
    end repeat
    if found is missing value then error "no element labelled {wanted}" number 9001
    click found
  end tell
end tell
return "pressed"'''


def script_snapshot(process: str, limit: int = 60) -> str:
    return f'''tell application "System Events"
  tell process "{esc(process)}"
    set out to ""
    set n to 0
    try
      set winNames to name of every window
      set out to out & "WINDOWS: " & (winNames as text) & linefeed
    end try
    try
      set pool to entire contents of window 1
      repeat with el in pool
        try
          set r to role description of el
          set label to ""
          try
            set label to name of el
          end try
          if label is missing value or label is "" then
            try
              set label to description of el
            end try
          end if
          set v to ""
          try
            set v to value of el as text
          end try
          if (label is not missing value and label is not "") or (v is not "" and v is not "missing value") then
            set out to out & r & " | " & label & " | " & v & linefeed
            set n to n + 1
            if n >= {int(limit)} then exit repeat
          end if
        end try
      end repeat
    end try
    return out
  end tell
end tell'''


def script_key(action: dict) -> str:
    key, mods = normalize_key(action)
    using = ""
    if mods:
        using = " using {" + ", ".join(_MODIFIERS[m] for m in mods if m in _MODIFIERS) + "}"
    if key in KEY_CODES:
        return f'tell application "System Events" to key code {KEY_CODES[key]}{using}'
    return f'tell application "System Events" to keystroke "{esc(key)}"{using}'


SCRIPT_FRONTMOST = 'tell application "System Events" to get name of first application process whose frontmost is true'
SCRIPT_PASTE = 'tell application "System Events" to keystroke "v" using command down'


# ----------------------------------------------------------------------------- reading results
def format_snapshot(raw: str, max_chars: int = 2200) -> str:
    lines = [line.strip() for line in (raw or "").splitlines() if line.strip()]
    text = "\n".join(lines) if lines else "(no readable controls: the app may expose little to Accessibility; try its menu, AppleScript or a link)"
    return text if len(text) <= max_chars else text[:max_chars] + "\n… (cut)"


def summarize_sdef(xml_text: str, max_chars: int = 2600) -> str:
    """A compact view of an app's AppleScript dictionary: what commands and objects exist."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return ""
    parts: list[str] = []
    for suite in root.iter("suite"):
        name = suite.get("name", "")
        if name in {"Standard Suite", "Text Suite", "Type Names Suite"}:
            continue
        commands = sorted({c.get("name", "") for c in suite.findall("command") if c.get("name")})
        classes = []
        for cls in suite.findall("class"):
            props = [p.get("name", "") for p in cls.findall("property") if p.get("name")][:10]
            classes.append(f'{cls.get("name", "")}({", ".join(props)})' if props else cls.get("name", ""))
        line = f"- {name}: "
        if commands:
            line += "commands " + ", ".join(commands)
        if classes:
            line += "; objects " + ", ".join(classes[:14])
        parts.append(line)
    text = "\n".join(parts)
    return text if len(text) <= max_chars else text[:max_chars] + "\n… (cut)"


def describe_step(action: dict, app_name: str, language: str = "en") -> str:
    """A human sentence for a step, used when asking the user to approve it."""
    kind = action.get("action")
    fa = language == "fa"
    if kind == "menu":
        path = " > ".join(action.get("path") or [])
        return f"منوی «{path}» را در {app_name} بزنم" if fa else f'choose the menu item "{path}" in {app_name}'
    if kind == "press":
        return f"دکمه‌ی «{action.get('label')}» را در {app_name} بزنم" if fa else f'press "{action.get("label")}" in {app_name}'
    if kind in {"mouse_click", "mouse_scroll", "mouse_drag"}:
        label = action["label"]
        details = f"{kind} at ({action['x']}, {action['y']})"
        if kind == "mouse_drag":
            details += f" to ({action['to_x']}, {action['to_y']})"
        if kind == "mouse_scroll":
            details += f", {action['lines']} lines"
        return (f"عملیات ماوس در {app_name} روی «{label}» (هدف تخمینی): {details}" if fa
                else f"{details} in {app_name}, estimated target: {label}")
    if kind == "focus":
        return f"فیلد «{action.get('label')}» در {app_name} را فعال کنم" if fa else f"focus the field {action.get('label')} in {app_name}"
    if kind == "scroll":
        return f"اسکرول {action.get('direction')} در {app_name} به اندازهٔ {action.get('pages', 1)} صفحه" if fa else f"scroll {action.get('direction')} in {app_name} by {action.get('pages', 1)} page(s)"
    if kind == "type":
        text = str(action.get("text", ""))
        shown = text if len(text) <= 80 else text[:80] + "…"
        return f"این متن را در {app_name} تایپ کنم: «{shown}»" if fa else f'type "{shown}" in {app_name}'
    if kind == "key":
        key, mods = normalize_key(action)
        combo = "+".join(list(mods) + [key])
        return f"کلید {combo} را در {app_name} بزنم" if fa else f"press {combo} in {app_name}"
    if kind == "open_document":
        return f"فایل «{action.get('path')}» را در {app_name} باز کنم" if fa else f"open document {action.get('path')} in {app_name}"
    if kind == "open_url":
        return f"این لینک را باز کنم: {action.get('url')}" if fa else f"open this link: {action.get('url')}"
    if kind == "script":
        script = str(action.get("script", "")).strip()
        shown = script if len(script) <= 300 else script[:300] + "…"
        return f"این اسکریپت را در {app_name} اجرا کنم:\n{shown}" if fa else f"run this script in {app_name}:\n{shown}"
    return f"{kind} در {app_name}" if fa else f"{kind} in {app_name}"


# ----------------------------------------------------------------------------- doing things (injectable)
class AutomationDenied(Exception):
    """macOS has not allowed ELSA to control this app (Automation permission)."""


class Runner:
    """The only place that touches the system. Tests replace it."""

    def osascript(self, script: str, timeout: int = 25) -> str:
        from tools.mac.common import apple_script
        try:
            return apple_script(script, timeout=timeout)
        except Exception as error:
            text = str(error)
            if "-1743" in text or "not authorized" in text.lower() or "not allowed assistive" in text.lower():
                raise AutomationDenied(text) from error
            raise

    def shell(self, args: list[str], timeout: int = 10, stdin: str | None = None) -> str:
        done = subprocess.run(args, input=stdin, capture_output=True, text=True, timeout=timeout, check=True)
        return done.stdout

    def open_url(self, url: str) -> None:
        subprocess.run(["/usr/bin/open", url], check=True, timeout=15)

    def sdef(self, app_path: str) -> str:
        done = subprocess.run(["/usr/bin/sdef", app_path], capture_output=True, text=True, timeout=15)
        return done.stdout
