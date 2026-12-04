"""Bridge logic tests with a fake engine (no Ollama, no aiohttp needed).
Run: python test_bridge.py"""
import asyncio
import json
import sys
import types

# Heavy dependencies are not needed for the bridge logic itself.
if "memory.service" not in sys.modules:
    service = types.ModuleType("memory.service")

    async def get_recent_messages_timed(limit=12):
        return [{"role": "assistant", "content": "سلام", "ts": "2026-10-19T10:00:00+00:00"}]

    service.get_recent_messages_timed = get_recent_messages_timed
    sys.modules["memory.service"] = service

import bridge as bridge_module  # noqa: E402
from bridge import Bridge, origin_allowed  # noqa: E402


class FakeElsa:
    last_language = "fa"

    def __init__(self, mode="stream"):
        self.mode = mode
        self.pending_confirmation = None
        self.listeners = []

    def add_listener(self, callback):
        self.listeners.append(callback)

    async def process(self, text, on_chunk=None):
        if self.mode == "error":
            raise RuntimeError("Can't reach Ollama")
        if self.mode == "slow":
            await asyncio.sleep(0.2)
        if self.mode == "hang":
            on_chunk("شروع ")
            await asyncio.sleep(30)
        if self.mode == "confirm":
            self.pending_confirmation = {"tool": "organize_folder"}
            for callback in self.listeners:
                callback({"type": "tool", "name": "organize_folder", "status": "running"})
            return "می‌خوای مرتب کنم؟"
        if self.mode in {"stream", "slow"}:
            for chunk in ("سلام ", "جواد"):
                on_chunk(chunk)
                await asyncio.sleep(0)
            return "سلام جواد"
        return "پوشه ساخته شد."  # tool answer: not streamed


async def collect(bridge):
    frames = []

    async def send(data):
        frames.append(json.loads(data))

    bridge.clients.add(send)
    return send, frames


async def settle(bridge):
    while bridge._tasks:
        await asyncio.gather(*list(bridge._tasks))


async def main():
    # origin allow-list
    assert origin_allowed(None)
    assert origin_allowed("http://127.0.0.1:5173")
    assert not origin_allowed("https://evil.example")
    assert not origin_allowed("null")

    # hello
    b = Bridge(FakeElsa(), asyncio.Event())
    hello = await b.hello()
    assert hello["type"] == "hello" and hello["history"][0]["content"] == "سلام"
    assert {"cpu", "memoryUsed", "storageUsed", "memoryDetail", "storageDetail"} <= set(hello["stats"])

    # streamed chat: ordered chunks, then done
    b = Bridge(FakeElsa(), asyncio.Event())
    send, frames = await collect(b)
    await b.on_message(send, json.dumps({"type": "chat", "id": "1", "text": "سلام"}))
    await settle(b)
    kinds = [(f["type"], f.get("text")) for f in frames]
    assert kinds == [("chunk", "سلام "), ("chunk", "جواد"), ("done", "سلام جواد")], kinds
    assert b.latency_ms is not None

    # tool answer: only "done"
    b = Bridge(FakeElsa("tool"), asyncio.Event())
    send, frames = await collect(b)
    await b.on_message(send, json.dumps({"type": "chat", "id": "2", "text": "یه پوشه بساز"}))
    await settle(b)
    assert [f["type"] for f in frames] == ["done"] and frames[0]["text"] == "پوشه ساخته شد."

    # failure becomes a readable error frame
    b = Bridge(FakeElsa("error"), asyncio.Event())
    send, frames = await collect(b)
    await b.on_message(send, json.dumps({"type": "chat", "id": "3", "text": "hi"}))
    await settle(b)
    assert frames[-1] == {"type": "error", "id": "3", "message": "Can't reach Ollama"}, frames

    # a second message while one is running is rejected, not interleaved
    b = Bridge(FakeElsa("slow"), asyncio.Event())
    send, frames = await collect(b)
    await b.on_message(send, json.dumps({"type": "chat", "id": "4", "text": "a"}))
    await asyncio.sleep(0.05)
    await b.on_message(send, json.dumps({"type": "chat", "id": "5", "text": "b"}))
    await settle(b)
    assert any(f["type"] == "error" and f["id"] == "5" for f in frames)
    assert any(f["type"] == "done" and f["id"] == "4" for f in frames)

    # sleep command answers and then asks the process to stop
    stop = asyncio.Event()
    b = Bridge(FakeElsa(), stop)
    send, frames = await collect(b)
    await b.on_message(send, json.dumps({"type": "chat", "id": "6", "text": "خاموش شو"}))
    await settle(b)
    assert [f["type"] for f in frames] == ["done", "shutdown"], frames
    assert stop.is_set() and b.shutdown_requested

    # junk input, empty chat and ping
    b = Bridge(FakeElsa(), asyncio.Event())
    send, frames = await collect(b)
    await b.on_message(send, "not json")
    await b.on_message(send, json.dumps([1, 2]))
    await b.on_message(send, json.dumps({"type": "chat", "text": "   "}))
    await b.on_message(send, json.dumps({"type": "ping"}))
    assert frames == [{"type": "pong"}] and not b._tasks

    # Stop button: cancels the running answer, frees the lock, HUD gets "cancelled"
    b = Bridge(FakeElsa("hang"), asyncio.Event())
    send, frames = await collect(b)
    await b.on_message(send, json.dumps({"type": "chat", "id": "7", "text": "سلام"}))
    await asyncio.sleep(0.1)
    await b.on_message(send, json.dumps({"type": "cancel"}))
    await settle(b)
    kinds = [f["type"] for f in frames]
    assert kinds == ["chunk", "cancelled"], kinds
    assert not b.turn_lock.locked()
    b.elsa.mode = "stream"
    await b.on_message(send, json.dumps({"type": "chat", "id": "8", "text": "دوباره"}))
    await settle(b)
    assert frames[-1] == {"type": "done", "id": "8", "text": "سلام جواد"}

    # A pending safety confirmation becomes buttons; tool events are forwarded
    b = Bridge(FakeElsa("confirm"), asyncio.Event())
    send, frames = await collect(b)
    await b.on_message(send, json.dumps({"type": "chat", "id": "9", "text": "دانلودها رو مرتب کن"}))
    await settle(b)
    kinds = [f["type"] for f in frames]
    assert "tool" in kinds and kinds[-2:] == ["done", "confirm"], kinds
    assert frames[-1]["confirmText"] == "تأیید می‌کنم" and frames[-1]["cancelText"] == "لغو"

    # Model list in stats frames
    from bridge import read_stats
    stats = read_stats(120, [{"name": "gemma3:4b", "gb": 3.3}, {"name": "qwen3:4b", "gb": 2.6}])
    assert stats["modelMemoryGB"] == 5.9 and stats["models"][0]["name"] == "gemma3:4b"

    print("Bridge tests passed ✅")


asyncio.run(main())
