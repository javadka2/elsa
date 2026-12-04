"""One command that tells you exactly why the voice does or does not work.

    cd ELSA-full && voice/venv/bin/python3 -m voice.cli doctor

It checks, in order: the running service, duplicate copies, microphone choice and level,
the wake word itself (you say it, it shows the score), ELSA's bridge, the Fish key and the
speech-to-text model. Every FAIL line says what to do.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

OK, WARN, FAIL = "PASS", "WARN", "FAIL"


def classify_wake(peak: float, threshold: float, ambient: float = 0.0) -> tuple[str, str]:
    """Judge the wake word from the best score while you said it AND the best score
    while the room was quiet (a model that fires in silence is just as broken)."""
    if ambient >= threshold:
        raise_to = min(0.9, round(ambient + 0.1, 2))
        return FAIL, (f"it fires BY ITSELF in a quiet room (score {ambient:.2f} >= threshold {threshold}). "
                      f"Something near the Mac may be saying the word, or the threshold is too low: set wake.threshold to {raise_to} "
                      "in voice/config.yaml (then say it again to check it still hears you).")
    if peak >= threshold:
        return OK, f"heard it (best score {peak:.2f} >= threshold {threshold}; quiet-room score {ambient:.2f})"
    if peak >= max(0.15, threshold * 0.5):
        suggest = max(round(ambient + 0.05, 2), 0.15, round(peak * 0.8, 2))
        return WARN, (f"heard something but too weakly (best {peak:.2f}, threshold {threshold}). "
                      f"Set wake.threshold to {suggest} in voice/config.yaml, or move closer to the Mac mic.")
    return FAIL, (f"did not hear it (best score {peak:.2f}). Usual causes: wrong microphone (a Bluetooth headset), "
                  "no microphone permission for Terminal, or you said a different word.")


def judge_wake_loop(loop: dict | None) -> tuple[str, str]:
    """Health of the wake loop INSIDE the running service (from /status)."""
    if not loop:
        return FAIL, "the service has no wake loop at all (it said 'wake word disabled' at start-up): see logs/voice.log"
    if not loop.get("alive"):
        return FAIL, f"the wake loop thread is dead (last error: {loop.get('last_error') or 'none'}). Restart: pkill -f voice.server"
    quiet = loop.get("seconds_since_frame")
    if quiet is not None and quiet > 5:
        return FAIL, (f"no audio reached the service for {quiet}s: its microphone stream is stuck "
                      f"(restarts so far {loop.get('mic_restarts', 0)}). Restart: pkill -f voice.server")
    if (loop.get("digital_silence_for") or 0) > 5:
        return FAIL, (f"the service receives only digital silence ({loop['digital_silence_for']}s of exact zeros): macOS gives the "
                      "microphone to Terminal (and programs running in it) but not to a background Python process or a wrapper app. "
                      "Fix: pkill -f voice.server, then double-click 'Start ELSA Voice.command' and keep that window open (it minimizes itself)")
    return OK, (f"alive, {loop.get('frames', 0)} audio frames, mic restarts {loop.get('mic_restarts', 0)}, "
                f"errors {loop.get('errors', 0)}")


def judge_service_vs_test(local_peak: float, threshold: float, before: dict | None, after: dict | None) -> tuple[str, str]:
    """Did the RUNNING service hear the same word this test just heard?"""
    if not after or not after.get("wake_loop"):
        return WARN, "could not read the service status after the test"
    heard = after["wake_loop"].get("recent_peak", 0.0)
    woke = (after.get("wake_count", 0) or 0) > ((before or {}).get("wake_count", 0) or 0)
    if local_peak < threshold:
        return OK, "(service comparison skipped: the test itself did not hear the word)"
    if woke:
        return OK, f"the service woke up too (its best score {heard:.2f})"
    if heard >= threshold:
        return WARN, (f"the service heard it (score {heard:.2f}) but did not wake: look at logs/voice.log right after saying it")
    return FAIL, (f"this test heard the word ({local_peak:.2f}) but the RUNNING service only saw {heard:.2f}. "
                  "Its microphone stream is not receiving your voice. Restart it: pkill -f voice.server, then start ELSA again.")


def judge_level(level: int) -> tuple[str, str]:
    if level < 30:
        return FAIL, (f"almost silent (peak {level}). Give Terminal microphone access in System Settings > "
                      "Privacy & Security > Microphone, then restart Terminal.")
    if level < 300:
        return WARN, f"very quiet (peak {level}). Speak closer or raise the input volume."
    return OK, f"peak level {level}"


def input_device_advice(name: str, configured) -> tuple[str, str]:
    low = name.lower()
    builtin = "macbook" in low or "built-in" in low or "built in" in low
    if configured:
        return OK, f"using configured input '{configured}' -> {name}"
    if builtin:
        return OK, f"default input is the Mac's own microphone ({name})"
    return WARN, (f"default input is '{name}'. Headsets send compressed, weak audio and wake words suffer. "
                  "Set audio.input_device to a part of the Mac microphone name in voice/config.yaml.")


class Report:
    def __init__(self):
        self.rows: list[tuple[str, str, str]] = []

    def add(self, status: str, title: str, detail: str = "") -> None:
        self.rows.append((status, title, detail))
        icon = {OK: "✅", WARN: "⚠️ ", FAIL: "❌"}[status]
        print(f"{icon} {title}" + (f": {detail}" if detail else ""), flush=True)

    @property
    def failed(self) -> bool:
        return any(status == FAIL for status, _, _ in self.rows)


def _get(url: str, timeout: float = 1.5):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.read()


def run(cfg: dict, here: Path) -> int:
    r = Report()
    port = cfg["server"]["port"]
    host = cfg["server"]["host"]

    def fetch_status():
        try:
            return json.loads(_get(f"http://{host}:{port}/status"))
        except Exception:
            return None

    # 1) the service
    status = None
    try:
        status = json.loads(_get(f"http://{host}:{port}/status"))
        r.add(OK, "Voice service is running", f"port {port}, started {status.get('started_at', '?')}")
        if status.get("wake"):
            loop_status, loop_detail = judge_wake_loop(status.get("wake_loop"))
            r.add(loop_status, "Wake loop health inside the service", loop_detail)
        if not status.get("wake"):
            r.add(FAIL, "Wake word is NOT active inside the service",
                  "see logs/voice.log (look for 'wake word disabled'); the usual cause is the model file or the microphone")
        else:
            r.add(OK, "Wake word is active inside the service",
                  f"model={status.get('wake_model')}, threshold={status.get('threshold')}, wakes so far={status.get('wake_count', 0)}"
                  + (f", last at {status['last_wake_at']}" if status.get("last_wake_at") else ""))
    except Exception:
        r.add(FAIL, "Voice service is not running",
              "start it with: double-click 'Start ELSA Voice.command' (or Start ELSA.command), or install the background service")

    # how the running service was started (a Terminal-attached process can use the microphone)
    try:
        pids = subprocess.run(["pgrep", "-f", "voice.server"], capture_output=True, text=True, timeout=5).stdout.split()
        for pid in pids[:1]:
            info = subprocess.run(["ps", "-o", "tty=,ppid=", "-p", pid], capture_output=True, text=True, timeout=5).stdout.split()
            tty = info[0] if info else "?"
            attached = tty not in ("??", "?", "")
            r.add(OK if attached else WARN, "How the service was started",
                  f"pid {pid}, terminal {tty}" if attached else
                  f"pid {pid} runs detached (no Terminal). On macOS that usually means it gets no microphone")
    except Exception:
        pass

    # 2) duplicates
    try:
        out = subprocess.run(["pgrep", "-fl", "voice.server"], capture_output=True, text=True, timeout=5).stdout
        count = len([line for line in out.splitlines() if "python" in line.lower()])
        if count > 1:
            r.add(WARN, f"{count} copies of the voice service are running", "stop extras with: pkill -f voice.server, then start one")
    except Exception:
        pass

    # 3) microphone
    try:
        import numpy as np
        import sounddevice as sd
        configured = cfg["audio"].get("input_device")
        try:
            info = sd.query_devices(device=configured, kind="input") if configured else sd.query_devices(kind="input")
            r.add(*input_device_advice(info["name"], configured))
        except Exception as error:
            r.add(FAIL, "Configured microphone not found", f"{error}. Check audio.input_device in voice/config.yaml")
            info = None
        if info is not None:
            recording = sd.rec(int(1.5 * 16000), samplerate=16000, channels=1, dtype="int16", device=configured or None)
            sd.wait()
            status_, detail = judge_level(int(np.abs(recording).max()))
            r.add(status_, "Microphone level", detail)
    except Exception as error:
        r.add(FAIL, "Cannot use the microphone", str(error))

    # 4) the wake word itself
    try:
        import numpy as np
        import sounddevice as sd
        from .wake.oww import OpenWakeWord
        engine = OpenWakeWord(cfg["wake"])
        threshold = float(cfg["wake"].get("threshold", 0.5))
        word = str(cfg["wake"].get("model"))
        device = cfg["audio"].get("input_device") or None

        def listen(stream, seconds: float, warmup: float = 0.0, stop_at: float | None = None) -> float:
            """Best score over `seconds`; the first `warmup` seconds are fed to the model
            but not counted (its internal buffers need ~1.5 s of audio to be meaningful)."""
            peak, started = 0.0, time.time()
            while time.time() - started < seconds:
                frame, _ = stream.read(1280)
                scores = engine.m.predict(frame[:, 0])
                if time.time() - started < warmup:
                    continue
                peak = max(peak, float(max(scores.values()) if scores else 0.0))
                if stop_at is not None and peak >= stop_at:
                    break
            return peak

        with sd.InputStream(samplerate=16000, channels=1, dtype="int16", blocksize=1280, device=device) as stream:
            print("\n🤫 Stay completely silent for 4 seconds (checking the room)…", flush=True)
            ambient = listen(stream, 4.0, warmup=1.6)
            engine.m.reset()
            print(f"🎤 Now say  “{word}”  (up to 8 seconds)…", flush=True)
            peak = listen(stream, 8.0, stop_at=threshold)
        r.add(*classify_wake(peak, threshold, ambient))
        if status is not None:               # did the RUNNING service hear the same word?
            time.sleep(1.0)
            cmp_status, cmp_detail = judge_service_vs_test(peak, threshold, status, fetch_status())
            r.add(cmp_status, "Running service vs this test", cmp_detail)
    except Exception as error:
        r.add(FAIL, "Wake word model could not run", str(error)[:300])

    # 5) ELSA
    ecfg = cfg.get("elsa", {}) or {}
    health = ecfg.get("health_url", "http://127.0.0.1:8765/health")
    try:
        _get(health)
        r.add(OK, "ELSA engine is reachable", health)
    except Exception:
        r.add(WARN, "ELSA engine is not running right now", "fine: the wake word will start it")
    launch = ecfg.get("launch_command") or str(here.parent / "Start ELSA.command")
    r.add(OK if Path(launch).exists() else FAIL, "Launcher for ELSA + HUD", launch)

    # 6) speech output / input
    key_ok = bool(os.environ.get("FISH_API_KEY"))
    r.add(OK if key_ok else FAIL, "Fish Audio key",
          "found" if key_ok else "FISH_API_KEY is missing from voice/.env (replies will use the plain Mac voice)")
    try:
        import faster_whisper  # noqa: F401
        size = (cfg.get("stt", {}) or {}).get("model", "small")
        cache = Path.home() / ".cache" / "huggingface" / "hub"
        have = any(cache.glob(f"models--*faster-whisper-{size}*")) if cache.exists() else False
        r.add(OK if have else WARN, f"Speech recognition model '{size}'",
              "downloaded" if have else "not downloaded yet; the first spoken request will download it (~0.5 GB) and feel slow")
    except ImportError:
        r.add(FAIL, "faster-whisper is not installed", "run: bash voice/setup.sh")

    print()
    if r.failed:
        print("Fix the ❌ lines first; then run this again.")
    else:
        print("All essential checks passed. Say the wake word with ELSA closed to try the full flow.")
    return 1 if r.failed else 0
