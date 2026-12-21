import sqlite3
from datetime import datetime, timedelta, timezone

from access_control import TestAccess
from invokes import InvokeStore
from notifications import Notifications
from operator_settings import ensure_profiles, put
from policy import OWNER_TWITCH_ID
from track_id import TrackID


def database():
    db = sqlite3.connect(":memory:")
    ensure_profiles(db)
    db.commit()
    return db


def setting(db, key, value):
    with db:
        put(db, key, value)


def test_twitch_mode_overrides_grants_and_environment(monkeypatch):
    monkeypatch.setenv("ROBORATH_PUBLIC_ACCESS_ENABLED", "true")
    monkeypatch.setenv("ROBORATH_DEFAULT_VIEWER_INVOKES", "5")
    db = database()
    access = TestAccess(db, OWNER_TWITCH_ID, "123")
    assert access.can_receive("456", "!ask hello")
    setting(db, "twitch_access", "owner")
    assert access.can_receive(OWNER_TWITCH_ID, "!ask hello")
    assert not access.can_receive("123", "!ask hello")
    assert not access.allowed("456", "conversation")
    setting(db, "twitch_access", "public")
    setting(db, "viewer_limit", 2)
    assert access.can_receive("456", "!ask hello")
    assert access.invokes.reserve("456", "a", "s")
    assert access.invokes.reserve("456", "b", "s")
    assert not access.invokes.reserve("456", "c", "s")
    assert access.invokes.reserve("123", "d", "s")
    access.invokes.apply(OWNER_TWITCH_ID, "deny", ["456"], "deny", stream_id="s")
    assert not access.can_receive("456", "!ask hello")


def test_legacy_default_and_global_off(monkeypatch):
    monkeypatch.delenv("ROBORATH_DEFAULT_VIEWER_INVOKES", raising=False)
    monkeypatch.delenv("ROBORATH_PUBLIC_ACCESS_ENABLED", raising=False)
    db = database()
    access = TestAccess(db, OWNER_TWITCH_ID, "123")
    assert access.invokes.default_limit() == 0
    setting(db, "viewer_limit", 7)
    assert access.invokes.default_limit() == 0
    monkeypatch.setenv("ROBORATH_DEFAULT_VIEWER_INVOKES", "5")
    assert access.invokes.default_limit() == 7
    setting(db, "twitch_access", "public")
    access.invokes.apply(OWNER_TWITCH_ID, "off", ["*"], "global_off", stream_id="s")
    assert not access.can_receive("456", "!ask hello")
    assert not access.can_receive("123", "!ask hello")
    assert access.can_receive(OWNER_TWITCH_ID, "!ask hello")


def test_track_limit_hot_reload_and_owner():
    db = database()
    track = TrackID(db, owner_id=OWNER_TWITCH_ID)
    setting(db, "track_limit", 1)
    assert track.reserve("456", "a", 100) == "reserved"
    assert track.reserve("456", "b", 101) == "limited"
    setting(db, "track_limit", 2)
    assert track.reserve("456", "b", 101) == "reserved"
    assert track.reserve(OWNER_TWITCH_ID, "c", 101) == "reserved"
    assert track.reserve(OWNER_TWITCH_ID, "d", 101) == "reserved"
    assert track.reserve("456", "e", 86501) == "reserved"


def test_promotion_interval_hot_reload():
    db = database()
    notifications = Notifications(db)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    notifications.start_stream("s", start)
    assert notifications.follow_tick("s", start + timedelta(minutes=19), live=True) is None
    setting(db, "promotion_interval", 10)
    assert notifications.follow_tick("s", start + timedelta(minutes=10), live=True)
    assert notifications.follow_tick("s", start + timedelta(minutes=11), live=True) is None
