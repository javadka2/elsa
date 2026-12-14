"""What ELSA can really do, generated from the tool specs so it never drifts."""
from __future__ import annotations

from tools.result import ToolResult
from tools.specs import CATEGORY_HEADINGS, SPECS

NAMES = {
    "core": ("ساخت و باز کردن", "Create and open"),
    "files": ("فایل‌ها و جست‌وجو (پوشه‌های کاربر و درایوهای خارجی)", "Files and search (user folders and mounted external volumes)"),
    "mac": ("کنترل مک", "Mac control"),
    "knowledge": ("شناخت سیستم، دیدن صفحه و عکس، جواب از روی فایل‌ها", "System knowledge, screen/image vision, answers from files"),
    "mac_apps": ("برنامه‌های مک و آب‌وهوا", "Mac apps and weather"),
    "apps": ("کار داخل برنامه‌ها (پخش، نوشتن، منو، خواندن پنجره، ارسال با تأیید)", "Work inside any Mac app (play, write, menus, read the window, send with approval)"),
    "time": ("زمان و خودکارسازی", "Time and automation"),
    "web": ("جست‌وجوی وب عمومی (با موتور تنظیم‌شده)", "Public web search (with configured provider)"),
}
CHAT_LINE = {
    "fa": ("کارهایی که واقعاً با ابزار انجام می‌دی (حدس نمی‌زنی): ساخت و باز کردن فایل و برنامه؛ شمارش، فیلتر و انتخاب تصادفی فایل‌ها در پوشه‌های کاربر و درایوهای خارجی قابل‌دسترسی؛ فهمیدن یک پوشه یا پروژه؛ "
           "دیدن صفحه و عکس؛ مشخصات سیستم؛ تقویم، یادداشت، Reminders، Shortcuts؛ آب‌وهوا؛ تایمر و یادآوری. "
           "برای فایل‌ها، صفحه و سیستم از ابزارهای واقعی استفاده کن؛ اگر مجوز macOS لازم است، دقیق بگو کدام مجوز کم است و هرگز بدون اجرای موفق ادعای انجام کار نکن."),
    "en": ("Things you really do with tools (never guess): create/open files and apps; count, filter and randomly pick files in accessible user folders and mounted external volumes; understand a folder or project; "
           "see the screen and images; system specs; Calendar, Notes, Reminders, Shortcuts; weather; timers and reminders. "
           "Use the actual tools for files, screen and system access; if macOS permission is missing, name it accurately and never claim an action succeeded without verification."),
}


def capability_prompt(language: str) -> str:
    return CHAT_LINE["en" if language == "en" else "fa"]


def list_capabilities(language: str = "fa") -> ToolResult:
    en = language == "en"
    lines = ["Here is what I can do:" if en else "اینا کارهاییه که می‌تونم انجام بدم:"]
    for category in CATEGORY_HEADINGS:
        specs = [s for s in SPECS if s.category == category]
        if specs:
            lines.append(f"\n{NAMES[category][1 if en else 0]}:")
            lines += [f"• {s.summary_en if en else s.summary_fa}" for s in specs]
    return ToolResult(text="\n".join(lines), data={"tools": [s.name for s in SPECS]})
