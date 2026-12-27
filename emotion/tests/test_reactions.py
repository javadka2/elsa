from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from emotion import (
    APPRAISAL_SYSTEM_PROMPT, EmotionAssessment, EmotionEngine, EmotionRuntime,
    build_expression_guide, build_response_context, detect_reaction, detect_reactions,
)
from emotion.voice import derive_voice_expression


class DetectionTests(unittest.TestCase):
    def test_real_conversation_messages(self):
        self.assertEqual(detect_reaction("hey my sexy girl"), "affection")
        self.assertEqual(detect_reaction("how r u today my hot darling"), "affection")
        self.assertEqual(detect_reaction("say i love u sexy"), "affection")
        self.assertEqual(detect_reactions("fuck u alexa , u dont like me"), ("insult", "unloved"))

    def test_persian_cues(self):
        self.assertEqual(detect_reaction("دوستت دارم عزیزم"), "affection")
        self.assertEqual(detect_reaction("خفه شو"), "insult")
        self.assertEqual(detect_reaction("تو منو دوست نداری"), "unloved")
        self.assertEqual(detect_reaction("دوستم نداری؟"), "unloved")
        self.assertEqual(detect_reaction("حالم بده"), "user_sad")
        self.assertEqual(detect_reaction("ببخشید بابت قبل"), "apology")

    def test_ordinary_messages_and_frustration_with_things_are_not_cues(self):
        for text in ("resume the music on spotify", "play music on spotify", "this stupid bug is killing me",
                     "این کد مزخرفه", "چند تا فایل تو دسکتاپ هست؟", "", None):
            self.assertEqual(detect_reactions(text), (), text)


class GuideTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = EmotionEngine().snapshot()

    def test_insult_is_hurt_not_cheerful_and_keeps_the_guardrails(self):
        guide = build_expression_guide(self.snapshot, detect_reactions("fuck u alexa , u dont like me"))
        self.assertIn("genuinely hurt", guide)
        self.assertIn("Do NOT answer with a cheerful", guide)
        for rule in ("Never retaliate", "withhold help", "if he then asks for something, do it"):
            self.assertIn(rule, guide)

    def test_pet_name_only_when_the_bond_is_warm_enough(self):
        warm = build_expression_guide(self.snapshot, ("affection",))
        self.assertIn("my love", warm)
        cold = EmotionEngine()
        cold.observe(EmotionAssessment(changes={"affection": -40}, source_message="x"))
        self.assertNotIn("my love", build_expression_guide(cold.snapshot(), ("affection",)))

    def test_lingering_hurt_colors_neutral_messages_and_calm_state_adds_nothing(self):
        self.assertEqual(build_expression_guide(self.snapshot, ()), "")
        hurt = EmotionEngine()
        hurt.observe(EmotionAssessment(changes={"hurt": 25}, source_message="x"))
        self.assertIn("still a bit hurt", build_expression_guide(hurt.snapshot(), ()))

    def test_apology_softens_more_when_hurt(self):
        hurt = EmotionEngine()
        hurt.observe(EmotionAssessment(changes={"hurt": 25}, source_message="x"))
        self.assertIn("you were hurt", build_expression_guide(hurt.snapshot(), ("apology",)))
        self.assertIn("Brush it off", build_expression_guide(self.snapshot, ("apology",)))


class VoiceTests(unittest.TestCase):
    def test_cue_overrides_direction_and_speed_only_when_present(self):
        snapshot = EmotionEngine().snapshot()
        plain = derive_voice_expression(snapshot)
        insult = derive_voice_expression(snapshot, ("insult",))
        self.assertIn("hurt", insult.direction)
        self.assertLess(insult.speed, plain.speed)
        self.assertEqual(derive_voice_expression(snapshot, ()).direction, plain.direction)
        self.assertIn("affectionate", derive_voice_expression(snapshot, ("affection",)).direction)

    def test_bridge_helper_uses_the_message(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ELSA"))
        from bridge import _voice_expression
        snapshot = EmotionEngine().snapshot().to_dict()
        self.assertIn("hurt", _voice_expression(snapshot, "خفه شو")["direction"])
        self.assertNotIn("hurt", _voice_expression(snapshot, "play music")["direction"])


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_response_context_adds_the_guide_only_for_cues_and_stays_compact_otherwise(self):
        class LLM:
            async def chat(self, **kw):
                return json.dumps({"changes": {"hurt": 9.0, "anger": 5.0}, "cause": "insult"})
        with tempfile.TemporaryDirectory() as directory:
            runtime = EmotionRuntime(llm=LLM(), model="m", state_path=Path(directory) / "s.json")
            plain = runtime.response_context()
            self.assertEqual(runtime.response_context("play music"), plain)
            self.assertLess(len(plain), 900)
            self.assertIn("Feeling for this reply", runtime.response_context("fuck u alexa"))
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                await runtime.process_user_message("fuck u alexa")
            self.assertIn("[emotion] appraised: hurt+9, anger+5", buffer.getvalue())

    def test_appraisal_prompt_has_intensity_anchors(self):
        self.assertIn("راهنمای شدت", APPRAISAL_SYSTEM_PROMPT)
        self.assertIn("۱۰–۱۸", APPRAISAL_SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
