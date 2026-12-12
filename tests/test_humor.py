import unittest

from humor import JOKES, curated_joke


class HumorTests(unittest.TestCase):
    def test_requires_explicit_joke_request(self):
        self.assertIsNone(curated_joke("What happened in Israel today?"))
        self.assertIsNone(curated_joke("Tell me about Israeli politics"))

    def test_routes_by_named_subject(self):
        self.assertIn("Bibi", curated_joke("Tell me a joke about Netanyahu", "1"))
        self.assertTrue(curated_joke("Make a joke about Hebrew", "2"))
        self.assertTrue(curated_joke("Roast billionaires", "3"))

    def test_varies_for_repeated_prompts_with_distinct_messages(self):
        question = "Tell me a joke about Israeli politics"
        self.assertGreater(len({curated_joke(question, str(i)) for i in range(30)}), 1)

    def test_bank_is_large_and_all_jokes_are_short(self):
        self.assertGreaterEqual(sum(map(len, JOKES.values())), 40)
        self.assertTrue(all(len(joke.encode()) < 280 for jokes in JOKES.values() for joke in jokes))


if __name__ == "__main__":
    unittest.main()
