"""Stays connected to Alexa's WebSocket and speaks what Alexa says in the HUD chat.

Replies to messages typed in the HUD, and Alexa's own announcements (notice),
are read aloud. Replies to messages that came from voice itself (id starts
with "voice-") are skipped here: the wake-word pipeline already speaks those.
"""
import json
import queue
import threading
import time

from emotion.voice import LiveVoiceExpression

_END = object()
STREAM_IDLE_SECONDS = 30.0      # a reply with no new text for this long is treated as finished


class _Stream:
    def __init__(self, voice_expression=None, message_id: str = ""):
        self.q: "queue.Queue" = queue.Queue()
        self.closed = False
        self.created_at = time.monotonic()
        self.message_id = str(message_id or "")
        self.voice_expression = (
            voice_expression if isinstance(voice_expression, LiveVoiceExpression)
            else LiveVoiceExpression(voice_expression if isinstance(voice_expression, dict) else None)
        )

    def put(self, text):
        if not self.closed:
            self.q.put(text)

    def close(self):
        if not self.closed:
            self.closed = True
            self.q.put(_END)

    def iterate(self):
        while True:
            try:
                item = self.q.get(timeout=STREAM_IDLE_SECONDS)
            except queue.Empty:
                return                      # Alexa stopped mid-reply: end the speech instead of waiting forever
            if item is _END:
                return
            yield item


class ChatSpeaker:
    def __init__(self, ws_url, speak, stop, cfg, own_prefix="voice-", muted=lambda: False):
        self.ws_url, self.speak, self.stop = ws_url, speak, stop
        self.speak_replies = bool(cfg.get("speak_typed_replies", True))
        self.speak_notices = bool(cfg.get("speak_notices", True))
        self.own_prefix, self.muted = own_prefix, muted
        self._sessions: dict[str, _Stream] = {}
        self._queued_streams: dict[str, _Stream] = {}
        self._expressions: dict[str, dict] = {}
        self._default_expression = LiveVoiceExpression()
        self._jobs: "queue.Queue" = queue.Queue()
        self._current: _Stream | None = None
        self._run = threading.Event()

    # ---- frame handling (kept separate from the socket so it is testable) ----
    def _new_job(self, stream: _Stream):
        if self._current is not None:          # a new answer cuts off the old one
            self._current.close()
            self.stop()
        if stream.message_id:
            self._queued_streams[stream.message_id] = stream
        self._jobs.put(stream)

    @staticmethod
    def _expression_from_event(d: dict):
        profile = d.get("voice_expression")
        if isinstance(profile, dict):
            return profile
        snapshot = d.get("snapshot")
        if isinstance(snapshot, dict):
            try:
                from emotion.voice import derive_voice_expression
                return derive_voice_expression(snapshot).to_dict()
            except Exception:
                return None
        return None

    def handle(self, d: dict):
        kind, mid = d.get("type"), str(d.get("id", "") or "")
        if kind == "hello":
            profile = d.get("voice_expression") or self._expression_from_event(d)
            if isinstance(profile, dict):
                self._default_expression.update(profile)
            return
        if kind == "emotion_pending":
            active = self._sessions.get(mid) or self._queued_streams.get(mid)
            if active is None and self._current is not None:
                if not mid or self._current.message_id == mid:
                    active = self._current
            if active is not None:
                active.voice_expression.set_pending(bool(d.get("pending")))
            return
        if kind == "emotion":
            profile = self._expression_from_event(d)
            if profile:
                self._default_expression.update(profile)
                session = self._sessions.get(mid)
                active = session or self._queued_streams.get(mid)
                if mid and not mid.startswith(self.own_prefix) and session is not None:
                    self._expressions[mid] = profile
                if active is None and self._current is not None:
                    if not mid or self._current.message_id == mid:
                        active = self._current
                if active is not None:
                    active.voice_expression.update(profile)
            return
        if kind == "notice":
            if self.speak_notices and d.get("text") and not self.muted():
                s = _Stream(self._default_expression)
                s.put(d["text"])
                s.close()
                self._new_job(s)
            return
        if kind not in ("chunk", "done", "error", "cancelled") or str(mid).startswith(self.own_prefix):
            return
        if not self.speak_replies or self.muted():
            return
        if kind == "chunk":
            profile = d.get("voice_expression") or self._expressions.get(mid) or self._default_expression
            s = self._sessions.get(mid)
            if s is None:
                s = self._sessions[mid] = _Stream(profile, message_id=mid)
                self._new_job(s)
            elif isinstance(d.get("voice_expression"), dict):
                s.voice_expression.update(d["voice_expression"], clear_pending=False)
            s.put(d.get("text", ""))
        elif kind == "done":
            profile = d.get("voice_expression") or self._expressions.pop(mid, None) or self._default_expression
            s = self._sessions.pop(mid, None)
            if s is None:                       # tool/answer paths send no chunks
                s = _Stream(profile, message_id=mid)
                s.put(d.get("text", ""))
                s.close()
                if d.get("text"):
                    self._new_job(s)
            else:
                if isinstance(profile, dict):
                    s.voice_expression.update(profile, clear_pending=False)
                s.close()
            self._expressions.pop(mid, None)
        else:                                   # error / cancelled
            s = self._sessions.pop(mid, None)
            self._expressions.pop(mid, None)
            if s is not None:
                s.close()
                self.stop()

    def _close_all(self):
        """The connection to Alexa dropped: no open reply can ever complete."""
        for stream in list(self._sessions.values()):
            stream.close()
        self._sessions.clear()
        for stream in self._queued_streams.values():
            stream.close()
        self._queued_streams.clear()
        self._expressions.clear()

    def cancel_current(self):
        """Used by the wake word: stop reading whatever is being read right now."""
        if self._current is not None:
            self._current.close()
        self.stop()

    # ---- threads -------------------------------------------------------------
    def _worker(self):
        while self._run.is_set():
            try:
                stream = self._jobs.get(timeout=1)
            except queue.Empty:
                continue
            self._current = stream
            if stream.message_id:
                self._queued_streams.pop(stream.message_id, None)
            try:
                print(f"[voice-latency] reply_queue_ms={(time.monotonic()-stream.created_at)*1000:.0f}", flush=True)
                # server.say owns the single clean_stream pass. Keeping the
                # sentence boundaries intact lets live emotion tags change
                # between spoken sentences without buffering the whole reply.
                self.speak(
                    stream.iterate(),
                    expression=stream.voice_expression,
                )
            except Exception as e:
                print(f"[voice] could not speak chat reply: {e}")
            finally:
                stream.close()
                self._current = None

    def _reader(self):
        import websocket
        delay = 2
        while self._run.is_set():
            ws = None
            try:
                ws = websocket.create_connection(self.ws_url, timeout=10, suppress_origin=True)
                ws.settimeout(30)
                delay = 2
                print("[voice] connected to Alexa chat")
                while self._run.is_set():
                    try:
                        raw = ws.recv()
                    except websocket.WebSocketTimeoutException:
                        continue
                    if not raw:
                        break
                    try:
                        self.handle(json.loads(raw))
                    except ValueError:
                        pass
            except Exception:
                pass                            # Alexa not running yet: just retry quietly
            finally:
                self._close_all()
                try:
                    ws and ws.close()
                except Exception:
                    pass
            time.sleep(delay)
            delay = min(delay * 2, 15)

    def start(self):
        self._run.set()
        threading.Thread(target=self._worker, daemon=True).start()
        threading.Thread(target=self._reader, daemon=True).start()

    def close(self):
        self._run.clear()
