"""Voice expression mapping tests; no TTS provider or audio device required."""
import unittest

from emotion.voice import (
    LiveVoiceExpression,
    VoiceExpressionProfile,
    derive_voice_expression,
    fish_direction_stream,
    hold_final_sentence,
)


def make_snapshot(mode="open", tone="balanced", **changes):
    values = {
        "joy": 52, "excitement": 38, "contentment": 58, "sadness": 8,
        "loneliness": 6, "disappointment": 7, "anger": 6, "irritation": 7,
        "anxiety": 10, "stress": 12, "fear": 4, "affection": 62,
        "trust": 58, "distrust": 6, "frustration": 7, "hurt": 4,
        "resentment": 3, "jealousy": 4, "pride": 48, "shame": 3,
        "guilt": 3, "curiosity": 72, "calmness": 62, "hope": 60,
        "motivation": 60, "boredom": 8, "confusion": 5, "relief": 28,
        "gratitude": 40, "anticipation": 45, "insecurity": 8,
        "admiration": 38, "surprise": 20,
    }
    values.update(changes)
    return {
        "values": values,
        "relational_mode": mode,
        "response_profile": {
            "tone": tone, "relational_mode": mode, "warmth": 65,
            "playfulness": 60, "directness": 55, "engagement": 70,
        },
    }


class VoiceExpressionTests(unittest.TestCase):
    def test_sulking_is_reserved_and_never_hostile(self):
        profile = derive_voice_expression(make_snapshot(
            mode="sulking", tone="reserved", hurt=72, resentment=68,
        ))
        self.assertIn("hurt and reserved", profile.direction)
        self.assertIn("never hostile", profile.direction)
        self.assertIn("never hostile or sarcastic", profile.direction)
        self.assertLessEqual(profile.speed, 0.985)

    def test_guarded_behavior_stays_cautious_in_voice(self):
        profile = derive_voice_expression(make_snapshot(mode="guarded", tone="cautious", distrust=70, hurt=55))
        self.assertIn("measured, cautious and reserved", profile.direction)
        self.assertLessEqual(profile.speed, 0.985)

    def test_firm_behavior_is_clear_without_shouting(self):
        profile = derive_voice_expression(make_snapshot(mode="firm", tone="firm", anger=20, irritation=10))
        self.assertIn("firm, controlled and direct", profile.direction)
        self.assertIn("do not shout", profile.direction)
        self.assertLessEqual(profile.speed, 1.015)

    def test_joy_and_excitement_make_delivery_livelier(self):
        profile = derive_voice_expression(make_snapshot(
            mode="open", tone="upbeat", joy=92, excitement=96,
        ))
        self.assertIn("bright, upbeat and lively", profile.direction)
        self.assertGreater(profile.speed, 1.0)

    def test_anger_is_firm_but_not_shouted(self):
        profile = derive_voice_expression(make_snapshot(
            mode="angry", tone="firm", anger=90, irritation=88,
        ))
        self.assertIn("firm, controlled and direct", profile.direction)
        self.assertIn("do not shout", profile.direction)
        self.assertLessEqual(profile.speed, 1.015)

    def test_anxiety_is_measured_and_reassuring(self):
        profile = derive_voice_expression(make_snapshot(
            mode="anxious", tone="reassuring", anxiety=82, stress=78,
        ))
        self.assertIn("calm and reassuring", profile.direction)
        self.assertLessEqual(profile.speed, 1.0)

    def test_all_speed_values_stay_in_a_subtle_safe_range(self):
        profile = derive_voice_expression(make_snapshot(
            mode="open", tone="balanced",
            joy=100, excitement=100, motivation=100, curiosity=100,
            sadness=0, stress=0, anxiety=0, hurt=0, calmness=0,
        ))
        self.assertGreaterEqual(profile.speed, 0.94)
        self.assertLessEqual(profile.speed, 1.06)

    def test_profile_round_trip(self):
        profile = derive_voice_expression(make_snapshot(mode="affectionate", tone="warm"))
        restored = VoiceExpressionProfile.from_dict(profile.to_dict())
        self.assertEqual(restored, profile)

    def test_fish_direction_is_added_only_to_first_chunk(self):
        profile = VoiceExpressionProfile(direction="warm and sincere", speed=1.02)
        self.assertEqual(
            list(fish_direction_stream(["Hello, ", "how are you?"], profile)),
            ["[warm and sincere] Hello, ", "how are you?"],
        )

    def test_live_profile_changes_apply_to_the_next_sentence(self):
        live = LiveVoiceExpression({"direction": "bright and upbeat", "speed": 1.02})

        def source():
            yield "The first sentence. "
            live.update({"direction": "soft and gentle", "speed": 0.98})
            yield "The second sentence. "

        self.assertEqual(
            list(fish_direction_stream(source(), live)),
            [
                "[bright and upbeat] The first sentence. ",
                "[soft and gentle, with slightly slower pacing] The second sentence. ",
            ],
        )

    def test_final_sentence_wait_does_not_delay_the_first_sentence(self):
        live = LiveVoiceExpression({"direction": "bright"})
        yielded = []

        def source():
            yield "First sentence. "
            yielded.append("first")
            live.update({"direction": "gentle"})
            yield "Final sentence. "

        output = list(hold_final_sentence(source(), live, wait_seconds=0.0))
        self.assertEqual(yielded, ["first"])
        self.assertEqual(output, ["First sentence. ", "Final sentence. "])

    def test_unchanged_appraisal_clears_pending_without_changing_revision(self):
        live = LiveVoiceExpression({"direction": "balanced"})
        live.set_pending(True)
        _, before = live.snapshot()
        self.assertFalse(live.update({"direction": "balanced"}))
        _, after = live.snapshot()
        self.assertEqual(after, before)
        self.assertFalse(live.is_pending())

    def test_single_sentence_is_not_held_for_a_live_update(self):
        live = LiveVoiceExpression({"direction": "balanced"})
        self.assertEqual(
            list(hold_final_sentence(["A short answer."], live, wait_seconds=1.0)),
            ["A short answer."],
        )

    def test_missing_profile_leaves_text_unchanged(self):
        self.assertEqual(list(fish_direction_stream(["Hello", " there"], None)), ["Hello", " there"])


if __name__ == "__main__":
    unittest.main()
