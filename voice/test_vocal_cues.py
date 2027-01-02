"""Sound cues survive speech cleaning and reach Fish as bracket cues (offline)."""
import unittest

from emotion.vocal import BY_KEY
from emotion.voice import VoiceExpressionProfile, fish_direction_stream
from voice.tts.clean import clean_stream
from voice.tts.local_say import SayTTS


class VocalCueTests(unittest.TestCase):
    def fish(self, chunks, direction="warm, tender"):
        return "".join(fish_direction_stream(list(clean_stream(chunks)), VoiceExpressionProfile(direction=direction)))

    def test_cue_survives_cleaning_and_becomes_a_fish_tag(self):
        text = self.fish(["Hey love {kiss} you made my day. ", "{giggle} Stop it!"])
        self.assertIn(f"{BY_KEY['kiss'].tag} {BY_KEY['kiss'].en}", text)         # read from CUES: tunable
        self.assertIn(f"{BY_KEY['giggle'].tag} {BY_KEY['giggle'].en}", text)
        self.assertNotIn("{", text)

    def test_marker_split_across_stream_chunks(self):
        self.assertIn("[laughing]", self.fish(["That is so funny {la", "ugh} really"]))

    def test_persian_reply_keeps_persian_sound_words_even_for_a_sound_only_sentence(self):
        text = self.fish(["وای {laugh} چه حرفی زدی! ", "{cry}"])
        self.assertIn(f"{BY_KEY['laugh'].tag} {BY_KEY['laugh'].fa}", text)
        self.assertIn(f"{BY_KEY['cry'].tag} {BY_KEY['cry'].fa}", text)

    def test_offline_say_drops_the_sounds_instead_of_reading_markers(self):
        said = []
        engine = SayTTS({})
        engine._proc = None
        engine._stopped = False
        import subprocess
        real = subprocess.Popen
        try:
            subprocess.Popen = lambda cmd, *a, **k: said.append(cmd[-1]) or type("P", (), {"wait": lambda s: 0, "poll": lambda s: 0})()
            engine._say("hello \ue003 there", 175)
            engine._say("\ue001", 175)             # a sound alone: nothing to say
        finally:
            subprocess.Popen = real
        self.assertEqual(said, ["hello there"])


if __name__ == "__main__":
    unittest.main()
