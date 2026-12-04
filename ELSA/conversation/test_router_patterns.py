"""Pattern-level checks: tool requests must still reach the routing model, while
ordinary chat must not wake it. Run: python conversation/test_router_patterns.py"""
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Router provider calls are not exercised by these offline contract tests.
for name in ("httpx", "dotenv"):
    if name not in sys.modules:
        try:
            __import__(name)
        except ImportError:
            module = types.ModuleType(name)
            module.AsyncClient = object
            module.Timeout = lambda *a, **k: None
            module.load_dotenv = lambda *a, **k: None
            sys.modules[name] = module

from conversation.router import Router  # noqa: E402

TOOL = [
    "open Safari", "launch Spotify", "create a folder called test on desktop",
    "make a new file notes.txt", "write hello to notes.txt", "remind me at 5 pm to call mom",
    "find my resume pdf", "search for files about taxes", "move the file to downloads",
    "copy that file", "rename this file", "delete the old folder", "set volume to 30",
    "mute the sound", "play the next song", "pause music", "skip this track on spotify",
    "how much memory am I using", "show cpu usage", "battery status", "lock the screen",
    "put the mac to sleep", "restart the computer", "take a screenshot",
    "سافاری رو باز کن", "یه پوشه به اسم تست بساز", "یه فایل بساز", "فایل پروژه رو پیدا کن",
    "یادم بنداز فردا ساعت ۸ زنگ بزنم", "باتری چقدره", "رم چقدر پره", "مصرف حافظه چقدره",
    "صدا رو کم کن", "آهنگ بعدی رو پخش کن", "اسکرین شات بگیر", "مک رو قفل کن",
    "روی دسکتاپ چه فایل هایی دارم", "این رو به خاطر بسپار", "cpu چنده",
    # v33 tools
    "اطلاعات سیستم منو داری؟", "مشخصات مک من چیه", "my mac specs please", "چه برنامه هایی نصب دارم",
    "روی صفحه م چی نوشته؟", "صفحه مانیتورم رو بخون", "این عکس چیه؟", "describe what's on my screen",
    "از روی فایل هام بگو قرارداد چقدر بود", "خلاصه این pdf رو بگو", "summarize this pdf for me",
    "قبلا درباره پروژه السا چی گفتیم", "فردا چه جلسه ای دارم", "what's on my calendar today",
    "یه یادداشت بساز", "یه شورتکات اجرا کن", "هوای تهران چطوره", "what's the weather tomorrow",
    "یه تایمر ده دقیقه ای بذار", "set a timer for 5 minutes", "هر روز ساعت ۸ صبح یادم بنداز ورزش",
    "دانلودها رو مرتب کن", "organize my downloads", "گزارش امروزم رو بده",
]
CHAT = [
    "write me a short poem about the sea", "make it shorter please", "what's your favorite movie",
    "can you explain recursion", "tell me a joke", "how are you today", "what should I cook tonight",
    "I need to find motivation", "next time let's talk about space",
    "سلام، حالت چطوره؟", "امروز خیلی خسته‌ام", "یه شوخی بگو", "فرمول انرژی چیه؟",
    "کرم ضد آفتاب چی بخرم؟", "درمان سرماخوردگی چیه", "حافظه انسان چطور کار می‌کنه؟",
    "برام یه داستان کوتاه بنویس", "نظرت درباره هوش مصنوعی چیه؟",
    "بیا درباره هوش مصنوعی حرف بزنیم", "قرار شد فردا بریم بیرون", "یه جوک درباره هوا بگو",
    "تاریخچه ی رم چطور شروع شد", "I love this photo of the sea", "what is a calendar year",
]

hits = lambda t: Router._matches_any(t.lower(), Router.TOOL_PATTERNS)
missed = [t for t in TOOL if not hits(t)]
false_hits = [t for t in CHAT if hits(t)]
print("tool requests missed:", missed)
print("chat wrongly routed :", false_hits)
assert not missed, missed
assert not false_hits, false_hits
print("Router pattern tests passed ✅")
