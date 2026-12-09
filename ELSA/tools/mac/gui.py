"""Bundle-bound, bounded Accessibility primitives using macOS System Events.

No app-specific UI layouts or coordinates. Selection is by an observed label,
optional AX role and front-window name. Ambiguity is an error, not a first match.
All OS calls remain injectable through the app agent's Runner.
"""
from __future__ import annotations

from tools.mac.app_control import esc, script_key


def _identity(app: dict) -> str:
    bundle = str(app.get("bundle_id") or "")
    if not bundle:
        raise ValueError("UI automation requires a known bundle identifier")
    return esc(bundle)


def _header(app: dict, *, foreground: bool = True) -> str:
    bundle = _identity(app)
    return (
        'tell application "System Events"\n'
        f'  set candidates to every application process whose bundle identifier is "{bundle}"\n'
        '  if (count of candidates) is not 1 then error "App process missing or ambiguous" number 9002\n'
        '  set targetProcess to item 1 of candidates\n'
        + ('  if frontmost of targetProcess is not true then error "Target app is not frontmost" number 9003\n'
           if foreground else '')
    )


def frontmost_script(app: dict) -> str:
    return _header(app) + '  return true\nend tell'


# Separate optional attributes so a missing name doesn't hide a valid title.
# A single canonical label is used for discovery and selection alike.
_LABEL = '''      set elLabel to ""
      try
        set elLabel to name of el as text
      end try
      if elLabel is "" or elLabel is "missing value" then
        try
          set elLabel to value of attribute "AXTitle" of el as text
        end try
      end if
      if elLabel is "" or elLabel is "missing value" then
        try
          set elLabel to description of el as text
        end try
      end if
      if elLabel is "missing value" then set elLabel to ""
      set elRole to ""
      set elSubrole to ""
      try
        set elRole to role of el as text
      end try
      try
        set elSubrole to subrole of el as text
      end try
      set elEnabled to "unknown"
      try
        set elEnabled to enabled of el as text
      end try
'''


def snapshot_script(app: dict, offset: int = 0, limit: int = 40) -> str:
    if type(offset) is not int or not 0 <= offset <= 300:
        raise ValueError("Invalid UI offset")
    if type(limit) is not int or not 1 <= limit <= 60:
        raise ValueError("Invalid UI page size")
    return _header(app) + f'''  tell targetProcess
    set out to "WINDOWS:" & linefeed
    repeat with w in (every window)
      try
        set out to out & my cleanText(name of w as text, 120) & linefeed
      end try
    end repeat
    set out to out & "MENUS:" & linefeed
    try
      repeat with m in (every menu bar item of menu bar 1)
        set out to out & my cleanText(name of m as text, 80) & " | "
      end repeat
    end try
    set out to out & linefeed
    if (count of windows) is 0 then return out & "NO WINDOW"
    set out to out & "FRONT WINDOW: " & my cleanText(name of window 1 as text, 120) & linefeed
    try
      set focusedEl to value of attribute "AXFocusedUIElement"
      set out to out & "FOCUSED ROLE: " & (role of focusedEl as text) & linefeed
    end try
    set pool to entire contents of window 1
    set n to 0
    set shown to 0
    repeat with el in pool
{_LABEL}
      if elSubrole is not "AXSecureTextField" and elRole is not "AXSecureTextField" then
        set elValue to ""
        try
          set elValue to value of el as text
          if elValue is "missing value" then set elValue to ""
        end try
        if elLabel is not "" or elValue is not "" then
          set n to n + 1
          if n > {offset} then
            if shown >= {limit} then return out & "MORE CONTROLS: read offset " & ({offset} + shown) as text
            set out to out & my cleanText(elRole, 60) & " | " & my cleanText(elLabel, 120) & " | enabled=" & elEnabled & " | " & my cleanText(elValue, 100) & linefeed
            set shown to shown + 1
          end if
        end if
      end if
    end repeat
    return out & "END OF CONTROLS"
  end tell
end tell

on cleanText(s, cap)
  set s to s as text
  if (length of s) > cap then set s to (text 1 thru cap of s) & "…"
  return s
end cleanText'''


def select_script(app: dict, label: str, role: str = "", window: str = "", *, focus: bool = False) -> str:
    if not label.strip():
        raise ValueError("A control label is required")
    window_guard = (
        f'    if (name of window 1 as text) is not "{esc(window)}" then error "Front window changed" number 9004\n'
        if window else ""
    )
    role_guard = f' and elRole is "{esc(role)}"' if role else ""
    operation = (
        '    if actualRole is not in {"AXTextField", "AXTextArea", "AXComboBox"} then error "Not an editable field" number 9005\n'
        '    set value of attribute "AXFocused" of chosen to true\n'
        '    if value of attribute "AXFocused" of chosen is not true then error "Focus not verified" number 9006\n'
        '    return "FOCUS VERIFIED"\n'
        if focus else '    click chosen\n    return "CLICK DISPATCHED"\n'
    )
    return _header(app) + f'''  tell targetProcess
    if (count of windows) is 0 then error "No window" number 9004
{window_guard}    set pool to entire contents of window 1
    set matches to {{}}
    repeat with el in pool
{_LABEL}
      if elLabel is "{esc(label)}"{role_guard} then set end of matches to contents of el
    end repeat
    if (count of matches) is not 1 then error "Control missing or ambiguous; read again or narrow role/window" number 9007
    set chosen to item 1 of matches
    set actualRole to role of chosen as text
    set actualSubrole to ""
    try
      set actualSubrole to subrole of chosen as text
    end try
    if actualRole is "AXSecureTextField" or actualSubrole is "AXSecureTextField" then error "Protected input" number 9008
    if enabled of chosen is not true then error "Control not enabled" number 9009
    if frontmost is not true then error "Target app lost focus" number 9003
{operation}  end tell
end tell'''


def menu_script(app: dict, path: list[str], *, inspect: bool = False) -> str:
    if not path or (not inspect and len(path) < 2):
        raise ValueError("A menu path requires a top-level menu and item")
    lines = [_header(app), '  tell targetProcess\n',
             f'    set matches to every menu bar item of menu bar 1 whose name is "{esc(path[0])}"\n',
             '    if (count of matches) is not 1 then error "Menu missing or ambiguous" number 9007\n',
             '    set chosen to item 1 of matches\n']
    for label in path[1:]:
        lines += [f'    set matches to every menu item of menu 1 of chosen whose name is "{esc(label)}"\n',
                  '    if (count of matches) is not 1 then error "Menu item missing or ambiguous" number 9007\n',
                  '    set chosen to item 1 of matches\n']
    if inspect:
        lines += ['    set out to ""\n',
                  '    set n to 0\n',
                  '    repeat with m in (every menu item of menu 1 of chosen)\n',
                  '      try\n',
                  '        set out to out & (name of m as text) & " | enabled=" & (enabled of m as text) & linefeed\n',
                  '        set n to n + 1\n',
                  '        if n >= 50 then return out & "… (cut)"\n',
                  '      end try\n',
                  '    end repeat\n',
                  '    return out\n']
    else:
        lines += ['    if enabled of chosen is not true then error "Menu item disabled" number 9009\n',
                  '    if frontmost is not true then error "Target app lost focus" number 9003\n',
                  '    click chosen\n    return "MENU CLICK DISPATCHED"\n']
    return "".join(lines) + '  end tell\nend tell'


def key_script(app: dict, action: dict, *, editable: bool = False, repeats: int = 1) -> str:
    if type(repeats) is not int or not 1 <= repeats <= 3:
        raise ValueError("Invalid key repeat count")
    prefix = 'tell application "System Events" to '
    raw = script_key(action)
    if not raw.startswith(prefix):
        raise ValueError("Unexpected key builder")
    guard = '''  set focusedRole to ""
  set focusedSubrole to ""
  try
    set focusedEl to value of attribute "AXFocusedUIElement" of targetProcess
    set focusedRole to role of focusedEl as text
    try
      set focusedSubrole to subrole of focusedEl as text
    end try
  end try
  if focusedRole is "AXSecureTextField" or focusedSubrole is "AXSecureTextField" then error "Protected input" number 9008
'''
    if editable:
        guard += '  if focusedRole is not in {"AXTextField", "AXTextArea", "AXComboBox"} then error "No verified non-secure editable focus" number 9008\n'
    return _header(app) + guard + f'''  repeat {repeats} times
    if frontmost of targetProcess is not true then error "Target app lost focus" number 9003
    {raw[len(prefix):]}
  end repeat
  return "KEY DISPATCHED"
end tell'''
