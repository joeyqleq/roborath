import unittest
from unittest.mock import AsyncMock

from artist import Artist, ArtistLookup, AudiomackCounters, similarity


class ArtistTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.lookup = ArtistLookup(None)
        self.scope = ("dj_room", "live-stream", "viewer")

    async def test_clear_multiword_match_uses_one_catalog_identity(self):
        self.lookup.candidates = AsyncMock(return_value=[
            Artist("MusicBrainz", "one", "Roni Size", "UK drum & bass producer", 1),
            Artist("Deezer", "two", "Roni Size", "fans", 1),
        ])
        self.lookup.summary = AsyncMock(return_value="Roni Size | 499 listed recordings")
        self.assertIn("499 listed recordings", await self.lookup.search("Roni Size", self.scope))
        self.lookup.summary.assert_awaited_once()

    async def test_colliding_names_wait_for_same_viewer_choice(self):
        band = Artist("MusicBrainz", "one", "Phoenix", "French indie band", 1)
        another = Artist("MusicBrainz", "two", "Phoenix", "Romanian rock band", 1)
        self.lookup.candidates = AsyncMock(return_value=[band, another])
        self.lookup.summary = AsyncMock()
        clarification = await self.lookup.search("Phoenix", self.scope)
        self.assertIn("French indie band", clarification)
        self.assertIn("Romanian rock band", clarification)
        self.lookup.summary.assert_not_awaited()
        self.assertEqual(self.lookup.selection(self.scope, "2", clarification), another)
        self.assertEqual(self.lookup.selection(self.scope, "!rr artist 1"), band)
        self.assertIsNone(self.lookup.selection(("elsewhere", "live-stream", "viewer"), "1", clarification))
        self.assertIsNone(self.lookup.selection(self.scope, "1", "unrelated text"))

    async def test_joeyq_spelling_has_verified_alias(self):
        self.lookup.joeyq_stats = AsyncMock(return_value="joeyq (Beirut techno DJ/producer)")
        self.assertIn("Beirut techno DJ", await self.lookup.search("Joey Q", self.scope))
        self.lookup.joeyq_stats.assert_awaited_once()

    def test_zero_spelling_and_public_counter_parser(self):
        self.assertEqual(similarity("Isol8", "Isol8"), 1)
        self.assertEqual(similarity("R0ni Size", "Roni Size"), .94)
        parser = AudiomackCounters()
        parser.feed('<h1 class="ArtistInfo-stat-label">Total Account Plays</h1>'
                    '<div class="ArtistInfo-stat-value">4.62K</div>')
        self.assertEqual(parser.values, {"Total Account Plays": "4.62K"})
