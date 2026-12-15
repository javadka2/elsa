"""Engine behaviour added in v33: device line, rolling summary, relevant memories,
tool events, cancellation cleanup and the organize_folder confirmation gate.
Run: PYTHONPATH=. python test_engine_v33.py"""
import asyncio
import sys
import types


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

SAVED = []
MEMORIES = ["اسم سگم مکسه"]


async def _list(*a, **k):
    return []


async def _save_message(role, content):
    SAVED.append((role, content))


async def _delete_message(message_id):
    return None


stub("memory.service", get_memory_records=_list, get_memory_embeddings=_list, save_memory_embeddings=_list,
     search_messages=_list, get_memories=_list, get_recent_messages=_list, save_message=_save_message,
     delete_message=_delete_message, get_recent_messages_timed=_list, save_memory=_list)
stub("reminders.service", create_recurring=_list, delete_recurring=_list, list_recurring=_list, upcoming_today=_list,
     create_reminder=_list, days_for_rule=None, is_recurring_due=None)

import conversation.engine as eng  # noqa: E402


class FakeLLM:
    def __init__(self):
        self.calls = []

    async def chat(self, **kwargs):
        self.calls.append(kwargs)
        if "خلاصه‌ی مکالمه‌ی قبلی" in kwargs["messages"][0]["content"]:
            return "کاربر درباره‌ی پروژه السا حرف زد."
        return "سلام جواد"

    async def chat_stream(self, **kwargs):
        self.calls.append(kwargs)
        for chunk in ("سلام ", "جواد"):
            yield chunk

    async def close(self):
        pass


async def fake_relevant(query):
    return MEMORIES


async def main():
    eng.relevant_memories = fake_relevant
    engine = eng.ConversationEngine()
    requested_history_limits = []

    async def fake_recent_messages(limit=12):
        requested_history_limits.append(limit)
        return []

    eng.get_recent_messages = fake_recent_messages
    eng.device_summary = lambda: ""
    await engine.initialize()
    assert requested_history_limits == [eng.SESSION_HISTORY_LIMIT]

    engine.llm = FakeLLM()
    engine.router.llm = engine.llm
    engine.device = "MacBook Pro, Apple M3 Pro, 16 GB RAM, macOS 15.1"

    # context: device, memories, no summary yet; one system message
    context = await engine._build_context("PROMPT")
    system = context[0]["content"]
    assert system.count("MacBook Pro") == 1 and "اسم سگم مکسه" in system and "خلاصه‌ی گفتگوی قبلی" not in system
    assert [m["role"] for m in context] == ["system"]

    # Chat shorthand is supplied as a small interpretation aid only; the
    # original user message remains unchanged in conversation history.
    engine.messages = [{"role": "user", "content": "u r awesome lol"}]
    engine.last_language = "en"
    shorthand_context = await engine._build_context("PROMPT")
    assert "you are awesome laugh out loud" in shorthand_context[0]["content"]
    assert "do not imitate the user's chat shorthand" in shorthand_context[0]["content"]
    assert engine.messages[0]["content"] == "u r awesome lol"
    engine.messages = []
    engine.last_language = "fa"

    # rolling summary: folds the oldest messages once, keeps the newest, and appears in the prompt
    engine.messages = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"پیام {i}"} for i in range(eng.SUMMARY_TRIGGER + 2)]
    newest = list(engine.messages[-eng.SUMMARY_KEEP:])
    original_sleep = asyncio.sleep
    eng.asyncio.sleep = lambda *_a, **_k: original_sleep(0)
    await engine._maybe_summarize()
    eng.asyncio.sleep = original_sleep
    assert engine.summary.startswith("کاربر درباره") and engine.messages == newest
    assert "کاربر درباره‌ی پروژه السا" in (await engine._build_context("PROMPT"))[0]["content"]
    summary_call = engine.llm.calls[-1]
    assert summary_call["num_ctx"] == eng.CHAT_NUM_CTX and summary_call["model"] == eng.CHAT_MODEL

    # English conversations get an English summary prompt rather than a
    # Persian summary embedded into an English answer context.
    engine.messages = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"turn {i}"} for i in range(eng.SUMMARY_TRIGGER + 2)]
    engine.last_language = "en"
    eng.asyncio.sleep = lambda *_a, **_k: original_sleep(0)
    await engine._maybe_summarize()
    eng.asyncio.sleep = original_sleep
    assert engine.llm.calls[-1]["messages"][0]["content"] == eng.SUMMARY_PROMPT_EN

    # Session storage must exceed the model's 12-message verbatim window,
    # otherwise SUMMARY_TRIGGER=24 can never be reached during real use.
    engine.messages = []
    for index in range(14):
        engine.messages.append({"role": "user", "content": f"user turn {index}"})
        await engine._save_assistant_message(f"assistant turn {index}")
    assert len(engine.messages) == 28
    assert len(engine._history_for_model()) <= eng.MAX_HISTORY_MESSAGES

    # A failed summarizer must not let in-memory history grow without bound.
    engine.messages = []
    for index in range(eng.SESSION_HISTORY_LIMIT + 5):
        engine.messages.append({"role": "user", "content": f"user {index}"})
        await engine._save_assistant_message(f"assistant {index}")
    assert len(engine.messages) <= eng.SESSION_HISTORY_LIMIT

    # summarising is skipped while a turn is running
    engine.messages = [{"role": "user", "content": "x"}] * (eng.SUMMARY_TRIGGER + 1)
    engine._turn_active = True
    before = len(engine.llm.calls)
    eng.asyncio.sleep = lambda *_a, **_k: original_sleep(0)
    await engine._maybe_summarize()
    eng.asyncio.sleep = original_sleep
    engine._turn_active = False
    assert len(engine.llm.calls) == before

    engine.last_language = "fa"

    # tool events + confirmation gate for organize_folder
    events = []
    engine.add_listener(events.append)

    async def fake_execute(tool_name, arguments, language, **kwargs):
        return f"ran {tool_name} {arguments}"

    eng.execute_tool = fake_execute
    result = await engine._run_tool({"tool": "describe_screen", "arguments": {}})
    assert [e["status"] for e in events] == ["running", "done"] and result.startswith("ran describe_screen")
    assert engine.recent_tool_activity[-1]["status"] == "completed"
    await engine._run_tool({"tool": "search_contents", "arguments": {"query": "PRIVATE_QUERY_TEXT"}})
    assert "query" not in engine.recent_tool_activity[-1]["arguments"]
    assert engine._requires_confirmation({"type": "tool", "tool": "organize_folder", "arguments": {"apply": True}})
    assert not engine._requires_confirmation({"type": "tool", "tool": "organize_folder", "arguments": {"apply": False}})
    engine.last_language = "fa"
    assert "تأیید" in engine._confirmation_prompt({"tool": "organize_folder", "arguments": {"path": "downloads"}})

    # cancellation drops the unanswered user message
    engine.messages = []

    async def slow_router(text, messages, **kwargs):
        await asyncio.sleep(5)
        return {"type": "message"}

    engine.router.route = slow_router
    task = asyncio.create_task(engine.process("سلام"))
    await asyncio.sleep(0.05)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    assert engine.messages == [] and engine._turn_active is False

    print("Engine v33 tests passed ✅")


if __name__ == "__main__":
    asyncio.run(main())
