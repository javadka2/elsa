"""Apple Reminders app (syncs to the iPhone). ELSA's own `create_reminder`
only fires while ELSA is running; this one survives restarts."""
from __future__ import annotations

from datetime import datetime

from tools.mac.calendar import _as_date
from tools.mac.common import apple_script, esc_applescript, msg

SEP = "␟"


def build_add_script(content: str, due: datetime | None) -> str:
    props = f'name:"{esc_applescript(content)}"'
    prefix = ""
    if due is not None:
        prefix = _as_date("d1", due)
        props += ", due date:d1, remind me date:d1"
    return prefix + f'tell application "Reminders"\n  make new reminder with properties {{{props}}}\nend tell\nreturn "ok"\n'


LIST_SCRIPT = f'''
set out to ""
tell application "Reminders"
  set openOnes to (every reminder whose completed is false)
  set n to 0
  repeat with r in openOnes
    set n to n + 1
    if n > 25 then exit repeat
    set d to ""
    try
      set d to ((due date of r) as «class isot» as string)
    end try
    set out to out & (name of r) & "{SEP}" & d & linefeed
  end repeat
end tell
return out
'''


def apple_reminders_action(
    action: str = "list",
    content: str = "",
    when: str = "",
    language: str = "fa",
) -> str:
    action = action.strip().lower()
    if action == "add":
        if not content.strip():
            raise ValueError(msg(language, "متن یادآوری لازمه.", "The reminder text is required."))
        due = None
        if when.strip():
            due = datetime.fromisoformat(when.replace("Z", "+00:00"))
            if due.tzinfo is not None:
                due = due.astimezone().replace(tzinfo=None)
        apple_script(build_add_script(content.strip(), due), timeout=40)
        suffix = f" ({due:%Y-%m-%d %H:%M})" if due else ""
        return msg(language, f"توی اپ Reminders ثبت شد ✅ {content}{suffix}", f"Added to the Reminders app ✅ {content}{suffix}")
    if action == "list":
        raw = apple_script(LIST_SCRIPT, timeout=60)
        rows = [line.split(SEP) for line in raw.splitlines() if line.strip()]
        if not rows:
            return msg(language, "یادآوری باز نداری.", "You have no open reminders.")
        lines = [f"- {r[0]}" + (f" ({r[1][:16].replace('T', ' ')})" if len(r) > 1 and r[1] else "") for r in rows]
        return msg(language, "یادآورهای بازت:\n", "Your open reminders:\n") + "\n".join(lines)
    raise ValueError(msg(language, "عمل Reminders معتبر نیست (add یا list).", "Reminders action must be add or list."))
