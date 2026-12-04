"""Offline tests for the v33 tools (fake Ollama, fake AppleScript, no database).
Run: PYTHONPATH=. python test_tools_v33.py"""
import asyncio
import json
import os
import sys
import tempfile
import time
import types
from datetime import datetime
from pathlib import Path


def stub(name, **attrs):
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module
    return module


class _Client:
    def __init__(self, *a, **k):
        pass


for missing in ("httpx", "dotenv"):
    try:
        __import__(missing)
    except ImportError:
        stub(missing, AsyncClient=_Client, Timeout=lambda *a, **k: None, ConnectError=Exception, load_dotenv=lambda *a, **k: None)

# Database-backed modules are replaced by in-memory fakes.
RECORDS = []
EMBEDS = {}


async def _get_memory_records(limit=200):
    return RECORDS[:limit]


async def _get_memory_embeddings(ids, model):
    return {i: EMBEDS[i] for i in ids if i in EMBEDS}


async def _save_memory_embeddings(items, model):
    EMBEDS.update(items)


async def _noop(*a, **k):
    return []


stub("memory.service", get_memory_records=_get_memory_records, get_memory_embeddings=_get_memory_embeddings,
     save_memory_embeddings=_save_memory_embeddings, search_messages=_noop, get_memories=_noop,
     get_recent_messages=_noop, save_message=_noop, get_recent_messages_timed=_noop, save_memory=_noop)
stub("reminders.service", create_recurring=_noop, delete_recurring=_noop, list_recurring=_noop, upcoming_today=_noop,
     create_reminder=_noop, is_recurring_due=None)

import reminders.service as reminders_service  # noqa: E402

# The real pure functions of reminders.service, loaded without SQLAlchemy:
source = open("reminders/service.py", encoding="utf-8").read()
start = source.index("RULE_DAYS = {")
end = source.index("async def create_recurring")
namespace = {"datetime": datetime}
exec(source[start:end], namespace)
reminders_service.days_for_rule = namespace["days_for_rule"]
reminders_service.is_recurring_due = namespace["is_recurring_due"]

from llm.runtime import set_llm  # noqa: E402
from tools.mac import calendar as cal, notes, apple_reminders, shortcuts, system_profile as sp  # noqa: E402
import tools.weather_tool as weather  # noqa: E402
import tools.automation_tools as auto  # noqa: E402
import tools.knowledge_tools as know  # noqa: E402
import tools.vision as vision  # noqa: E402
import memory.recall as recall  # noqa: E402


class FakeLLM:
    def __init__(self, reply="جواب"):
        self.calls, self.reply = [], reply

    async def chat(self, **kwargs):
        self.calls.append(kwargs)
        return self.reply


def test_system_profile():
    sample = json.dumps({"SPHardwareDataType": [{"machine_name": "MacBook Pro", "machine_model": "Mac15,6", "chip_type": "Apple M3 Pro",
                                                  "number_processors": "proc 12:6:6", "physical_memory": "16 GB",
                                                  "serial_number": "SECRET123", "platform_UUID": "UUID"}]})
    parsed = sp.parse_hardware(sample)
    assert parsed["chip"] == "Apple M3 Pro" and parsed["memory"] == "16 GB"
    assert "SECRET123" not in json.dumps(parsed) and "UUID" not in json.dumps(parsed)
    assert sp.parse_hardware("not json") == {}
    sp._out = lambda command, timeout=20: sample if "SPHardwareDataType" in command else ("macOS" if "-productName" in command else "15.1")
    sp.device_summary.cache_clear()
    assert sp.device_summary() == "MacBook Pro, Apple M3 Pro, 16 GB RAM, macOS 15.1"
    assert "Chip: Apple M3 Pro" in sp.system_profile("hardware")
    try:
        sp.system_profile("bogus")
        raise AssertionError
    except ValueError:
        pass


def test_calendar():
    now = datetime(2026, 10, 26, 9, 30)
    script = cal.build_create_script('جلسه "مهم"', now, datetime(2026, 10, 26, 10, 30), "Berlin", "")
    assert "set year of d1 to 2026" in script and "set month of d1 to 10" in script and 'جلسه \\"مهم\\"' in script
    assert "set time of d2 to 37800" in script and 'location:"Berlin"' in script
    sep = cal.SEP
    out = f"Work{sep}Standup{sep}2026-10-26T09:30:00{sep}2026-10-26T10:00:00{sep}false\nHome{sep}Bday{sep}2026-10-26T00:00:00{sep}2026-10-27T00:00:00{sep}true\nbroken line\n"
    events = cal.parse_events(out)
    assert [e["title"] for e in events] == ["Bday", "Standup"]
    text = cal.format_events(events, "en")
    assert "09:30–10:00  Standup (Work)" in text and "all day" in text
    calls = []
    cal.apple_script = lambda s, timeout=20: (calls.append(s) or out) if "every event" in s else (calls.append(s) or "ok")
    assert "Standup" in cal.calendar_action("list", days=1, language="en")
    assert "Standup" not in cal.calendar_action("list", days=1, query="bday", language="en")
    assert "ثبت شد" in cal.calendar_action("create", title="دکتر", start="2026-10-27T16:00:00", language="fa")
    assert any("make new event" in c for c in calls)
    try:
        cal.calendar_action("create", title="", start="")
        raise AssertionError
    except ValueError:
        pass


def test_notes_reminders_shortcuts():
    assert "<h1>عنوان</h1>" in notes.build_create_script("عنوان", "خط۱\n\nخط۲") and "<br>" in notes.build_create_script("t", "a\n\nb")
    notes.apple_script = lambda s, timeout=20: f"Idea{notes.SEP}2026-10-01T10:00:00\n" if "contains" in s else "ok"
    assert "Idea" in notes.notes_action("search", query="idea", language="en")
    due = datetime(2026, 10, 27, 8, 0)
    script = apple_reminders.build_add_script("شیر بخر", due)
    assert "due date:d1" in script and "set year of d1 to 2026" in script
    assert "openOnes" in apple_reminders.LIST_SCRIPT and "set items" not in apple_reminders.LIST_SCRIPT
    available = ["Good Night", "Open Garage", "Work Mode"]
    assert shortcuts.pick_shortcut("good night", available) == "Good Night"
    assert shortcuts.pick_shortcut("work", available) == "Work Mode"
    assert shortcuts.pick_shortcut("o", available) is None  # ambiguous -> never guess


def test_weather():
    data = {"current": {"weather_code": 61, "temperature_2m": 12.4, "apparent_temperature": 10.1, "relative_humidity_2m": 80, "wind_speed_10m": 14},
            "daily": {"time": ["2026-10-26"], "weather_code": [63], "temperature_2m_min": [8], "temperature_2m_max": [13], "precipitation_probability_max": [70]}}
    text = weather.format_weather("Berlin", data, 1, "en")
    assert "light rain" in text and "rain chance 70%" in text

    async def fake(url, params):
        return {"results": [{"name": "Tehran", "latitude": 35.7, "longitude": 51.4}]} if "geocoding" in url else data

    weather._get_json = fake
    assert "Tehran" in asyncio.run(weather.get_weather("tehran", 1, "en"))
    weather.HOME_CITY = ""
    assert "Which city" in asyncio.run(weather.get_weather("", 1, "en"))


def test_automation():
    assert auto.category_for("a.PDF") == "Documents" and auto.category_for("x.crdownload") is None and auto.category_for("noext") is None
    root = Path(tempfile.mkdtemp(dir=Path.home()))
    old = time.time() - 3600
    for name in ("a.jpg", "b.pdf", "c.dmg", "d.zip", "e.crdownload", ".hidden.png", "notes"):
        path = root / name
        path.write_text("x")
        os.utime(path, (old, old))
    fresh = root / "fresh.png"
    fresh.write_text("x")
    (root / "Images").mkdir()
    (root / "Images" / "a.jpg").write_text("already here")
    plan = auto.plan_organize(root)
    assert sorted(p[0].name for p in plan) == ["a.jpg", "b.pdf", "c.dmg", "d.zip"]
    preview = auto.organize_folder(str(root), apply=False, language="en")
    assert "would organize 4" in preview and (root / "b.pdf").exists()
    still = auto.organize_folder(str(root), apply=True, confirm=False, language="en")  # no confirm -> only a plan
    assert "would organize" in still and (root / "b.pdf").exists()
    done = auto.organize_folder(str(root), apply=True, confirm=True, language="en")
    assert "Organized 4" in done and (root / "Documents" / "b.pdf").exists() and fresh.exists()
    assert (root / "Images" / "a (1).jpg").exists() and (root / "Images" / "a.jpg").read_text() == "already here"
    assert "Nothing to organize" in auto.organize_folder(str(root), language="en")

    d = reminders_service.days_for_rule
    assert d("iran_workdays", None) == {5, 6, 0, 1, 2} and d("weekly", 2) == {2}
    due = reminders_service.is_recurring_due
    sat = datetime(2026, 10, 24, 8, 5)   # Saturday
    fri = datetime(2026, 10, 23, 8, 5)
    assert due("5,6,0,1,2", "08:00", "", sat) and not due("5,6,0,1,2", "08:00", "", fri)
    assert not due("5,6,0,1,2", "08:00", "2026-10-24", sat) and not due("0", "09:00", "", datetime(2026, 10, 26, 8, 59))

    created = []

    async def fake_create(content, when, language="fa"):
        created.append((content, when))

    auto.create_reminder = fake_create
    assert "10-minute timer" in asyncio.run(auto.set_timer(10, "tea", "en")) and created[0][0] == "tea"
    try:
        asyncio.run(auto.set_timer(99999, "", "en"))
        raise AssertionError
    except ValueError:
        pass
    shutil_root = root
    import shutil
    shutil.rmtree(shutil_root, ignore_errors=True)


def test_knowledge_and_vision():
    know.GROQ_ALLOW_FILE_CONTENT_UPLOAD = True  # explicit cloud-content consent for this test
    llm = FakeLLM("جوابش ۱۲ میلیونه [1]")
    set_llm(llm)

    async def fake_chunks(question, **kw):
        return [{"path": "/Users/j/Documents/contract.pdf", "text": "مبلغ قرارداد ۱۲ میلیون تومان است."},
                {"path": "/Users/j/Documents/contract.pdf", "text": "تاریخ تحویل ۱۵ آذر."},
                {"path": "/Users/j/Notes/plan.md", "text": "برنامه‌ی فصل"}]

    know.retrieve_chunks = fake_chunks
    answer = asyncio.run(know.ask_files("مبلغ قرارداد چقدره؟", language="fa"))
    assert "۱۲ میلیون" in answer and "contract.pdf" in answer and "plan.md" in answer and answer.count("contract.pdf") == 1
    sent = llm.calls[-1]["messages"][1]["content"]
    assert "[1] contract.pdf" in sent and "مبلغ قرارداد چقدره؟" in sent and llm.calls[-1]["num_ctx"]

    async def none(question, **kw):
        return []

    know.retrieve_chunks = none
    assert "ایندکس" in asyncio.run(know.ask_files("x", language="fa"))

    doc = Path(tempfile.mkdtemp(dir=Path.home())) / "report.txt"
    doc.write_text("Quarterly revenue grew 12 percent. " * 10, encoding="utf-8")
    result = asyncio.run(know.ask_document(str(doc), "How much did revenue grow?", "en"))
    assert "report.txt" in result and "Sources" in result
    assert "revenue grew" in llm.calls[-1]["messages"][1]["content"]
    big = doc.with_name("big.txt")
    big.write_text(" ".join(f"paragraph{i} about topic{i % 7}." for i in range(3000)), encoding="utf-8")

    async def keyword_only(question, chunks, top=4):
        return [0, len(chunks) // 2, len(chunks) - 1]

    know._rank_document_chunks = keyword_only
    asyncio.run(know.ask_document(str(big), "summarize", "en"))
    assert len(llm.calls[-1]["messages"][1]["content"]) <= know.CONTEXT_CHARS + 400

    image = doc.with_name("photo.png")
    image.write_bytes(b"\x89PNG fake")

    def fake_prepare(source, target):
        target.write_bytes(b"JPEGDATA")

    vision._prepare_jpeg = fake_prepare
    asyncio.run(vision.describe_image(str(image), "این چیه؟", "fa"))
    user = llm.calls[-1]["messages"][1]
    assert user["images"] and user["content"] == "این چیه؟"
    assert "تصویر نیست" in asyncio.run(vision.describe_image(str(doc), "", "fa"))


def test_memory_recall():
    RECORDS.clear()
    EMBEDS.clear()
    topics = ["سگم اسمش مکسه", "قهوه بدون شکر دوست دارم", "پروژه السا با پایتون نوشته شده", "ماشینم هوندا سیویکه"] + [f"خاطره عمومی شماره {i}" for i in range(20)]
    for index, text in enumerate(topics):
        RECORDS.insert(0, {"id": index + 1, "content": text, "category": "general"})  # newest first

    def vec(text):
        return [1.0 if "سگ" in text else 0.0, 1.0 if "السا" in text else 0.0, 0.05]

    async def embed(texts):
        return [vec(t) for t in texts]

    picked = asyncio.run(recall.relevant_memories("اسم سگم چی بود؟", embed=embed))
    assert "سگم اسمش مکسه" in picked and len(picked) <= recall.TOP_K + recall.ALWAYS_NEWEST
    assert topics[-1] in picked  # newest facts always stay
    assert len(EMBEDS) == len(topics)  # cached for next time

    async def broken(texts):
        raise RuntimeError("ollama down")

    EMBEDS.clear()
    fallback = asyncio.run(recall.relevant_memories("پروژه السا پایتون", embed=broken))
    assert "پروژه السا با پایتون نوشته شده" in fallback
    RECORDS[:] = RECORDS[:5]
    assert len(asyncio.run(recall.relevant_memories("x", embed=broken))) == 5  # few memories: all of them


def test_index_refresh():
    import search.semantic as semantic

    runs = []

    async def fake_build(**kwargs):
        runs.append(kwargs)

    async def scenario():
        semantic.build_index = fake_build
        semantic._refreshing.clear()
        semantic.index_age_hours = lambda root="home": None
        assert not semantic.schedule_refresh("home", model="m", max_files=5, max_age_hours=12)   # never indexed: handled elsewhere
        semantic.index_age_hours = lambda root="home": 1.0
        assert not semantic.schedule_refresh("home", model="m", max_files=5, max_age_hours=12)   # fresh
        semantic.index_age_hours = lambda root="home": 30.0
        assert not semantic.schedule_refresh("home", model="m", max_files=5, max_age_hours=0)    # disabled
        assert semantic.schedule_refresh("home", model="m", max_files=5, max_age_hours=12)
        assert not semantic.schedule_refresh("home", model="m", max_files=5, max_age_hours=12)   # already running
        await asyncio.sleep(0.05)
        assert len(runs) == 1 and runs[0]["force"] is False and not semantic._refreshing

    asyncio.run(scenario())


if __name__ == "__main__":
    for name, function in list(globals().items()):
        if name.startswith("test_"):
            function()
            print("ok", name)
    print("v33 tool tests passed ✅")
