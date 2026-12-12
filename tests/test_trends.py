import unittest
from datetime import date

import httpx
import trends


class TrendsTests(unittest.TestCase):
    def test_only_explicit_interest_questions_route(self):
        self.assertTrue(trends.is_trends_question("Has my username been searched in Israel?"))
        self.assertTrue(trends.is_trends_question('Was "Joey Leque" searched for in Israel?'))
        self.assertFalse(trends.is_trends_question("Is my Twitch username available?"))
        self.assertFalse(trends.is_trends_question("Tell me the latest Israel news"))

    def test_self_handle_defaults_and_country_and_period_overrides(self):
        today = date(2026, 12, 12)
        request = trends.parse_request(
            "Has my username been searched for in Israel during the last 60 days?", "joeyleq", today)
        self.assertEqual((request.term, request.geo, request.start, request.end),
                         ("joeyleq", "IL", date(2026, 10, 14), today))
        request = trends.parse_request(
            'Was "Martin Crank" searched in Finland for the last 30 days?', "other", today)
        self.assertEqual((request.term, request.geo, request.start),
                         ("Martin Crank", "FI", date(2026, 11, 13)))
        request = trends.parse_request("Is @alice searched for in Canada?", "joeyleq", today)
        self.assertEqual((request.term, request.geo), ("@alice", "CA"))
        self.assertIsNone(trends.parse_request("is my username searched in Atlantis?", "joey", today))

    def test_reportable_no_signal_and_unavailable_are_distinct(self):
        self.assertTrue(trends._reportable_signal({"interest_over_time": {
            "timeline_data": [{"values": [{"extracted_value": 4}]}]}}))
        self.assertFalse(trends._reportable_signal({"interest_over_time": {
            "timeline_data": [{"values": [{"extracted_value": 0}]}]}}))
        self.assertIsNone(trends._reportable_signal({"interest_over_time": {"timeline_data": []}}))

    def test_missing_key_does_not_call_provider(self):
        class Client:
            async def get(self, *args, **kwargs):
                raise AssertionError("no key means no request")
        req = trends.parse_request("has my name been searched in Israel?", "joey", date(2026, 1, 1))
        self.assertIn("isn't connected", awaitable_result(trends.lookup_trends(req, Client(), api_key="")))


def awaitable_result(awaitable):
    import asyncio
    return asyncio.run(awaitable)


class TrendsAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_single_query_uses_google_trends_and_never_exposes_key(self):
        req = trends.parse_request('Was "joeyleq" searched for in Israel in the last 2 days?',
                                   "someoneelse", date(2026, 12, 12))
        calls = []

        class Response:
            status_code = 200
            def raise_for_status(self): pass
            def json(self):
                return {"search_metadata": {"status": "Success"},
                        "interest_over_time": {"timeline_data": [
                            {"values": [{"extracted_value": 16}]},
                            {"values": [{"extracted_value": 0}]},
                        ]}}

        class Client:
            async def get(self, url, params, timeout):
                calls.append((url, params, timeout))
                return Response()

        answer = await trends.lookup_trends(req, Client(), "test-secret")
        self.assertTrue(answer.startswith("Yes:"))
        self.assertIn("relative index", answer)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "https://serpapi.com/search.json")
        self.assertEqual(calls[0][1]["engine"], "google_trends")
        self.assertEqual(calls[0][1]["geo"], "IL")
        self.assertEqual(calls[0][1]["date"], "2026-12-11 2026-12-12")
        self.assertEqual(calls[0][1]["api_key"], "test-secret")

    async def test_provider_failure_is_unavailable(self):
        req = trends.parse_request("is my name searched for in Israel?", "joey", date(2026, 1, 1))
        class Client:
            async def get(self, *args, **kwargs):
                raise httpx.ConnectError("private")
        self.assertIn("unavailable", await trends.lookup_trends(req, Client(), "test"))
