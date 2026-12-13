import unittest

from crowd import Crowd


def event(user, text, emotes=""):
    return {"chatter_user_id": user, "message": {"text": text}, "emotes": emotes}


class CrowdTests(unittest.TestCase):
    def test_rewind_requires_distinct_chatters_and_honors_cooldown(self):
        crowd = Crowd()
        self.assertIsNone(crowd.observe("set", "rollers", event("1", "wheel up"), 0))
        self.assertIsNone(crowd.observe("set", "rollers", event("1", "🔥🔥"), 1))
        self.assertIsNone(crowd.observe("set", "rollers", event("2", "woiii"), 2))
        self.assertIn("wheel", crowd.observe("set", "rollers", event("3", "Dance Dance", "1:0-4,6-10"), 3))
        for user in "12345":
            self.assertIsNone(crowd.observe("set", "rollers", event(user, "🔥🔥"), 20))

    def test_no_carryover_between_streams_or_neutral_profiles(self):
        crowd = Crowd()
        for user in "12345":
            self.assertIsNone(crowd.observe("home", "rath", event(user, "mad drop"), 0))
        for user in "12":
            self.assertIsNone(crowd.observe("set-one", "rollers", event(user, "mad drop"), 4))
        self.assertIsNone(crowd.observe("set-two", "rollers", event("3", "mad drop"), 6))
        self.assertIsNone(crowd.observe("set-two", "rollers", event("4", "!rr track ID"), 7))

    def test_patwa_exchange_can_trigger_without_audio(self):
        crowd = Crowd()
        self.assertIsNone(crowd.observe("set", "rollers", event("1", "large up"), 0))
        self.assertIsNone(crowd.observe("set", "rollers", event("2", "bruk out"), 1))
        self.assertIsNotNone(crowd.observe("set", "rollers", event("3", "🔥"), 2))
