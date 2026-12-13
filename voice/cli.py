"""Quick tests, run from the project root:
  python -m voice.cli say "Hello, I am Alexa."     # test TTS (Fish -> local fallback)
  python -m voice.cli say-offline "Hello"          # force the local engine
  python -m voice.cli wake                         # test wake word only
  python -m voice.cli voice VOICE_ID "Text to say"  # hear a Fish voice id before putting it in config.yaml
  python -m voice.cli doctor                       # find out why the voice or wake word does not work
  python -m voice.cli names "Hey X, what is on your mind?" Javad Jahvahd Jawad
      # says the sentence once per spelling (X is replaced) so you can pick by ear
"""
import sys
import time
from pathlib import Path

import yaml

from .server import HERE, load_env, load_tts_config
from .tts.manager import TTSManager


def main():
    load_env()
    cfg = yaml.safe_load((HERE / "config.yaml").read_text())
    cmd = sys.argv[1] if len(sys.argv) > 1 else "say"
    text = " ".join(sys.argv[2:]) or "Hello, I am Alexa. Voice test."

    if cmd == "voice":
        voice_id = sys.argv[2] if len(sys.argv) > 2 else ""
        sample = " ".join(sys.argv[3:]) or "Hello, this is how I sound. سلام، این صدای من است."
        tts_cfg = load_tts_config(cfg)
        tts_cfg["fish"] = {**tts_cfg["fish"], "voice_id": voice_id, "voice_id_fa": ""}
        tts_cfg["engine_order"] = ["fish"]               # no silent fallback: you want to hear THIS voice
        used = TTSManager(tts_cfg, cfg["audio"]).speak([sample])
        print(f"spoken with: {used} (voice {voice_id[:8]}…)")
        return
    if cmd == "doctor":
        from .doctor import run as run_doctor
        raise SystemExit(run_doctor(cfg, HERE))
    if cmd == "names":
        template = sys.argv[2] if len(sys.argv) > 2 else "Hey X, what is on your mind?"
        variants = sys.argv[3:] or ["Javad"]
        tts_cfg = load_tts_config(cfg)
        tts_cfg["pronunciations"] = {}                 # hear each spelling exactly as written
        manager = TTSManager(tts_cfg, cfg["audio"])
        for number, variant in enumerate(variants, start=1):
            print(f"{number}: {variant}")
            manager.speak([template.replace("X", variant)])
            time.sleep(0.4)
        return
    if cmd in ("say", "say-offline"):
        if cmd == "say-offline":
            cfg["tts"]["engine_order"] = ["local"]
        t0 = time.time()
        used = TTSManager(load_tts_config(cfg), cfg["audio"]).speak([text])
        print(f"spoken with: {used}  ({time.time() - t0:.1f}s)")
    elif cmd == "wake":
        from .audio.mic import Mic
        from .wake.oww import OpenWakeWord
        eng = OpenWakeWord(cfg["wake"])
        mic = Mic(cfg["audio"]["mic_rate"], device=cfg["audio"].get("input_device"))
        mic.start()
        print(f"say the wake word ({cfg['wake']['model']}) ... Ctrl+C to quit")
        try:
            while True:
                f = mic.read()
                if f is not None and eng.process(f):
                    print("WAKE!")
        except KeyboardInterrupt:
            mic.stop()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
