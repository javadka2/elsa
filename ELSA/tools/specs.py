"""Tool specs: one place that says what each tool is, how risky it is, how the
router should call it and when it is relevant. The router prompt, the safety
confirmations and the capability summary are all generated from this list."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

READ, WRITE, SENSITIVE, DESTRUCTIVE, SYSTEM = "read", "write", "sensitive", "destructive", "system"
SAFETY_LEVELS = (READ, WRITE, SENSITIVE, DESTRUCTIVE, SYSTEM)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    category: str
    safety: str
    summary_fa: str
    summary_en: str
    signature: str  # JSON arguments shown to the routing model
    confirm_when: Callable[[dict], bool] | None = None


SPECS: list[ToolSpec] = [
    ToolSpec(
        'create_folder', 'core', 'write',
        'ساخت پوشه',
        'Create a folder',
        '{"name":"نام پوشه","location":"desktop|documents|downloads|home"}',
    ),
    ToolSpec(
        'create_file', 'core', 'write',
        'ساخت فایل خالی',
        'Create an empty file',
        '{"name":"نام فایل","location":"desktop|documents|downloads|home"}',
    ),
    ToolSpec(
        'write_file', 'core', 'write',
        'نوشتن متن توی فایل',
        'Write text into a file',
        '{"name":"نام فایل","content":"متن","location":"desktop|documents|downloads|home","overwrite":false}',
    ),
    ToolSpec(
        'open_app', 'core', 'system',
        'باز کردن برنامه',
        'Open an app',
        '{"app_name":"نام برنامه"}',
    ),
    ToolSpec(
        'save_memory', 'core', 'write',
        'ذخیره\u200cی اطلاعات در حافظه',
        'Save a fact to memory',
        '{"content":"اطلاعاتی که باید ذخیره شود","category":"general|personal|preference|project"}',
    ),
    ToolSpec(
        'create_reminder', 'core', 'write',
        'یادآوری یک\u200cباره',
        'One-time reminder',
        '{"content":"موضوع یادآوری","when":"ISO 8601 datetime with timezone"}',
    ),
    ToolSpec(
        'search_files', 'files', 'read',
        'جست\u200cوجوی فایل با اسم/پسوند/تاریخ',
        'Find files by name, extension or date',
        '{"query":"نام/عبارت","root":"computer|home|desktop|documents|downloads|هر مسیر قابل\u200cخواندن","extension":"pdf یا py یا ...","kind":"any|file|folder","modified_within_days":null,"limit":20}',
    ),
    ToolSpec(
        'search_contents', 'files', 'read',
        'جست\u200cوجوی عبارت داخل فایل\u200cها',
        'Search text inside files',
        '{"query":"عبارت دقیق داخل فایل","root":"computer|home|desktop|documents|downloads|هر مسیر قابل\u200cخواندن","limit":20,"case_sensitive":false}',
    ),
    ToolSpec(
        'semantic_search', 'files', 'read',
        'جست\u200cوجوی مفهومی فایل\u200cها',
        'Find files by meaning',
        '{"query":"توضیح مفهومی چیزی که کاربر دنبال آن است","root":"computer|home|desktop|documents|downloads|هر مسیر قابل\u200cخواندن","limit":8}',
    ),
    ToolSpec(
        'build_search_index', 'files', 'write',
        'ساخت ایندکس جست\u200cوجوی مفهومی',
        'Build the semantic index',
        '{"root":"computer|home|desktop|documents|downloads|هر مسیر قابل\u200cخواندن","force":false,"max_files":900}',
    ),
    ToolSpec(
        'preview_file', 'files', 'read',
        'پیش\u200cنمایش محتوای فایل',
        'Preview a file',
        '{"path":"مسیر کامل فایل","max_chars":3500}',
    ),
    ToolSpec(
        'get_file_info', 'files', 'read',
        'مشخصات یک فایل',
        'File details',
        '{"path":"مسیر کامل"}',
    ),
    ToolSpec(
        'recent_files', 'files', 'read',
        'فایل\u200cهای اخیر',
        'Recent files',
        '{"root":"computer|home|desktop|documents|downloads|هر مسیر قابل\u200cخواندن","days":7,"limit":20}',
    ),
    ToolSpec(
        'largest_files', 'files', 'read',
        'بزرگ\u200cترین فایل\u200cها',
        'Largest files',
        '{"root":"computer|home|desktop|documents|downloads|هر مسیر قابل\u200cخواندن","limit":20}',
    ),
    ToolSpec(
        'find_projects', 'files', 'read',
        'پیدا کردن پروژه\u200cهای کدنویسی',
        'Find code projects',
        '{"query":"نام تقریبی پروژه یا خالی","root":"computer|home|desktop|documents|downloads|هر مسیر قابل\u200cخواندن","limit":20}',
    ),
    ToolSpec(
        'list_directory', 'files', 'read',
        'محتوای یک پوشه',
        'List a folder',
        '{"path":"مسیر کامل پوشه، اگر معلوم است","root":"computer|home|desktop|documents|downloads","limit":100,"offset":0,"kind":"all|file|folder|image","types":"pdf|image|...","include_hidden":false}',
    ),
    ToolSpec(
        'path_exists', 'files', 'read',
        'وجود فایل/پوشه',
        'Does a file/folder exist',
        '{"name":"اسم دقیق فایل یا پوشه","root":"computer|home|desktop|documents|downloads|هر مسیر قابل\u200cخواندن","kind":"any|file|folder"}',
    ),
    ToolSpec(
        'count_directory_items', 'files', 'read',
        'شمارش فایل، عکس یا پوشه در یک پوشه',
        'Count files, images or folders in one directory',
        '{"path":"مسیر دقیق پوشه","kind":"image|file|folder|all|breakdown","types":"","include_hidden":false}',
    ),
    ToolSpec(
        'ask_computer', 'files', 'read',
        'جواب سؤال\u200cهای طبیعی درباره\u200cی فایل\u200cهای کل کامپیوتر (شمارش، فیلتر نوع/تاریخ/حجم، انتخاب تصادفی)',
        'Answer natural questions about files in accessible computer locations (counts, type/date/size filters, random pick)',
        '{"question":"متن سؤال کاربر درباره\u200cی فایل\u200cهای روی کامپیوتر: چندتا/پیدا کن/رندوم/بزرگ\u200cترین/آخرین/نوع فایل/تاریخ"}',
    ),
    ToolSpec(
        'query_files', 'files', 'read',
        'پرس\u200cوجوی ساختاریافته\u200cی فایل\u200cها',
        'Structured file query',
        '{"types":"عکس|ویدیو|pdf|کد|... یا خالی","location":"computer|home|desktop|documents|downloads|pictures|movies|music|icloud|هر مسیر","name_contains":"","modified_after":"ISO یا today|yesterday|this_week|last_7_days|this_month|this_year","modified_before":"","min_size":"مثلاً 10MB","max_size":"","sort":"name|size|modified|created|random","descending":true,"limit":10,"offset":0,"count_only":false,"random_count":0,"kind":"file|folder|all","recursive":true,"include_hidden":false,"include_excluded":false}',
    ),
    ToolSpec(
        'pick_random', 'files', 'read',
        'انتخاب تصادفی از نتیجه\u200cی قبلی',
        'Random pick from the last results',
        '{"count":1,"open":false}',
    ),
    ToolSpec(
        'describe_folder', 'files', 'read',
        'فهمیدن اینکه یک پوشه چیه و چه ساختاری داره',
        'Explain what a folder is and how it is structured',
        '{"path":"مسیر کامل پوشه یا desktop|documents|downloads|home"}',
    ),
    ToolSpec(
        'analyze_project', 'files', 'read',
        'تحلیل پروژه (زبان، فریم\u200cورک، نقطه\u200cی شروع، طرز اجرا)',
        'Analyse a project (language, framework, entry points, how to run)',
        '{"path":"مسیر کامل پوشه\u200cی پروژه"}',
    ),
    ToolSpec(
        'deep_search', 'files', 'read',
        'جست\u200cوجوی عمیق: اسم تقریبی + مفهوم + فیلتر',
        'Deep search: fuzzy name + meaning + filters',
        '{"query":"اسم تقریبی یا موضوع","location":"computer|home|desktop|documents|downloads|هر مسیر","types":"","limit":10}',
    ),
    ToolSpec(
        'file_action', 'mac', 'destructive',
        'باز کردن/کپی/جابه\u200cجایی/تغییر اسم/فشرده\u200cسازی/Trash فایل',
        'Open/copy/move/rename/compress/trash a file',
        '{"action":"open|reveal|copy_path|copy|move|rename|duplicate|compress|extract|trash","path":"مسیر کامل","destination":"مسیر مقصد در صورت نیاز","new_name":"نام جدید در صورت rename","overwrite":false,"confirm":false}',
        confirm_when=lambda a: str(a.get("action", "")).lower() == "trash" or bool(a.get("overwrite")),
    ),
    ToolSpec(
        'app_action', 'mac', 'system',
        'مدیریت برنامه\u200cهای باز',
        'Manage running apps',
        '{"action":"open|activate|hide|quit|list|status|foreground","app_name":"برای status نام برنامه؛ برای foreground خالی"}',
    ),
    ToolSpec(
        'audio_control', 'mac', 'system',
        'کنترل صدا',
        'Volume control',
        '{"action":"get|set|mute|unmute","value":50}',
    ),
    ToolSpec(
        'display_control', 'mac', 'system',
        'روشنایی و نمایشگر',
        'Brightness and display',
        '{"action":"sleep|brightness_get|brightness_set","value":50}',
    ),
    ToolSpec(
        'clipboard_action', 'mac', 'sensitive',
        'کلیپ\u200cبورد',
        'Clipboard',
        '{"action":"get|set|clear","text":"متن در صورت set"}',
    ),
    ToolSpec(
        'take_screenshot', 'mac', 'sensitive',
        'اسکرین\u200cشات',
        'Screenshot',
        '{"mode":"screen|interactive|window","path":"مسیر اختیاری"}',
    ),
    ToolSpec(
        'media_control', 'mac', 'system',
        'کنترل موسیقی/مدیا',
        'Media control',
        '{"action":"play_pause|play|pause|next|previous|status","target":"auto یا نام/شناسه واقعی برنامه"}',
    ),
    ToolSpec(
        'system_info', 'mac', 'read',
        'وضعیت لحظه\u200cای باتری/رم/cpu/دیسک/شبکه',
        'Live battery/RAM/CPU/disk/network',
        '{"category":"all|battery|disk|memory|cpu|network"}',
    ),
    ToolSpec(
        'power_control', 'mac', 'system',
        'قفل، Sleep، خاموش و Restart',
        'Lock, sleep, shut down, restart',
        '{"action":"lock|sleep|shutdown|restart","confirm":false}',
        confirm_when=lambda a: str(a.get("action", "")).lower() in {"sleep", "shutdown", "restart"},
    ),
    ToolSpec(
        'system_profile', 'knowledge', 'read',
        'مشخصات این مک (مدل، چیپ، رم، macOS)',
        "This Mac's specs (model, chip, RAM, macOS)",
        '{"section":"all|hardware|software|os_version|storage|battery|displays"}',
    ),
    ToolSpec(
        'list_installed_apps', 'knowledge', 'read',
        'برنامه\u200cهای نصب\u200cشده',
        'Installed apps',
        '{"query":"بخشی از اسم برنامه یا خالی","limit":80}',
    ),
    ToolSpec(
        'app_catalog', 'knowledge', 'read',
        'برنامه\u200cهای نصب\u200cشده و راه‌های کنترل هرکدام (AppleScript، لینک، Shortcuts، UI)',
        'Installed apps and how each can be controlled (AppleScript, links, Shortcuts, UI)',
        '{"query":"اسم/بخشی از اسم برنامه، دسته (music, productivity...) یا خالی","limit":40,"rescan":false}',
    ),
    ToolSpec(
        'app_do', 'apps', 'system',
        'انجام هر کاری داخل هر برنامه‌ی مک (پخش، جستجو، نوشتن، ارسال، منو، خواندن صفحه...) با برنامه‌ریزی امن',
        'Do anything inside any Mac app (play, search, write, send, menus, read the window...) with safe step-by-step planning',
        '{"request":"کاری که کاربر میخواد، با کلمات خودش","app":"اسم برنامه اگر مشخصه، وگرنه خالی"}',
        confirm_when=lambda args: bool(args.get("resume")),
    ),
    ToolSpec(
        'describe_screen', 'knowledge', 'sensitive',
        'دیدن و توضیح صفحه\u200cی مانیتور',
        'Look at and describe the screen',
        '{"question":"سؤال کاربر درباره\u200cی چیزی که روی صفحه است"}',
    ),
    ToolSpec(
        'describe_image', 'knowledge', 'sensitive',
        'توضیح یک عکس',
        'Describe an image',
        '{"path":"مسیر کامل تصویر","question":"سؤال کاربر"}',
    ),
    ToolSpec(
        'ask_files', 'knowledge', 'read',
        'جواب از روی محتوای فایل\u200cها با ذکر منبع',
        'Answer from file contents, with sources',
        '{"question":"سؤال کاربر","root":"computer|home|desktop|documents|downloads|هر مسیر قابل\u200cخواندن","limit":6}',
    ),
    ToolSpec(
        'ask_document', 'knowledge', 'read',
        'سؤال یا خلاصه\u200cی یک فایل مشخص',
        'Question or summary of one file',
        '{"path":"مسیر کامل یک فایل","question":"سؤال کاربر؛ برای خلاصه خالی بگذار"}',
    ),
    ToolSpec(
        'search_history', 'knowledge', 'read',
        'جست\u200cوجو در گفتگوهای قبلی',
        'Search past conversations',
        '{"query":"عبارت","limit":8}',
    ),
    ToolSpec(
        'list_capabilities', 'knowledge', 'read',
        'فهرست کارهایی که ELSA می\u200cتونه انجام بده',
        'What ELSA can do',
        '{}',
    ),
    ToolSpec(
        'check_permissions', 'knowledge', 'read',
        'بررسی اجازه\u200cهای macOS (صفحه، فایل\u200cها، Accessibility...)',
        'Check macOS permissions',
        '{}',
    ),
    ToolSpec(
        'calendar_action', 'mac_apps', 'write',
        'تقویم (دیدن/ساختن رویداد)',
        'Calendar (view/create events)',
        '{"action":"list|create","days":1,"query":"","title":"","start":"ISO 8601","end":"ISO 8601 یا خالی","location":"","calendar":""}',
    ),
    ToolSpec(
        'notes_action', 'mac_apps', 'write',
        'یادداشت\u200cها',
        'Notes',
        '{"action":"create|search|read","title":"","body":"","query":"","limit":10}',
    ),
    ToolSpec(
        'apple_reminders_action', 'mac_apps', 'write',
        'اپ Reminders (هم\u200cگام با آیفون)',
        'Reminders app (syncs to iPhone)',
        '{"action":"add|list","content":"","when":"ISO 8601 یا خالی"}',
    ),
    ToolSpec(
        'shortcuts_action', 'mac_apps', 'system',
        'اجرای Shortcutها',
        'Run Shortcuts',
        '{"action":"list|run","name":"اسم دقیق","input_text":""}',
    ),
    ToolSpec(
        'get_weather', 'mac_apps', 'read',
        'آب\u200cوهوا',
        'Weather',
        '{"city":"نام شهر یا خالی","days":1}',
    ),
    ToolSpec(
        'set_timer', 'time', 'write',
        'تایمر',
        'Timer',
        '{"minutes":10,"label":""}',
    ),
    ToolSpec(
        'create_recurring_reminder', 'time', 'write',
        'یادآوری تکرارشونده',
        'Recurring reminder',
        '{"content":"","time":"HH:MM","repeat":"daily|weekdays|iran_workdays|weekly","weekday":null}',
    ),
    ToolSpec(
        'list_recurring_reminders', 'time', 'read',
        'فهرست یادآورهای تکرارشونده',
        'List recurring reminders',
        '{}',
    ),
    ToolSpec(
        'delete_recurring_reminder', 'time', 'write',
        'حذف یادآوری تکرارشونده',
        'Delete a recurring reminder',
        '{"id":1}',
    ),
    ToolSpec(
        'organize_folder', 'time', 'destructive',
        'مرتب کردن فایل\u200cهای پخش\u200cوپلا',
        'Sort loose files into folders',
        '{"path":"downloads|desktop|documents|مسیر","apply":false}',
        confirm_when=lambda a: bool(a.get("apply")),
    ),
    ToolSpec(
        'daily_brief', 'time', 'read',
        'گزارش امروز',
        "Today's brief",
        '{}',
    ),
]

# Public retrieval only; the worker never receives file/tool content.
SPECS.append(ToolSpec(
    "web_search", "web", "read",
    "جست‌وجوی وب و خواندن صفحات عمومی با منابع واقعی",
    "Search and read public web pages with sources (existing Safari session by default; optional Brave/SearXNG)",
    '{"query":"current user public question","site":"optional public domain without scheme","url":"exact public URL explicitly in user request or empty","mode":"quick|smart|deep","followup":false}',
))

SPECS.append(ToolSpec(
    "hybrid_search", "web", "read",
    "جست‌وجوی هم‌زمان و کنترل‌شده در فایل‌های محلی و وب با منشأ جدا",
    "Search local files and public web as separate evidence lanes. Content comparison is a separate action that requires the global file-upload setting and one-time explicit user approval; paths and filenames are never sent to Groq.",
    '{"query":"explicit dual-scope request or comparison follow-up","action":"search|compare","confirm":false,"approval_id":"internal one-time approval token","location":"computer|home|desktop|documents|downloads|path","types":"","limit":8,"mode":"quick|smart|deep"}',
))

SPECS.append(ToolSpec(
    "web_link_action", "web", "read",
    "فهرست، باز کردن یا پخش لینک استخراج‌شده از صفحهٔ اخیر",
    "List, open or play a link extracted from the latest verified public page",
    '{"action":"list|open|play|download","kind":"any|source|download|video|image|document","ordinal":0,"confirm":false}',
))

SPEC_BY_NAME = {spec.name: spec for spec in SPECS}

CATEGORY_HEADINGS = {
    "core": "ابزارهای پایه:",
    "files": "فایل‌ها و Deep Search:",
    "mac": "Advanced macOS:",
    "knowledge": "Mac، دانش و فایل‌ها:",
    "mac_apps": "برنامه‌های مک و هوا:",
    "apps": "کنترل داخل برنامه‌ها:",
    "time": "زمان و خودکارسازی:",
    "web": "Web & Hybrid Intelligence (public search, local/web research and verified links):",
}

# Which request words make a category relevant (matched against the normalised text).
from tools.web_tools import WEB_PATTERN, HYBRID_PUBLIC_PATTERN

CATEGORY_TRIGGERS = {
    "web": WEB_PATTERN + "|" + HYBRID_PUBLIC_PATTERN,
    "files": r"فایل|پوشه|فولدر|file|folder|pdf|عکس|تصویر|ویدیو|فیلم|آهنگ|پروژه|دسکتاپ|دانلود|داکیومنت|desktop|downloads|documents|پیدا|بگرد|جست|سرچ|search|find|کجا|where|بزرگ|جدید|قدیم|اخیر|ایندکس|index|رندوم|تصادفی|random|چند تا|چند|how many|count|اولی|دومی|سومی|آخری|همون|اون|first|second|last|photo|image|video|code|کد",
    "mac": r"باز کن|بازش|open|کپی|copy|move|rename|trash|پاک|حذف|منتقل|فشرده|zip|برنامه|\bapp\b|صدا|volume|mute|روشنایی|brightness|کلیپ|clipboard|اسکرین|screenshot|آهنگ|موزیک|music|spotify|باتری|battery|\bرم\b|\bram\b|cpu|disk|دیسک|شبکه|network|wifi|قفل|lock|sleep|shutdown|restart|خاموش|ریستارت",
    "knowledge": r"سیستم|مک|کامپیوتر|لپ ?تاپ|mac|specs|مشخصات|اطلاعات|نصب|install|صفحه|مانیتور|اسکرین|screen|عکس|تصویر|image|photo|توی فایل|از روی|بر اساس|خلاصه|summar|قبلا|earlier|previously|کار(?:ی|ها)|می ?تونی|بلدی|can you|what can|capabilit|دسترسی|اجازه|permission|access|پوشه|پروژه|folder|project",
    "mac_apps": r"تقویم|جلسه|ملاقات|رویداد|calendar|meeting|appointment|یادداشت|\bnote|reminders?|ریمایندر|شورت ?کات|shortcut|هوا|weather|دما|forecast|باران|برف|گوشی|آیفون",
    "apps": r"نصب|\binstall\b|homebrew|\bbrew\b|app store|terminal|ترمینال|پخش|متوقف|بعدی|قبلی|\bplay\b|\bpause\b|\bnext\b|\bprevious\b|\bskip\b|بفرست|ارسال|\bsend\b|تایپ|کلیک|\bclick\b|\bmenu\b|منو|چی پخش|what.?s playing|الان چی|توی برنامه|داخل برنامه|in the app|facetime|telegram|تلگرام|spotify|iina|finder|فایندر|safari|chrome|\bpages\b|\bnumbers\b|keynote",
    "time": r"تایمر|timer|هر روز|هر هفته|هر صبح|هر شب|every|تکرار|recurring|مرتب|organize|tidy|گزارش|brief|یادآور|یادم بنداز|remind|دقیقه|ساعت",
}


_APP_NAME_CACHE: tuple[float, list[str]] = (0.0, [])


def installed_app_names() -> list[str]:
    """Lower-cased names of the apps in ELSA's catalog (read from its cache; never rescans)."""
    global _APP_NAME_CACHE
    try:
        from tools.mac import app_catalog
        path = app_catalog.CATALOG_PATH
        stamp = path.stat().st_mtime
        if _APP_NAME_CACHE[0] != stamp:
            import json
            apps = json.loads(path.read_text(encoding="utf-8")).get("apps", [])
            _APP_NAME_CACHE = (stamp, [a["name"].casefold() for a in apps if len(a.get("name", "")) >= 3] + ["finder"])
    except Exception:
        return _APP_NAME_CACHE[1]
    return _APP_NAME_CACHE[1]


def mentions_installed_app(text: str) -> bool:
    low = (text or "").casefold()
    return any(name in low for name in installed_app_names())


def select_categories(text: str) -> list[str]:
    """Categories relevant to this request. Core is always in; nothing else
    matching means we cannot tell, so every category is shown."""
    chosen = [c for c, pattern in CATEGORY_TRIGGERS.items() if re.search(pattern, text, re.I)]
    if "apps" not in chosen and mentions_installed_app(text):
        chosen.append("apps")
    return ["core", *chosen] if chosen else list(CATEGORY_HEADINGS)


def render_tool_block(categories: list[str] | None = None) -> str:
    wanted = categories or list(CATEGORY_HEADINGS)
    parts = []
    for category in CATEGORY_HEADINGS:
        if category not in wanted:
            continue
        lines = [CATEGORY_HEADINGS[category]]
        lines += [f"{s.name} -> {s.signature}" for s in SPECS if s.category == category]
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def requires_confirmation(tool: str, arguments: dict | None) -> bool:
    """Safety gate driven by the spec: destructive tools always ask unless the
    spec narrows it to specific arguments (e.g. only `trash`, only `apply`)."""
    spec = SPEC_BY_NAME.get(tool)
    if spec is None:
        return False
    args = arguments or {}
    if spec.confirm_when is not None:
        return bool(spec.confirm_when(args))
    return spec.safety == DESTRUCTIVE

