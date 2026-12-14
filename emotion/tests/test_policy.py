import unittest

from emotion.policy import should_appraise_message


class EmotionAppraisalPolicyTests(unittest.TestCase):
    def test_neutral_utility_messages_do_not_request_an_extra_groq_call(self):
        self.assertFalse(should_appraise_message("A neutral factual update."))
        self.assertFalse(should_appraise_message("Search the web for the latest release."))
        self.assertFalse(should_appraise_message("سلام"))

    def test_english_emotional_events_are_appraised(self):
        self.assertTrue(should_appraise_message("I feel genuinely happy about this."))
        self.assertTrue(should_appraise_message("I am disappointed by what happened."))
        self.assertTrue(should_appraise_message("Thank you, I appreciate that."))

    def test_persian_emotional_events_are_appraised(self):
        self.assertTrue(should_appraise_message("من ازت دلخورم."))
        self.assertTrue(should_appraise_message("واقعاً خوشحال شدم، ممنونم."))
        self.assertTrue(should_appraise_message("ببخش، نمی‌خواستم ناراحتت کنم."))

    def test_active_relationship_state_allows_repair_context(self):
        self.assertTrue(
            should_appraise_message(
                "I want to talk with you about what happened.",
                relational_mode="sulking",
            )
        )
        self.assertFalse(
            should_appraise_message(
                "Search for a restaurant near me.",
                relational_mode="sulking",
            )
        )


if __name__ == "__main__":
    unittest.main()
