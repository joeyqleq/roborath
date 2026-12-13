import sqlite3
import unittest
from unittest.mock import AsyncMock, patch

from dj_profiles import automatic_profile, profile_name
from track_id import AudioUnavailable, TRACK_REQUEST, TrackID, format_match, parse_match


class TrackIDTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.track = TrackID(self.db)
        self.addCleanup(self.db.close)

    def test_rolling_limit_survives_reconnect_and_rejects_replays(self):
        self.assertEqual(self.track.reserve("123", "one", 86400), "reserved")
        self.assertEqual(self.track.reserve("123", "one", 86401), "duplicate")
        self.assertEqual(TrackID(self.db).reserve("123", "two", 86402), "reserved")
        self.assertEqual(self.track.reserve("123", "three", 172799), "limited")
        self.assertEqual(self.track.reserve("123", "three", 172800), "reserved")
        self.assertEqual(self.track.reserve("456", "other", 172800), "reserved")

    def test_verified_owner_has_no_daily_cap(self):
        track = TrackID(self.db, owner_id="1414798445")
        for i in range(5):
            self.assertEqual(track.reserve("1414798445", f"owner-{i}", 86400 + i), "reserved")
        for i in range(2):
            self.assertEqual(track.reserve("123", f"viewer-{i}", 86400 + i), "reserved")
        self.assertEqual(track.reserve("123", "viewer-2", 86402), "limited")

    async def test_audio_failure_refunds_and_matching_audio_returns_release(self):
        with patch("track_id.sample_twitch", AsyncMock(side_effect=AudioUnavailable)):
            with self.assertRaises(AudioUnavailable):
                await self.track.identify("dj_room", "stream", "123", "one")
        match = parse_match({
            "subtitle": "Artist",
            "title": "Tune (VIP Mix)",
            "sections": [{"metadata": [
                {"title": "Label", "text": "Test Records"},
                {"title": "Released", "text": "2026"},
            ]}],
        })
        with patch("track_id.sample_twitch", AsyncMock(return_value=b"wav")),                 patch("track_id.recognize", AsyncMock(return_value=match)):
            result = await self.track.identify("dj_room", "stream", "123", "two")
        self.assertEqual(result, "Artist / Tune (VIP Mix) | 2026 | Test Records")
        self.assertEqual(self.db.execute("SELECT message_id FROM rr_track_requests").fetchall(), [("two",)])
        self.assertIn("No clean match", format_match(None))

    def test_exact_track_commands_and_music_profiles(self):
        for request in ("!rr track ID", "!rr trackid", "!rr what is this song?"):
            self.assertIsNotNone(TRACK_REQUEST.fullmatch(request))
        self.assertIsNone(TRACK_REQUEST.fullmatch("my track ID is"))
        self.assertIsNone(TRACK_REQUEST.fullmatch("track ID"))
        self.assertIsNone(TRACK_REQUEST.fullmatch("trackid"))
        self.assertIsNone(TRACK_REQUEST.fullmatch("RoboRath, what is this song?"))
        self.assertEqual(automatic_profile("dj", "home", {"title": "Drum & Bass"}), "rollers")
        self.assertEqual(automatic_profile("dj", "home", {"title": "Techno"}), "afterhours")
        self.assertEqual(automatic_profile("home", "home", {"title": "Techno"}), "rath")
        self.assertEqual(profile_name("house"), "afterhours")
