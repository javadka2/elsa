"""The ONLY place voice knows about Alexa. Talks to Alexa's own WebSocket bridge
(ws://127.0.0.1:8765/ws) exactly like the HUD does:

  voice -> Alexa  {"type":"chat","id":...,"text":...}
  Alexa -> voice  {"type":"chunk"|"done"|"error"|"cancelled"|"confirm"|"shutdown", ...}
"""
import json
import subprocess
import time
import urllib.error
import urllib.request
import uuid

from emotion.voice import LiveVoiceExpression


# ---- starting Alexa -----------------------------------------------------------
def is_up(health_url: str, timeout=1.0) -> bool:
    if not health_url:
        return True
    try:
        urllib.request.urlopen(health_url, timeout=timeout).close()
        return True
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


def launch(command: str):
    """Start Alexa + HUD. A .command file is opened like a double-click."""
    if not command:
        return
    if command.endswith(".command") or command.endswith(".app"):
        subprocess.Popen(["open", command])
    else:
        subprocess.Popen(command, shell=True, start_new_session=True)


def wait_until_up(health_url: str, timeout=150, poll=1.5) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if is_up(health_url):
            return True
        time.sleep(poll)
    return False


# ---- optional events to Alexa/HUD (kept for later; off by default) ------------
def notify(url: str, event: str, data: dict | None = None):
    if not url:
        return
    try:
        body = json.dumps({"source": "voice", "event": event, "data": data or {}}).encode()
        req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=0.5).close()
    except Exception:
        pass


# ---- chatting ----------------------------------------------------------------
class Reply:
    """One Alexa answer. Iterate .chunks() to get text as it streams in."""

    def __init__(self, ws, msg_id: str, timeout: float = 180.0):
        self.ws, self.id, self.deadline = ws, msg_id, time.time() + timeout
        self.confirm = False      # Alexa wants a yes/no for a risky action
        self.shutdown = False     # user told Alexa to shut down
        self.error = None
        self.done_text = ""
        self.voice_expression = LiveVoiceExpression()

    def _recv(self):
        import websocket
        while time.time() < self.deadline:
            try:
                return json.loads(self.ws.recv())
            except websocket.WebSocketTimeoutException:
                continue
            except ValueError:
                continue
        raise TimeoutError("Alexa did not answer in time")

    def chunks(self):
        got_stream = False
        try:
            while True:
                d = self._recv()
                kind = d.get("type")
                if kind == "hello":
                    profile = d.get("voice_expression")
                    if isinstance(profile, dict):
                        self.voice_expression.update(profile)
                elif kind == "emotion_pending" and d.get("id") == self.id:
                    self.voice_expression.set_pending(bool(d.get("pending")))
                elif kind == "emotion" and d.get("id") == self.id:
                    profile = d.get("voice_expression")
                    if isinstance(profile, dict):
                        self.voice_expression.update(profile)
                elif kind == "chunk" and d.get("id") == self.id:
                    got_stream = True
                    profile = d.get("voice_expression")
                    if isinstance(profile, dict):
                        self.voice_expression.update(profile, clear_pending=False)
                    yield d.get("text", "")
                elif kind == "done" and d.get("id") == self.id:
                    profile = d.get("voice_expression")
                    if isinstance(profile, dict):
                        self.voice_expression.update(profile, clear_pending=False)
                    self.done_text = d.get("text", "")
                    if not got_stream and self.done_text:
                        yield self.done_text      # tool/answer paths send no chunks
                    break
                elif kind == "error" and d.get("id") == self.id:
                    self.error = d.get("message", "error")
                    return
                elif kind == "cancelled" and d.get("id") == self.id:
                    return
                elif kind == "shutdown":
                    self.shutdown = True
                # hello / stats / tool / notice / other ids are ignored
        except Exception as e:
            self.error = str(e)
            return
        self._drain_after_done()

    def _drain_after_done(self):
        """`confirm` and `shutdown` are sent right after `done`; catch them."""
        import websocket
        try:
            self.ws.settimeout(0.7)
            end = time.time() + 0.7
            while time.time() < end:
                d = json.loads(self.ws.recv())
                if d.get("type") == "confirm" and d.get("id") == self.id:
                    self.confirm = True
                elif d.get("type") == "emotion_pending" and d.get("id") == self.id:
                    self.voice_expression.set_pending(bool(d.get("pending")))
                elif d.get("type") == "emotion" and d.get("id") == self.id:
                    profile = d.get("voice_expression")
                    if isinstance(profile, dict):
                        self.voice_expression.update(profile)
                elif d.get("type") == "shutdown":
                    self.shutdown = True
        except Exception:
            pass


class ElsaSocket:
    def __init__(self, ws_url: str):
        self.ws_url = ws_url
        self.ws = None

    def ask(self, text: str, timeout: float = 180.0) -> Reply:
        import websocket
        # suppress_origin: Alexa's bridge accepts clients that send no Origin
        # header (non-browser) and rejects unknown browser origins.
        self.ws = websocket.create_connection(self.ws_url, timeout=10, suppress_origin=True)
        self.ws.settimeout(5)
        msg_id = "voice-" + uuid.uuid4().hex[:8]
        self.ws.send(json.dumps({"type": "chat", "id": msg_id, "text": text}, ensure_ascii=False))
        return Reply(self.ws, msg_id, timeout)

    def close(self):
        try:
            if self.ws:
                self.ws.close()
        except Exception:
            pass
        self.ws = None
