"""Local WebSocket bridge between the ELSA engine and the HUD (Electron/React).

    python main.py --ui        # starts ELSA + this bridge on ws://127.0.0.1:8765/ws

Protocol (JSON text frames)
  UI -> ELSA   {"type":"chat","id":"...","text":"..."}   send a message
                {"type":"cancel"}                           stop the current answer
  ELSA -> UI   {"type":"hello","history":[...],"stats":{...},"emotion":{...}}
                {"type":"emotion","snapshot":{...}}             current emotional state
                {"type":"chunk","id":"...","text":"..."}    streamed reply text
                {"type":"done","id":"...","text":"..."}     final reply text
                {"type":"error","id":"...","message":"..."}
                {"type":"cancelled","id":"..."}             the answer was stopped
                {"type":"confirm","id":"...","confirmText":"..","cancelText":".."}
                {"type":"tool","name":"..","status":"running|done|error"}
                {"type":"notice","text":"..."}              ELSA speaks first (morning brief)
                {"type":"shutdown"}                         the user said "shut down"
                {"type":"stats","cpu":..,"memoryUsed":..,...,"latency":ms}

The bridge only listens on 127.0.0.1 and rejects browser connections from any
origin that is not the HUD: ELSA can delete files and shut the Mac down, so a
random website must never be able to talk to it.
"""
from __future__ import annotations

import asyncio
import base64
import json
import re
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import psutil

from config import MORNING_BRIEF_TIME, OLLAMA_URL, CHAT_MODEL, LLM_PROVIDER, env_int
from conversation.language import detect_language
from conversation.turn import run_turn
from lifecycle import is_sleep_command, sleep_reply
from memory.service import get_recent_messages_timed

HOST = "127.0.0.1"
PORT = env_int("ELSA_BRIDGE_PORT", env_int("EDITH_BRIDGE_PORT", 8765))
if not 1 <= PORT <= 65535:
    PORT = 8765
STATS_INTERVAL = 2.0
MAX_TEXT_CHARS = 8000

def _voice_expression(snapshot: dict | None, user_text: str | None = None) -> dict | None:
    """Build the provider-neutral speech profile without moving emotion logic into the host."""
    if not isinstance(snapshot, dict):
        return None
    try:
        from emotion.expression import detect_reactions
        from emotion.voice import derive_voice_expression
        return derive_voice_expression(snapshot, detect_reactions(user_text)).to_dict()
    except Exception as error:
        print(f"[voice] emotion expression unavailable ({type(error).__name__})", flush=True)
        return None


# Vite dev server (Electron dev mode) and a packaged file:// build. Add more
# with ELSA_BRIDGE_ORIGINS="http://127.0.0.1:4173,..." if needed.
ALLOWED_ORIGINS = {
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "file://",
    *(o.strip() for o in os.getenv("ELSA_BRIDGE_ORIGINS", os.getenv("EDITH_BRIDGE_ORIGINS", "")).split(",") if o.strip()),
}


def origin_allowed(origin: str | None) -> bool:
    # Non-browser clients send no Origin header; browsers always do and cannot fake it.
    return origin is None or origin in ALLOWED_ORIGINS


STT_MAX_BYTES = 4 * 1024 * 1024          # ~2 minutes of 16 kHz mono 16-bit; voice captures stop at 15 s


async def transcribe_wav(elsa, body: bytes, language: str | None) -> tuple[int, dict]:
    """Shared by POST /stt (voice service) and the HUD microphone (WebSocket "stt")."""
    if language is not None and not re.fullmatch(r"[a-z]{2,3}", language):
        return 400, {"error": "bad language code"}
    if len(body) > STT_MAX_BYTES:
        return 413, {"error": "audio too large"}
    if len(body) < 64 or body[:4] != b"RIFF" or body[8:12] != b"WAVE":
        return 400, {"error": "expected a WAV file"}
    transcribe = getattr(getattr(elsa, "llm", None), "transcribe", None)
    if transcribe is None:
        return 501, {"error": "speech-to-text is not available"}
    try:
        text = await transcribe(body, language=language)
    except Exception as error:      # classified for the caller; it falls back or tells the user
        from llm.groq_provider import GroqQuotaError, GroqRateLimitError
        status = 429 if isinstance(error, (GroqRateLimitError, GroqQuotaError)) else 502
        print(f"[stt] cloud transcription failed ({type(error).__name__})", flush=True)
        return status, {"error": type(error).__name__}
    return 200, {"text": text, "engine": "groq-whisper"}


async def handle_stt(elsa, request):
    """POST /stt: WAV in, JSON out. Lets the separate voice service use Groq Whisper without
    ever holding the API key or the VPN proxy (both live in this process)."""
    from aiohttp import web      # imported lazily, like the rest of the bridge
    if not origin_allowed(request.headers.get("Origin")):
        return web.json_response({"error": "forbidden origin"}, status=403)
    body = await request.read()
    status, payload = await transcribe_wav(elsa, body, request.query.get("lang") or None)
    return web.json_response(payload, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))

def run_open(arguments: list[str]) -> bool:
    """Open a path or System Settings URL on macOS; arguments are never shell-expanded."""
    if sys.platform != "darwin":
        return False
    try:
        subprocess.run(["/usr/bin/open", *arguments], check=True, timeout=15)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def fetch_ollama_models() -> list[dict]:
    """Local Ollama models currently in RAM (normally only semantic embeddings)."""
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/ps", timeout=0.8) as response:
            data = json.load(response)
    except Exception:
        return []
    return [
        {"name": item.get("name", "?"), "gb": round(float(item.get("size", 0)) / 1024**3, 1)}
        for item in data.get("models", [])
    ]


def read_stats(latency_ms: int | None = None, models: list[dict] | None = None) -> dict:
    memory = psutil.virtual_memory()
    used = memory.total - memory.available
    disk = shutil.disk_usage(Path.home())
    return {
        "type": "stats",
        "cpu": psutil.cpu_percent(interval=None),
        "cpuCores": psutil.cpu_count(logical=True) or 1,
        "memoryUsed": used / memory.total * 100,
        "memoryDetail": f"{used / 1024**3:.1f} / {memory.total / 1024**3:.0f} GB",
        "storageUsed": disk.used / disk.total * 100,
        "storageDetail": f"{disk.free / 1024**3:.0f} GB available",
        "latency": latency_ms,
        "models": models or [],
        "modelMemoryGB": round(sum(m["gb"] for m in (models or [])), 1),
        "provider": "Groq Cloud" if LLM_PROVIDER == "groq" else LLM_PROVIDER,
        "chatModel": CHAT_MODEL,
    }


class Bridge:
    """Transport-independent logic; the aiohttp part below only moves frames."""

    def __init__(self, elsa, stop_event: asyncio.Event):
        self.elsa = elsa
        self.stop_event = stop_event
        self.clients: set = set()  # async send(str) callables
        self.turn_lock = asyncio.Lock()
        self.latency_ms: int | None = None
        self._tasks: set[asyncio.Task] = set()
        self.shutdown_requested = False
        self.models: list[dict] = []
        self.allowed_paths: set[str] = set()
        self.allowed_web_urls: set[str] = set()
        self.pending_files: list[dict] = []
        self._current: asyncio.Task | None = None
        self._brief_date = ""
        self._active_turn_id: str | None = None
        self._turn_voice_expressions: dict[str, dict] = {}
        if hasattr(elsa, "add_listener"):
            elsa.add_listener(self._on_engine_event)

    def _on_engine_event(self, event: dict) -> None:
        """Capture structured results and attach turn-scoped voice expression."""
        if event.get("type") == "emotion":
            event = dict(event)
            turn_id = str(event.get("id") or self._active_turn_id or "")
            if turn_id:
                event["id"] = turn_id
            profile = _voice_expression(event.get("snapshot"))
            if profile:
                event["voice_expression"] = profile
                # Only keep the profile for a turn while its text is still
                # being streamed. Late appraisal events are broadcast directly
                # to the matching active voice stream and must not leak in this map.
                if turn_id and turn_id == self._active_turn_id:
                    self._turn_voice_expressions[turn_id] = profile
                    if len(self._turn_voice_expressions) > 100:
                        self._turn_voice_expressions = dict(list(self._turn_voice_expressions.items())[-60:])
        if event.get("type") == "files":
            items = [item for item in event.get("items", []) if item.get("path")]
            for item in items:
                try:
                    self.allowed_paths.add(str(Path(item["path"]).expanduser().resolve()))
                except OSError:
                    continue
            self.pending_files.extend(items)
            self.pending_files = self.pending_files[-100:]
            if len(self.allowed_paths) > 1000:
                self.allowed_paths = set(list(self.allowed_paths)[-500:])
            return
        if event.get("type") == "web":
            if event.get("stage") in {"starting", "error", "cancelled"}:
                self.allowed_web_urls.clear()
            from urllib.parse import urlsplit
            for source in event.get("sources", [])[:8]:
                if not isinstance(source, dict):
                    continue
                urls = [source.get("url")]
                links = source.get("links", [])
                if isinstance(links, list):
                    urls.extend(link.get("url") for link in links[:40] if isinstance(link, dict))
                for url in urls:
                    if not isinstance(url, str) or len(url) > 2048:
                        continue
                    try:
                        parsed = urlsplit(url)
                        if parsed.scheme in {"http", "https"} and parsed.hostname and parsed.username is None and parsed.password is None:
                            self.allowed_web_urls.add(url)
                    except ValueError:
                        pass
        try:
            task = asyncio.get_running_loop().create_task(self.broadcast(event))
        except RuntimeError:
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ---- clients -------------------------------------------------------
    async def broadcast(self, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False)
        for send in list(self.clients):
            try:
                await send(data)
            except Exception:
                self.clients.discard(send)

    async def hello(self) -> dict:
        history = await get_recent_messages_timed(limit=12)
        emotion = self.elsa.emotion_snapshot() if hasattr(self.elsa, "emotion_snapshot") else None
        voice_expression = _voice_expression(emotion)
        return {
            "type": "hello",
            "assistant": "ELSA",
            "language": self.elsa.last_language,
            "history": history,
            "stats": read_stats(self.latency_ms, self.models),
            "emotion": emotion,
            "voice_expression": voice_expression,
        }

    async def _stt(self, send, data: dict) -> None:
        request_id = str(data.get("id") or "")[:64]
        language = data.get("lang") or None
        try:
            body = base64.b64decode(str(data.get("audio") or ""), validate=True)
        except (ValueError, TypeError):
            status, payload = 400, {"error": "bad audio encoding"}
        else:
            status, payload = await transcribe_wav(self.elsa, body, language if isinstance(language, str) else None)
        reply = {"type": "stt_result", "id": request_id, "ok": status == 200, "status": status, **payload}
        try:
            await send(json.dumps(reply, ensure_ascii=False))       # `send` is the socket's send_str
        except Exception as error:
            print(f"[stt] could not deliver the result to the HUD ({type(error).__name__})", flush=True)

    async def on_message(self, send, raw: str) -> None:
        try:
            data = json.loads(raw)
        except ValueError:
            return
        if not isinstance(data, dict):
            return

        kind = data.get("type")
        if kind == "stt":
            # HUD microphone: base64 WAV in, {"type": "stt_result"} back to this client only.
            task = asyncio.create_task(self._stt(send, data))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        elif kind == "chat":
            text = str(data.get("text", "")).strip()[:MAX_TEXT_CHARS]
            if not text:
                return
            msg_id = str(data.get("id") or int(time.time() * 1000))
            # Run as a task so "interrupt" can still arrive while ELSA answers.
            task = asyncio.create_task(self._chat(msg_id, text))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        elif kind == "file_action":
            action = str(data.get("action", ""))
            raw_path = str(data.get("path", ""))
            if action in {"open", "reveal"} and raw_path:
                try:
                    path = Path(raw_path).expanduser().resolve()
                    if str(path) in self.allowed_paths and path.exists():
                        await asyncio.to_thread(
                            run_open,
                            ["-R", str(path)] if action == "reveal" else [str(path)],
                        )
                except OSError:
                    pass
        elif kind == "open_web_source":
            # User-initiated only, exact source URL from current retrieval.
            # Never launch a model-generated command or scheme.
            url = data.get("url")
            if isinstance(url, str) and url in self.allowed_web_urls:
                try:
                    from tools.mac.safari_browser import open_link
                    await asyncio.to_thread(open_link, url)
                except Exception:
                    pass
        elif kind == "open_settings":
            url = str(data.get("url", ""))
            if url.startswith("x-apple.systempreferences:com.apple.preference.security"):
                await asyncio.to_thread(run_open, [url])
        elif kind == "cancel":
            if self._current is not None and not self._current.done():
                self._current.cancel()
        elif kind == "ping":
            await send(json.dumps({"type": "pong"}))

    # ---- one chat turn -------------------------------------------------
    async def _chat(self, msg_id: str, text: str) -> None:
        if self.turn_lock.locked():
            await self.broadcast({
                "type": "error",
                "id": msg_id,
                "message": "ELSA is still answering the previous message.",
            })
            return

        async with self.turn_lock:
            self._current = asyncio.current_task()
            if is_sleep_command(text):
                await self._sleep(msg_id, text)
                return

            self.pending_files = []
            started = time.monotonic()
            self.latency_ms = None  # never reuse the previous turn's latency
            first_chunk_at: float | None = None
            queue: asyncio.Queue = asyncio.Queue()

            async def pump() -> None:
                # One sender keeps chunks strictly ordered. The first chunk
                # carries the exact expression for this response turn.
                expression_sent = False
                while True:
                    chunk = await queue.get()
                    if chunk is None:
                        return
                    payload = {"type": "chunk", "id": msg_id, "text": chunk}
                    if not expression_sent:
                        profile = self._turn_voice_expressions.get(msg_id)
                        if profile:
                            payload["voice_expression"] = profile
                        expression_sent = True
                    await self.broadcast(payload)

            def on_chunk(chunk: str) -> None:
                nonlocal first_chunk_at
                if first_chunk_at is None:
                    first_chunk_at = time.monotonic()
                    self.latency_ms = int((first_chunk_at - started) * 1000)
                    print(f"[latency] first_text_ms={self.latency_ms}", flush=True)
                queue.put_nowait(chunk)

            pump_task = asyncio.create_task(pump())
            if hasattr(self.elsa, "emotion_snapshot"):
                try:
                    current_snapshot = self.elsa.emotion_snapshot()
                except Exception:
                    current_snapshot = None
                self._turn_voice_expressions[msg_id] = _voice_expression(current_snapshot, text) or {}
            self._active_turn_id = msg_id
            set_turn_id = getattr(self.elsa, "set_bridge_turn_id", None)
            if callable(set_turn_id):
                set_turn_id(msg_id)
            try:
                turn = await run_turn(self.elsa, text, on_chunk=on_chunk)
            except Exception as error:
                if callable(set_turn_id):
                    set_turn_id(None)
                queue.put_nowait(None)
                await pump_task
                self.pending_files = []
                await self.broadcast({"type": "error", "id": msg_id, "message": str(error) or error.__class__.__name__})
                self._turn_voice_expressions.pop(msg_id, None)
                self._active_turn_id = None
                return
            except asyncio.CancelledError:
                # The user pressed Stop: keep the lock/queue consistent and tell the HUD.
                if callable(set_turn_id):
                    set_turn_id(None)
                queue.put_nowait(None)
                await pump_task
                self.pending_files = []
                await self.broadcast({"type": "cancelled", "id": msg_id})
                self._turn_voice_expressions.pop(msg_id, None)
                self._active_turn_id = None
                return  # swallowing the cancellation releases the turn lock
            except BaseException:
                if callable(set_turn_id):
                    set_turn_id(None)
                self._active_turn_id = None
                pump_task.cancel()
                raise

            if callable(set_turn_id):
                set_turn_id(None)
            queue.put_nowait(None)
            await pump_task
            elapsed_ms = int((time.monotonic() - started) * 1000)
            if first_chunk_at is None:
                self.latency_ms = elapsed_ms
                print(f"[latency] first_text_ms={self.latency_ms} (non-streaming)", flush=True)
            print(f"[latency] turn_total_ms={elapsed_ms}", flush=True)
            try:
                from emotion.vocal import find_cues
                cues = find_cues(turn.response)
                if cues:       # the HUD hides the markers, so say here whether the model used any
                    print(f"[voice] sounds in reply: {', '.join(cues)}", flush=True)
            except Exception:
                pass
            done_payload = {"type": "done", "id": msg_id, "text": turn.response}
            profile = self._turn_voice_expressions.get(msg_id)
            if profile:
                done_payload["voice_expression"] = profile
            if self.pending_files:
                done_payload["files"] = self.pending_files[-100:]
            self.pending_files = []
            await self.broadcast(done_payload)
            self._turn_voice_expressions.pop(msg_id, None)
            self._active_turn_id = None
            if getattr(self.elsa, "pending_confirmation", None):
                english = self.elsa.last_language == "en"
                await self.broadcast({
                    "type": "confirm",
                    "id": msg_id,
                    "confirmText": "confirm" if english else "تأیید می‌کنم",
                    "cancelText": "cancel" if english else "لغو",
                })

    async def _sleep(self, msg_id: str, text: str) -> None:
        language = detect_language(text, fallback=self.elsa.last_language)
        reply = sleep_reply(language)
        await self.broadcast({"type": "done", "id": msg_id, "text": reply})
        # Close the HUD window too, then let main.py close the active provider and local services.
        self.shutdown_requested = True
        await self.broadcast({"type": "shutdown"})
        await asyncio.sleep(0.6)
        self.stop_event.set()

    # ---- background loops ---------------------------------------------
    async def stats_loop(self) -> None:
        psutil.cpu_percent(interval=None)  # prime: the first call always returns 0.0
        tick = 0
        while True:
            await asyncio.sleep(STATS_INTERVAL)
            if self.clients:
                try:
                    if tick % 3 == 0:  # `ollama ps` every ~6 s is plenty
                        self.models = await asyncio.to_thread(fetch_ollama_models)
                    tick += 1
                    await self.broadcast(read_stats(self.latency_ms, self.models))
                except Exception:
                    pass

    async def brief_loop(self) -> None:
        """Once a day, at MORNING_BRIEF_TIME, push a brief to the open HUD."""
        if not MORNING_BRIEF_TIME:
            return
        while True:
            await asyncio.sleep(30)
            now = datetime.now().astimezone()
            today = now.strftime("%Y-%m-%d")
            try:
                hour, minute = (int(part) for part in MORNING_BRIEF_TIME.split(":"))
            except ValueError:
                return
            if not self.clients or self._brief_date == today or (now.hour, now.minute) < (hour, minute):
                continue
            self._brief_date = today
            try:
                from memory.service import save_message
                from tools.automation_tools import daily_brief

                text = await daily_brief(language=self.elsa.last_language)
                await save_message(role="assistant", content=text)
                await self.broadcast({"type": "notice", "text": text})
            except Exception as error:
                print(f"Morning brief failed: {error}")


# ---- aiohttp transport (thin) ---------------------------------------------
async def run_bridge(elsa, *, stop_event: asyncio.Event | None = None) -> bool:
    """Serve the HUD until stopped. Returns True when the user asked ELSA to shut down."""
    from aiohttp import WSMsgType, web

    stop = stop_event or asyncio.Event()
    bridge = Bridge(elsa, stop)

    async def ws_handler(request: web.Request) -> web.StreamResponse:
        if not origin_allowed(request.headers.get("Origin")):
            return web.Response(status=403, text="forbidden origin")

        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=2_000_000)
        await ws.prepare(request)
        send = ws.send_str
        bridge.clients.add(send)
        try:
            await send(json.dumps(await bridge.hello(), ensure_ascii=False))
            async for message in ws:
                if message.type == WSMsgType.TEXT:
                    await bridge.on_message(send, message.data)
                elif message.type == WSMsgType.ERROR:
                    break
        finally:
            bridge.clients.discard(send)
        return ws

    async def health(_request: web.Request) -> web.Response:
        return web.json_response({"ok": True})

    async def stt_handler(request: web.Request) -> web.Response:
        return await handle_stt(elsa, request)

    app = web.Application(client_max_size=STT_MAX_BYTES + 4096)
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/health", health)
    app.router.add_post("/stt", stt_handler)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, HOST, PORT)
    await site.start()
    print(f"🔌 UI bridge: ws://{HOST}:{PORT}/ws", flush=True)

    background = [
        asyncio.create_task(bridge.stats_loop()),
        asyncio.create_task(bridge.brief_loop()),
    ]
    try:
        await stop.wait()
    finally:
        for task in background:
            task.cancel()
        await asyncio.gather(*background, return_exceptions=True)

        # A window close or engine shutdown must not leave chat/tool tasks running
        # against an Ollama client or database that main.py is about to close.
        active_tasks = list(bridge._tasks)
        for task in active_tasks:
            if not task.done():
                task.cancel()
        if active_tasks:
            await asyncio.gather(*active_tasks, return_exceptions=True)
        bridge._tasks.clear()
        await runner.cleanup()
    return bridge.shutdown_requested
