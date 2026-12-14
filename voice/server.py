"""Alexa voice service. Run:  python -m voice.server   (from the project root)

Flow: wake word -> (start Alexa/ui if needed) -> "Yes?" -> listen -> STT -> Alexa -> speak

HTTP API (localhost only):
  POST /speak   {"text": "..."}  or {"chunks": ["...", "..."]}   -> speaks
  POST /stop                                                      -> shuts up now
  POST /mute    {"muted": true|false}                             -> silence chat replies
  GET  /status                                                    -> state
"""
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

from .audio.mic import Mic
from .bridge import elsa_client as elsa
from .reload import ConfigWatcher
from .tts.clean import clean_stream
from .tts.manager import TTSManager

HERE = Path(__file__).parent
VOICE_API_VERSION = 2


def load_env():
    env = HERE / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def load_tts_config(cfg: dict) -> dict:
    """tts section + pronunciations.yaml (config.yaml entries win)."""
    tts_cfg = dict(cfg["tts"])
    words: dict = {}
    path = HERE / "pronunciations.yaml"
    if path.exists():
        words.update(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    words.update(tts_cfg.get("pronunciations") or {})
    tts_cfg["pronunciations"] = words
    return tts_cfg


def _already_running(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex((host, int(port))) == 0


def main(with_wake=True):
    load_env()
    cfg = yaml.safe_load((HERE / "config.yaml").read_text())
    # A second copy would fight over the microphone and then crash on the busy port.
    if _already_running(cfg["server"]["host"], cfg["server"]["port"]):
        print(f"[voice] The voice service is already running on port {cfg['server']['port']}. Nothing to do.")
        print("        Stop it with:  pkill -f voice.server")
        raise SystemExit(0)
    tts = TTSManager(load_tts_config(cfg), cfg["audio"])
    watcher = ConfigWatcher(
        [HERE / "config.yaml", HERE / "pronunciations.yaml"],
        lambda: yaml.safe_load((HERE / "config.yaml").read_text()),
    )

    def describe_voice(tcfg: dict) -> str:
        fish = tcfg.get("fish", {})
        voice_en = str(fish.get("voice_id", ""))[:8]
        voice_fa = str(fish.get("voice_id_fa") or fish.get("voice_id", ""))[:8]
        model_en = fish.get("model", "s2.1-pro")
        model_fa = fish.get("model_fa", model_en)
        return (
            f"English voice {voice_en}… / model {model_en}; "
            f"Persian voice {voice_fa}… / model {model_fa}"
        )

    print(f"[voice] speaking with {describe_voice(tts.cfg)}", flush=True)

    def refresh_tts_config() -> None:
        new_cfg = watcher.check()
        if new_cfg is not None:
            tts.cfg = load_tts_config(new_cfg)
            tts.audio_cfg = new_cfg["audio"]
            tts.check_host = tts.cfg.get("online_check_host", "api.fish.audio")
            print(f"[voice] config reloaded: now {describe_voice(tts.cfg)}", flush=True)
        elif watcher.last_error:
            print(f"[voice] config.yaml has an error, keeping the previous settings: {watcher.last_error[:160]}", flush=True)
            watcher.last_error = ""
    events_url = cfg.get("bridge", {}).get("elsa_events_url", "")
    ecfg = dict(cfg.get("elsa", {}) or {})
    ecfg.setdefault("health_url", "http://127.0.0.1:8765/health")
    ecfg.setdefault("ws_url", "ws://127.0.0.1:8765/ws")
    ecfg.setdefault("startup_timeout", 150)
    if not ecfg.get("launch_command"):
        guess = HERE.parent / "Start ELSA.command"
        ecfg["launch_command"] = str(guess) if guess.exists() else ""
    # Alexa's bridge owns port 8765; the voice HTTP API must not collide with it.
    elsa_port = int(ecfg["ws_url"].rsplit(":", 1)[-1].split("/")[0])
    if int(cfg["server"]["port"]) == elsa_port:
        raise SystemExit(
            f"[voice] server.port {elsa_port} is Alexa's own port. "
            "Set server.port to 8766 in voice/config.yaml."
        )
    scfg = cfg.get("stt", {}) or {}
    state = {
        "last_engine": None, "wake": False, "last_heard": "", "muted": False,
        "wake_model": cfg["wake"].get("model"), "threshold": cfg["wake"].get("threshold"),
        "input_device": cfg["audio"].get("input_device"), "wake_count": 0, "last_wake_at": "",
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    stt_holder = {"engine": None}
    chat_speaker = {"obj": None}
    wake_ref = {"loop": None}
    mic = Mic(cfg["audio"].get("mic_rate", 16000), device=cfg["audio"].get("input_device"))

    def say(text_or_chunks, expression=None):
        refresh_tts_config()                       # edits to config.yaml apply to the next sentence
        chunks = [text_or_chunks] if isinstance(text_or_chunks, str) else text_or_chunks
        spoken_chunks = clean_stream(
            chunks, int((cfg.get("chat") or {}).get("max_spoken_chars", 500))
        )
        try:
            state["last_engine"] = tts.speak(spoken_chunks, expression=expression)
        except Exception as e:
            print(f"[voice] speak failed: {e}")

    def speak_async(chunks):
        def run():
            elsa.notify(events_url, "speaking_start")
            say(chunks)
            elsa.notify(events_url, "speaking_end")
        threading.Thread(target=run, daemon=True).start()

    def get_stt():
        if stt_holder["engine"] is None:
            from .stt.whisper_engine import WhisperSTT
            stt_holder["engine"] = WhisperSTT(scfg)
        return stt_holder["engine"]

    def on_wake():
        """Runs inside the wake thread, so the mic is ours until we return."""
        print("[voice] wake word!", flush=True)
        state["wake_count"] += 1
        state["last_wake_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        elsa.notify(events_url, "wake")
        if chat_speaker["obj"]:
            chat_speaker["obj"].cancel_current()
        tts.stop()

        # 1) make sure Alexa + ui are running (works even if nothing is open)
        if not elsa.is_up(ecfg.get("health_url", "")):
            say("One moment, I'm waking up.")
            print(f"[voice] Alexa is not running: launching {ecfg.get('launch_command') or '(no launch command!)'}", flush=True)
            elsa.launch(ecfg.get("launch_command", ""))
            if not elsa.wait_until_up(ecfg.get("health_url", ""), ecfg.get("startup_timeout", 120)):
                say("I could not start up.")
                return

        # 2) listen
        say("Yes?")
        mic.flush()
        from .audio.recorder import record_until_silence
        audio = record_until_silence(
            mic,
            silence_ms=scfg.get("silence_ms", 900),
            max_seconds=scfg.get("max_seconds", 15),
            no_speech_timeout=scfg.get("no_speech_timeout", 5),
            min_rms=scfg.get("min_rms", 350),
        )
        if audio is None:
            print("[voice] nobody spoke")
            return

        # 3) speech -> text
        try:
            text = get_stt().transcribe(audio)
        except Exception as e:
            print(f"[voice] STT failed: {e}")
            say("Sorry, speech recognition is not working.")
            return
        if not text:
            return
        state["last_heard"] = text
        elsa.notify(events_url, "heard", {"text": text})

        # 4) text -> Alexa (same WebSocket the HUD uses) -> speak the answer as it streams
        sock = elsa.ElsaSocket(ecfg["ws_url"])
        try:
            reply = sock.ask(text)
        except Exception as e:
            print(f"[voice] could not reach Alexa: {e}")
            say("I cannot reach my core.")
            return
        try:
            elsa.notify(events_url, "speaking_start")
            # The expression is populated from the correlated emotion frame while
            # Reply.chunks() is consumed by the streaming TTS manager.
            say(reply.chunks(), expression=lambda: reply.voice_expression)
            elsa.notify(events_url, "speaking_end")
            if reply.error:
                print(f"[voice] Alexa error: {reply.error}")
                say("Sorry, something went wrong.")
            elif reply.confirm:
                # Risky actions (delete files, shut down the Mac) are never
                # confirmed by voice: speech recognition could mishear.
                say("This needs your confirmation on the screen.")
        finally:
            sock.close()

    ccfg = cfg.get("chat", {}) or {}
    if ccfg.get("speak_typed_replies", True) or ccfg.get("speak_notices", True):
        from .bridge.listener import ChatSpeaker
        chat_speaker["obj"] = ChatSpeaker(
            ecfg["ws_url"], say, tts.stop, ccfg, muted=lambda: state["muted"]
        )
        chat_speaker["obj"].start()

    if with_wake:
        try:
            from .wake.loop import WakeLoop
            from .wake.oww import OpenWakeWord
            def unstick():
                if chat_speaker["obj"]:
                    chat_speaker["obj"].cancel_current()
                tts.reset()

            wl = WakeLoop(
                OpenWakeWord(cfg["wake"]), mic, on_wake, tts.speaking.is_set,
                cfg["wake"].get("mute_while_speaking", True), unstick=unstick,
            )
            wake_ref["loop"] = wl
            wl.start()
            state["wake"] = True
            print(f"[voice] listening for wake word: {cfg['wake']['model']}")
        except Exception as e:
            print(f"[voice] wake word disabled: {e}")

    class H(BaseHTTPRequestHandler):
        def _json(self, code, obj):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            if self.path == "/status":
                loop = wake_ref["loop"]
                self._json(200, {"voice_api_version": VOICE_API_VERSION,
                                 "speaking": tts.speaking.is_set(), **state,
                                 "wake_loop": loop.stats() if loop else None})
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(n) or b"{}")
            if self.path == "/speak":
                chunks = data.get("chunks") or [data.get("text", "")]
                tts.stop()
                speak_async(chunks)
                self._json(200, {"ok": True})
            elif self.path == "/stop":
                tts.stop()
                self._json(200, {"ok": True})
            elif self.path == "/mute":
                state["muted"] = bool(data.get("muted", True))
                if state["muted"]:
                    tts.stop()
                self._json(200, {"ok": True, "muted": state["muted"]})
            else:
                self._json(404, {"error": "not found"})

        def log_message(self, *a):
            pass

    host, port = cfg["server"]["host"], cfg["server"]["port"]
    print(f"[voice] service on http://{host}:{port}")
    ThreadingHTTPServer((host, port), H).serve_forever()


if __name__ == "__main__":
    main()
