"""Timers, recurring reminders, folder organising, the daily brief and chat-history search."""
from __future__ import annotations

import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path

from config import HOME_CITY
from memory.service import search_messages
from reminders.service import (
    create_recurring,
    delete_recurring,
    list_recurring,
    upcoming_today,
)
from search.common import ensure_within_home, resolve_root
from tools.mac.common import msg
from tools.reminder_tools import create_reminder

DAY_NAMES_EN = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DAY_NAMES_FA = ["دوشنبه", "سه‌شنبه", "چهارشنبه", "پنج‌شنبه", "جمعه", "شنبه", "یکشنبه"]


# ---------------------------------------------------------------- timers / reminders
async def set_timer(minutes: float = 10, label: str = "", language: str = "fa") -> str:
    minutes = float(minutes)
    if not 0.1 <= minutes <= 24 * 60:
        raise ValueError(msg(language, "مدت تایمر باید بین چند ثانیه تا ۲۴ ساعت باشه.", "The timer must be between a few seconds and 24 hours."))
    when = (datetime.now().astimezone() + timedelta(minutes=minutes)).isoformat(timespec="seconds")
    content = label.strip() or msg(language, "تایمر تموم شد ⏱", "Your timer is done ⏱")
    await create_reminder(content=content, when=when, language=language)
    shown = f"{minutes:g}"
    return msg(language, f"تایمر {shown} دقیقه‌ای شروع شد ⏱ ({content})", f"{shown}-minute timer started ⏱ ({content})")


async def create_recurring_reminder(
    content: str,
    time: str = "08:00",  # noqa: A002 - name comes from the router JSON
    repeat: str = "daily",
    weekday: int | None = None,
    language: str = "fa",
) -> str:
    row = await create_recurring(content=content.strip(), rule=repeat, time_hm=time, weekday=weekday)
    names = DAY_NAMES_EN if language == "en" else DAY_NAMES_FA
    days = "، ".join(names[int(d)] for d in row.days.split(",")) if language != "en" else ", ".join(names[int(d)] for d in row.days.split(","))
    return msg(
        language,
        f"یادآوری تکرارشونده ثبت شد ✅ (#{row.id})\n{row.content}\nساعت {row.time_hm}، روزها: {days}",
        f"Recurring reminder created ✅ (#{row.id})\n{row.content}\nAt {row.time_hm}, days: {days}",
    )


async def list_recurring_reminders(language: str = "fa") -> str:
    rows = await list_recurring()
    if not rows:
        return msg(language, "یادآوری تکرارشونده‌ای نداری.", "You have no recurring reminders.")
    names = DAY_NAMES_EN if language == "en" else DAY_NAMES_FA
    lines = [f"#{r.id} {r.time_hm} {r.content} ({', '.join(names[int(d)] for d in r.days.split(','))})" for r in rows]
    return msg(language, "یادآورهای تکرارشونده:\n", "Recurring reminders:\n") + "\n".join(lines)


async def delete_recurring_reminder(id: int, language: str = "fa") -> str:  # noqa: A002
    removed = await delete_recurring(int(id))
    return msg(language, "حذف شد." if removed else "چنین یادآوری‌ای پیدا نکردم.", "Removed." if removed else "I couldn't find that reminder.")


# ---------------------------------------------------------------- organise a folder
CATEGORIES = {
    "Images": {"png", "jpg", "jpeg", "gif", "heic", "webp", "svg", "tif", "tiff", "bmp"},
    "Documents": {"pdf", "doc", "docx", "txt", "rtf", "md", "pages", "key", "numbers", "ppt", "pptx", "xls", "xlsx", "csv", "epub"},
    "Archives": {"zip", "rar", "7z", "tar", "gz", "tgz"},
    "Installers": {"dmg", "pkg"},
    "Videos": {"mp4", "mov", "mkv", "avi", "webm"},
    "Audio": {"mp3", "wav", "m4a", "flac", "aac", "ogg"},
    "Code": {"py", "js", "ts", "html", "css", "json", "ipynb", "sh", "swift", "java", "c", "cpp"},
}
PARTIAL = {"crdownload", "download", "part", "tmp", "partial"}
MIN_AGE_SECONDS = 600  # never touch something that is still downloading


def category_for(name: str) -> str | None:
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if extension in PARTIAL:
        return None
    for category, extensions in CATEGORIES.items():
        if extension in extensions:
            return category
    return None


def plan_organize(folder: Path, now: float | None = None) -> list[tuple[Path, Path]]:
    now = now or time.time()
    plan: list[tuple[Path, Path]] = []
    for entry in sorted(folder.iterdir()):
        if entry.name.startswith(".") or not entry.is_file() or entry.is_symlink():
            continue
        if now - entry.stat().st_mtime < MIN_AGE_SECONDS:
            continue
        category = category_for(entry.name)
        if category:
            plan.append((entry, folder / category / entry.name))
    return plan


def _unique(target: Path) -> Path:
    if not target.exists():
        return target
    for index in range(1, 1000):
        candidate = target.with_name(f"{target.stem} ({index}){target.suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError("too many name collisions")


def organize_folder(path: str = "downloads", apply: bool = False, confirm: bool = False, language: str = "fa") -> str:
    """Sort loose files into Images/Documents/... subfolders. Moves only, never deletes.
    Without apply+confirm it just shows the plan."""
    folder = resolve_root(path)
    ensure_within_home(folder)
    if not folder.is_dir():
        raise ValueError(msg(language, "این پوشه وجود نداره.", "That folder doesn't exist."))
    plan = plan_organize(folder)
    if not plan:
        return msg(language, "چیزی برای مرتب کردن نیست.", "Nothing to organize.")

    counts: dict[str, int] = {}
    for _source, target in plan:
        counts[target.parent.name] = counts.get(target.parent.name, 0) + 1
    summary = "، ".join(f"{name}: {count}" for name, count in sorted(counts.items()))

    if not (apply and confirm):
        examples = "\n".join(f"- {s.name} → {t.parent.name}/" for s, t in plan[:8])
        return msg(
            language,
            f"این {len(plan)} فایل مرتب می‌شن ({summary}):\n{examples}\nاگه موافقی بگو «مرتبشون کن».",
            f"I would organize {len(plan)} files ({summary}):\n{examples}\nSay “organize them” to do it.",
        )

    moved = 0
    for source, target in plan:
        target.parent.mkdir(exist_ok=True)
        shutil.move(str(source), str(_unique(target)))
        moved += 1
    return msg(language, f"{moved} فایل مرتب شد ✅ ({summary})", f"Organized {moved} files ✅ ({summary})")


# ---------------------------------------------------------------- daily brief / history
async def daily_brief(language: str = "fa") -> str:
    from tools.mac.calendar import calendar_action
    from tools.weather_tool import get_weather

    now = datetime.now().astimezone()
    names = DAY_NAMES_EN if language == "en" else DAY_NAMES_FA
    parts = [msg(language, f"گزارش امروز، {names[now.weekday()]} {now:%Y-%m-%d}", f"Today's brief, {names[now.weekday()]} {now:%Y-%m-%d}")]

    try:
        events = calendar_action(action="list", days=1, language=language)
        parts.append(msg(language, "تقویم:\n", "Calendar:\n") + events)
    except Exception:
        pass

    reminders = await upcoming_today()
    if reminders:
        lines = [f"- {datetime.fromtimestamp(r.remind_at_ts).astimezone():%H:%M} {r.content}" for r in reminders]
        parts.append(msg(language, "یادآورهای امروز:\n", "Reminders today:\n") + "\n".join(lines))

    if HOME_CITY:
        weather = await get_weather(city=HOME_CITY, days=1, language=language)
        parts.append(weather)
    return "\n\n".join(parts)


async def search_history(query: str, limit: int = 8, language: str = "fa") -> str:
    """Find what was said earlier in the conversation history."""
    rows = await search_messages(query, limit=max(1, min(int(limit), 20)))
    if not rows:
        return msg(language, "توی گفتگوهای قبلی چیزی با این عبارت پیدا نکردم.", "I found nothing like that in earlier conversations.")
    who = {"user": msg(language, "تو", "You"), "assistant": "ELSA"}
    lines = []
    for row in rows:
        day = (row["ts"] or "")[:10]
        text = " ".join(row["content"].split())
        lines.append(f"- {day} {who.get(row['role'], row['role'])}: {text[:170]}")
    return msg(language, "اینا رو پیدا کردم:\n", "I found these:\n") + "\n".join(lines)
