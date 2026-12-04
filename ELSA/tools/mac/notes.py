"""Notes.app through AppleScript: create, search, read."""
from __future__ import annotations

import html

from tools.mac.common import apple_script, esc_applescript, msg

SEP = "␟"


def build_create_script(title: str, body: str) -> str:
    html_body = f"<h1>{html.escape(title)}</h1>" + "".join(
        f"<div>{html.escape(line) or '<br>'}</div>" for line in body.splitlines()
    )
    return (
        'tell application "Notes"\n'
        f'  make new note with properties {{name:"{esc_applescript(title)}", body:"{esc_applescript(html_body)}"}}\n'
        'end tell\nreturn "ok"\n'
    )


def build_search_script(query: str, limit: int) -> str:
    q = esc_applescript(query)
    return f'''
set out to ""
tell application "Notes"
  set found to (every note whose name contains "{q}" or plaintext contains "{q}")
  set n to 0
  repeat with x in found
    set n to n + 1
    if n > {limit} then exit repeat
    set out to out & (name of x) & "{SEP}" & ((modification date of x) as «class isot» as string) & linefeed
  end repeat
end tell
return out
'''


def build_read_script(title: str) -> str:
    return f'''
tell application "Notes"
  set matches to (every note whose name is "{esc_applescript(title)}")
  if (count of matches) is 0 then return ""
  return plaintext of item 1 of matches
end tell
'''


def notes_action(
    action: str = "search",
    title: str = "",
    body: str = "",
    query: str = "",
    limit: int = 10,
    language: str = "fa",
) -> str:
    action = action.strip().lower()
    if action == "create":
        if not title.strip():
            raise ValueError(msg(language, "عنوان یادداشت لازمه.", "A note title is required."))
        apple_script(build_create_script(title.strip(), body), timeout=40)
        return msg(language, f"یادداشت «{title}» ساخته شد ✅", f"Note “{title}” created ✅")
    if action == "search":
        if not query.strip():
            raise ValueError(msg(language, "عبارت جست‌وجو لازمه.", "A search query is required."))
        raw = apple_script(build_search_script(query.strip(), max(1, min(int(limit), 30))), timeout=60)
        rows = [line.split(SEP) for line in raw.splitlines() if line.strip()]
        if not rows:
            return msg(language, "یادداشتی پیدا نکردم.", "I found no matching notes.")
        lines = [f"- {r[0]}" + (f" ({r[1][:10]})" if len(r) > 1 else "") for r in rows]
        return msg(language, "این یادداشت‌ها پیدا شد:\n", "Matching notes:\n") + "\n".join(lines)
    if action == "read":
        if not title.strip():
            raise ValueError(msg(language, "اسم دقیق یادداشت لازمه.", "The exact note title is required."))
        text = apple_script(build_read_script(title.strip()), timeout=40)
        if not text:
            return msg(language, "یادداشتی با این اسم پیدا نکردم.", "No note with that exact title.")
        return text[:6000]
    raise ValueError(msg(language, "عمل یادداشت معتبر نیست (create، search، read).", "Notes action must be create, search or read."))
