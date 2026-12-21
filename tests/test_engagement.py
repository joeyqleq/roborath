import sqlite3
import tempfile
import unittest
from pathlib import Path

from engagement import Line, initialize, plan


class EngagementTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "state.db"
        self.db = sqlite3.connect(self.path)
        initialize(self.db)
        self.db.commit()
        self.settings = dict(mode="balanced", cooldown=0, hourly=1000, min_users=2, history=0)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def run_plan(self, ident="1", text="great bass", scope="twitch:test", now=10000,
                 preview=False, older=None, profile="rath"):
        return plan(self.db, scope=scope, profile=profile, message_id=ident,
                    recent=[Line("a", "the mix is good", now-1), Line("b", text, now)],
                    older=older or [], settings=self.settings, now=now, preview=preview)

    def trigger(self, kind, phrase, response="hello", cooldown=0, scope="twitch:test"):
        self.db.execute("INSERT INTO rr_triggers(scope,phrase,kind,response,cooldown,enabled) VALUES(?,?,?,?,?,1)",
                        (scope, phrase, kind, response, cooldown))
        self.db.commit()

    def test_stress_restart_scope_and_retention(self):
        for n in range(400):
            self.assertIsNotNone(self.run_plan(str(n), now=10000+n))
        self.db.close()
        self.db = sqlite3.connect(self.path)
        initialize(self.db)
        self.assertIsNone(self.run_plan("3", now=10401))
        self.assertIsNotNone(self.run_plan("3", scope="discord:42", now=10401))
        self.assertIsNotNone(self.run_plan("new", now=4000000))
        self.assertEqual(self.db.execute("SELECT count(*) FROM rr_engagement_events WHERE scope='twitch:test'").fetchone()[0], 1)

    def test_rate_and_preview(self):
        self.settings.update(cooldown=30, hourly=2)
        self.assertIsNotNone(self.run_plan(preview=True))
        self.assertEqual(self.db.execute("SELECT count(*) FROM rr_engagement_events").fetchone()[0], 0)
        self.assertIsNotNone(self.run_plan())
        self.assertIsNone(self.run_plan("2", now=10001))
        self.assertIsNotNone(self.run_plan("2", now=10030))
        self.assertIsNone(self.run_plan("3", now=10060))

    def test_trigger_off_and_literal_matching(self):
        self.settings["mode"] = "off"
        self.trigger("word", "bass", "greetings", 60)
        self.assertIsNone(self.run_plan(text="bassline"))
        self.assertEqual(self.run_plan(text="bass!").reply, "greetings")
        self.assertIsNone(self.run_plan("2", text="bass!", now=10001))
        self.assertIsNotNone(self.run_plan("3", text="bass!", now=10060))
        self.assertIsNone(self.run_plan("4", text="bass!", scope="twitch:other"))

    def test_prompt_and_history_privacy(self):
        self.trigger("prompt", "bass", "Discuss the mix")
        older = [Line("privateuser", "bass and coffee", 9900)]
        self.assertNotIn("Earlier", self.run_plan(preview=True, older=older).context)
        self.settings["history"] = 1
        result = self.run_plan(preview=True, older=older)
        self.assertEqual(result.kind, "prompt")
        self.assertIn("music", result.context)
        self.assertNotIn("coffee", result.context)
        self.assertNotIn("privateuser", result.context)
        self.assertNotIn("great bass", result.prompt)

    def test_safety_and_profiles(self):
        for text in ["!ask bass", "/help", "stop replying", "my password is abc",
                     "https://example.com", "bass " * 15]:
            self.assertIsNone(self.run_plan(text=text), text)
        for profile in ["rath", "alexis", "rusty", "steve", "rollers", "afterhours", "neutral", "custom"]:
            self.assertIsNotNone(self.run_plan(profile=profile, preview=True))


    def test_modes_staleness_and_relevance(self):
        self.settings.update(mode="quiet", min_users=3)
        self.assertIsNone(self.run_plan(preview=True))
        recent = [Line("a", "nice bass", 9998), Line("b", "great bass", 9999),
                  Line("c", "that mix is good", 10000)]
        self.assertIsNotNone(plan(self.db, scope="twitch:test", profile="rath",
                                  message_id="q", recent=recent, older=[], settings=self.settings,
                                  now=10000, preview=True))
        stale = [Line("a", "bass", 9000), Line("b", "bass", 9001), recent[-1]]
        self.assertIsNone(plan(self.db, scope="twitch:test", profile="rath",
                               message_id="s", recent=stale, older=[], settings=self.settings,
                               now=10000, preview=True))
        self.settings.update(mode="lively")
        burst = [Line("a", "PogChamp", 9998), Line("b", "PogChamp", 9999),
                 Line("c", "PogChamp", 10000)]
        self.assertIsNotNone(plan(self.db, scope="twitch:test", profile="rollers",
                                  message_id="b", recent=burst, older=[], settings=self.settings,
                                  now=10000, preview=True))

    def test_long_cooldown_and_sensitive(self):
        self.settings.update(cooldown=7200)
        self.assertIsNotNone(self.run_plan())
        self.assertIsNone(self.run_plan("2", now=14000))
        for text in ["what track is this", "hey everyone", "someone died", "song id"]:
            self.assertIsNone(self.run_plan("3", text=text, now=18000))

    def test_emotes_require_recognizable_tokens(self):
        self.settings.update(mode="lively", min_users=2)
        def check(texts):
            lines = [Line(str(i), text, 9998+i) for i, text in enumerate(texts)]
            return plan(self.db, scope="twitch:test", profile="rollers", message_id="b",
                        recent=lines, older=[], settings=self.settings, now=10000, preview=True)
        self.assertIsNone(check(["that was great", "nice work everyone", "see you later"]))
        self.assertIsNotNone(check(["PogChamp", "KEKW", "🔥"]))
        self.assertIsNotNone(check(["woiii woiii", "PogChamp", "🔥"]))
        self.assertIsNone(check(["woiii hello", "PogChamp", "🔥"]))

    def test_explicit_minimum_and_private_rooms(self):
        self.settings.update(mode="quiet", min_users=1)
        for scope in ["whatsapp:personal", "discord:dm123", "twitch:public"]:
            result = plan(self.db, scope=scope, profile="neutral", message_id="q",
                          recent=[Line("a", "Why is inflation rising?", 10000)],
                          older=[], settings=self.settings, now=10000, preview=True)
            self.assertIsNotNone(result, scope)
        self.settings.update(min_users=2)
        self.assertIsNone(plan(self.db, scope="whatsapp:personal", profile="neutral",
                               message_id="q", recent=[Line("a", "Why is inflation rising?", 10000)],
                               older=[], settings=self.settings, now=10000, preview=True))
        self.settings.pop("min_users")
        self.assertIsNone(plan(self.db, scope="twitch:public", profile="neutral",
                               message_id="q", recent=[Line("a", "Why is inflation rising?", 10000)],
                               older=[], settings=self.settings, now=10000, preview=True))

    def test_regional_cues_and_private_history(self):
        self.settings.update(mode="quiet", min_users=1, history=7)
        recent = [Line("private", "What about Lebanon's parliament?", 10000)]
        older = [Line("otherprivate", "Lebanon and coffee at my house", 9900)]
        result = plan(self.db, scope="discord:dm", profile="steve", message_id="r",
                      recent=recent, older=older, settings=self.settings, now=10000, preview=True)
        self.assertIsNotNone(result)
        self.assertIn("neutral", result.prompt)
        self.assertIn("regional politics", result.context)
        for private in ["otherprivate", "private", "coffee", "my house"]:
            self.assertNotIn(private, result.context)
        self.settings.update(history=0)
        without = plan(self.db, scope="discord:dm", profile="steve", message_id="r",
                       recent=recent, older=older, settings=self.settings, now=10000, preview=True)
        self.assertNotIn("Earlier room themes", without.context)

    def test_exact_contains_and_metacharacters(self):
        self.settings["mode"] = "off"
        self.trigger("exact", "a+b", "exact")
        self.trigger("contains", "[x]", "contains")
        self.assertIsNone(self.run_plan(text="aaab"))
        self.assertEqual(self.run_plan(text="a+b").reply, "exact")
        self.assertEqual(self.run_plan("2", text="test [x]").reply, "contains")


if __name__ == "__main__":
    unittest.main()
