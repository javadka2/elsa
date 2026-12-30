"""Persian TTS second chance, STT idle unload (offline)."""
import os
import time
import unittest

from voice.stt.whisper_engine import WhisperSTT
from voice.tts import fish as fish_module
from voice.tts.base import TTSEngine, TTSError
from voice.tts.manager import TTSManager

CFG = {"voice_id": "v", "model": "s2.1-pro", "model_fa": "s3-pro-free", "language_fa": "fa",
       "model_fa_fallback": "s2.1-pro"}


class PersianFallbackTests(unittest.TestCase):
    def setUp(self):
        os.environ["FISH_API_KEY"] = "test"

    def test_persian_retries_on_the_older_model_and_english_is_declined(self):
        seen = []
        real = fish_module.FishTTS.speak
        fish_module.FishTTS.speak = lambda self, chunks, *, expression=None: seen.append(
            (self.model_fa, self.language_fa, list(chunks)))
        try:
            engine = fish_module.FishPersianFallbackTTS(CFG, {})
            engine.speak(iter(["سلام، حالت چطوره؟ ", "خوبم."]))
            self.assertEqual(seen, [("s2.1-pro", "", ["سلام، حالت چطوره؟ ", "خوبم."])])
            with self.assertRaises(TTSError):
                engine.speak(iter(["Hello there. "]))
            self.assertEqual(len(seen), 1)
        finally:
            fish_module.FishTTS.speak = real

    def test_manager_uses_the_fallback_when_the_free_tier_fails_and_skips_it_for_english(self):
        class Fake(TTSEngine):
            def __init__(self, name, fail_for):
                self.name, self.fail_for, self.spoken = name, fail_for, []
            def speak(self, chunks, *, expression=None):
                text = "".join(chunks)
                if self.fail_for(text):
                    raise TTSError(f"{self.name} down")
                self.spoken.append(text)
            def stop(self):
                pass
        is_fa = lambda t: any("\u0600" <= c <= "\u06ff" for c in t)
        engines = {"fish": Fake("fish", lambda t: True),
                   "fish_fa_fallback": Fake("fish-fa-fallback", lambda t: not is_fa(t)),
                   "local": Fake("local", lambda t: is_fa(t))}
        manager = TTSManager({"engine_order": ["fish", "fish_fa_fallback", "local"], "local": {}, "fish": {}}, {})
        manager._build = lambda name: engines[name]
        self.assertEqual(manager.speak(iter(["سلام دنیا. "])), "fish-fa-fallback")
        self.assertEqual(manager.speak(iter(["Hello world. "])), "local")


class IdleUnloadTests(unittest.TestCase):
    def test_model_is_dropped_after_quiet_and_reloaded_on_demand(self):
        loads = []

        class Model:
            def transcribe(self, *a, **k):
                class Seg: text = "hello"
                return [Seg()], type("I", (), {"language": "en"})()

        stt = WhisperSTT({"model": "tiny", "unload_after_seconds": 0.1})
        stt._load = lambda: (loads.append(1), setattr(stt, "_model", stt._model or Model()))[0]
        import numpy as np
        self.assertEqual(stt.transcribe(np.zeros(1600, dtype="float32")), "hello")
        self.assertIsNotNone(stt._model)
        time.sleep(0.4)
        self.assertIsNone(stt._model)                       # RAM given back
        self.assertEqual(stt.transcribe(np.zeros(1600, dtype="float32")), "hello")
        self.assertEqual(len(loads), 2)                     # loaded again on demand
        stt.unload()

    def test_zero_keeps_the_model_loaded(self):
        stt = WhisperSTT({"unload_after_seconds": 0})
        stt._schedule_unload()
        self.assertIsNone(stt._timer)


if __name__ == "__main__":
    unittest.main()
