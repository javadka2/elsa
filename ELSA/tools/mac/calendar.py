"""Calendar.app through AppleScript (first use shows a macOS Automation prompt)."""
from __future__ import annotations

from datetime import datetime, timedelta

from tools.mac.common import apple_script, esc_applescript, msg

SEP = "␟"


def _as_date(var: str, moment: datetime) -> str:
    """AppleScript lines that build a date without any locale-dependent parsing."""
    seconds = moment.hour * 3600 + moment.minute * 60 + moment.second
    return (
        f"set {var} to current date\n"
        f"set day of {var} to 1\n"
        f"set year of {var} to {moment.year}\n"
        f"set month of {var} to {moment.month}\n"
        f"set day of {var} to {moment.day}\n"
        f"set time of {var} to {seconds}\n"
    )


def build_list_script(days: int) -> str:
    return f'''
set startD to current date
set time of startD to 0
set endD to startD + ({days} * days)
set out to ""
tell application "Calendar"
  repeat with c in calendars
    try
      set evs to (every event of c whose start date ≥ startD and start date < endD)
      repeat with e in evs
        set out to out & (name of c) & "{SEP}" & (summary of e) & "{SEP}" & ((start date of e) as «class isot» as string) & "{SEP}" & ((end date of e) as «class isot» as string) & "{SEP}" & (allday event of e) & linefeed
      end repeat
    end try
  end repeat
end tell
return out
'''


def parse_events(output: str) -> list[dict]:
    events = []
    for line in output.splitlines():
        parts = line.split(SEP)
        if len(parts) < 5:
            continue
        try:
            start = datetime.fromisoformat(parts[2])
            end = datetime.fromisoformat(parts[3])
        except ValueError:
            continue
        events.append({"calendar": parts[0], "title": parts[1], "start": start, "end": end, "all_day": parts[4].strip().lower() == "true"})
    events.sort(key=lambda e: e["start"])
    return events


def format_events(events: list[dict], language: str) -> str:
    if not events:
        return msg(language, "توی این بازه رویدادی نداری.", "You have no events in that period.")
    lines, current_day = [], None
    for event in events:
        day = event["start"].date()
        if day != current_day:
            current_day = day
            lines.append(f"\n{day.isoformat()}")
        when = msg(language, "تمام‌روز", "all day") if event["all_day"] else f"{event['start']:%H:%M}–{event['end']:%H:%M}"
        lines.append(f"• {when}  {event['title']} ({event['calendar']})")
    return "\n".join(lines).strip()


def build_create_script(title: str, start: datetime, end: datetime, location: str, calendar: str) -> str:
    target = f'calendar "{esc_applescript(calendar)}"' if calendar else "(first calendar whose writable is true)"
    props = f'summary:"{esc_applescript(title)}", start date:d1, end date:d2'
    if location:
        props += f', location:"{esc_applescript(location)}"'
    return (
        _as_date("d1", start) + _as_date("d2", end)
        + f'tell application "Calendar"\n  tell {target}\n    make new event at end with properties {{{props}}}\n  end tell\nend tell\nreturn "ok"\n'
    )


def calendar_action(
    action: str = "list",
    days: int = 1,
    query: str = "",
    title: str = "",
    start: str = "",
    end: str = "",
    location: str = "",
    calendar: str = "",
    language: str = "fa",
) -> str:
    action = action.strip().lower()
    if action == "list":
        days = max(1, min(int(days), 60))
        events = parse_events(apple_script(build_list_script(days), timeout=60))
        if query.strip():
            events = [e for e in events if query.strip().lower() in e["title"].lower()]
        return format_events(events, language)
    if action == "create":
        if not title.strip() or not start.strip():
            raise ValueError(msg(language, "برای ساخت رویداد عنوان و زمان شروع لازمه.", "A title and a start time are required."))
        start_dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
        end_dt = datetime.fromisoformat(end.replace("Z", "+00:00")) if end.strip() else start_dt + timedelta(hours=1)
        if start_dt.tzinfo is not None:  # AppleScript dates are local
            start_dt = start_dt.astimezone().replace(tzinfo=None)
            end_dt = end_dt.astimezone().replace(tzinfo=None)
        apple_script(build_create_script(title.strip(), start_dt, end_dt, location.strip(), calendar.strip()), timeout=40)
        return msg(
            language,
            f"رویداد ثبت شد ✅\n{title}\n{start_dt:%Y-%m-%d %H:%M} تا {end_dt:%H:%M}",
            f"Event created ✅\n{title}\n{start_dt:%Y-%m-%d %H:%M} to {end_dt:%H:%M}",
        )
    raise ValueError(msg(language, "عمل تقویم معتبر نیست (list یا create).", "Calendar action must be list or create."))
