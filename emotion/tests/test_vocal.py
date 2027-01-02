from __future__ import annotations

import unittest

from emotion import EmotionEngine, build_expression_guide, detect_reactions
from emotion.vocal import BY_KEY, encode_cues, expand_cues, find_cues, strip_cues, strip_display


def voiced(key, persian=False):
    """What the speech layer should produce for a cue; read from CUES so tuning them keeps tests green."""
    cue = BY_KEY[key]
    return f"{cue.tag} {cue.fa if persian else cue.en}".strip()


class MarkerTests(unittest.TestCase):
    def test_markers_become_fish_cues_with_sound_words(self):
        spoken = expand_cues(encode_cues("Hey love {kiss} for you"))
        self.assertEqual(spoken, f"Hey love {voiced('kiss')} for you")
        self.assertIn(voiced("laugh"), expand_cues(encode_cues("{laugh} stop it")))
        self.assertIn("[chuckling]", expand_cues(encode_cues("{Soft Laugh} oh you")))
        self.assertIn("[sobbing]", expand_cues(encode_cues("{cry}")))
        self.assertIn("[smiling warmly]", expand_cues(encode_cues("{smile} thank you")))

    def test_aliases_and_action_style_are_understood(self):
        for text in ("{laughs}", "{LOL}", "*laughs*", "*laughs loudly*"):
            self.assertIn("[laughing]", expand_cues(encode_cues(text)), text)
        self.assertIn("[soft kiss sound]", expand_cues(encode_cues("*blows a kiss*")))

    def test_persian_reply_uses_persian_sound_words_and_unknown_markers_vanish(self):
        self.assertEqual(expand_cues(encode_cues("وای {laugh} چه حرفی!")), f"وای {voiced('laugh', True)} چه حرفی!")
        self.assertEqual(expand_cues(encode_cues("{cry}"), persian=True), voiced("cry", True))
        self.assertEqual(encode_cues("a {nonsense} b"), "a  b")
        self.assertEqual(encode_cues("ordinary {x: 1} text"), "ordinary {x: 1} text")

    def test_find_cues_lists_what_the_reply_will_voice(self):
        self.assertEqual(find_cues("Hey {kiss} love, {Giggle} stop *sighs*"), ["kiss", "giggle", "sigh"])
        self.assertEqual(find_cues("nothing special {x: 1}"), [])

    def test_strip_helpers(self):
        self.assertEqual(strip_display("Hey {kiss} love, *sighs* ok {unknown}"), "Hey love, ok {unknown}")
        self.assertEqual(strip_cues(encode_cues("a {kiss} b")).strip(), "a b")
        self.assertEqual(expand_cues("plain text"), "plain text")


class RequestTests(unittest.TestCase):
    def test_real_conversation_requests(self):
        self.assertEqual(detect_reactions("just kiss me")[0], "sound_request")
        self.assertEqual(detect_reactions("u cant make kiss voice?")[0], "sound_request")
        self.assertEqual(detect_reactions("بوسم کن")[0], "sound_request")
        self.assertEqual(detect_reactions("بخند")[0], "sound_request")
        self.assertEqual(detect_reactions("hahaha that was great")[0], "user_laugh")
        self.assertEqual(detect_reactions("😂😂")[0], "user_laugh")

    def test_music_requests_are_not_sound_requests(self):
        for text in ("play cry me a river", "put on the song kiss me by Ed", "آهنگ گریه رو پخش کن"):
            self.assertNotIn("sound_request", detect_reactions(text), text)

    def test_guide_overrides_the_refusal_and_offers_the_legend_only_on_emotional_turns(self):
        snapshot = EmotionEngine().snapshot()
        guide = build_expression_guide(snapshot, detect_reactions("just kiss me"))
        self.assertIn("never refuse", guide)
        self.assertIn("{kiss}", guide)
        self.assertIn("never explicit", guide)
        self.assertIn("{giggle}", build_expression_guide(snapshot, ("affection",)))
        self.assertEqual(build_expression_guide(snapshot, ()), "")      # no noises on ordinary turns


if __name__ == "__main__":
    unittest.main()
