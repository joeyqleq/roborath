"""Synthetic release checks for production routing and mutable runtime controls."""
import asyncio
import json
import sqlite3
import time
from types import SimpleNamespace

import httpx
import pytest

from operator_settings import ensure_profiles, route, QWEN, BUILTINS
from router import Router, Ledger
from room_runtime import add_market, locked
from access_control import TestAccess as Access, OWNER_TWITCH_ID


@pytest.mark.parametrize("profile", BUILTINS)
def test_all_profile_qwen_never_falls_back(tmp_path, profile):
    db = sqlite3.connect(":memory:")
    ensure_profiles(db)
    calls = []
    def handler(request):
        calls.append((request.url.host, json.loads(request.content)["model"]))
        return httpx.Response(503, json={"error": "unavailable"})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            router = Router({
                "LUCE_ENABLED": "true", "LUCE_API_KEY": "synthetic",
                "NEBIUS_BASE_URL": "https://example.invalid/v1",
                "NEBIUS_API_KEY": "synthetic", "ROBORATH_ROTATE_CHAT_MODELS": "true",
            }, Ledger(str(tmp_path / "ledger.sqlite")), http)
            router.control_db = db
            with pytest.raises(RuntimeError):
                await router.complete("Hello there", voice_profile=profile, quality="strong")
    asyncio.run(run())
    assert calls == [("api.lucerouter.com", QWEN)]
    db.close()


def test_market_context_scoped_and_switchable():
    db = sqlite3.connect(":memory:")
    ensure_profiles(db)
    Access(db, OWNER_TWITCH_ID)
    calls = []
    async def context():
        calls.append(1)
        return "Oil rose 1% today."
    bridge = SimpleNamespace(db=db, market=SimpleNamespace(context=context))
    async def run():
        reply = "The situation in Lebanon remains uncertain."
        assert await add_market(bridge, reply, "Lebanon news", "rollers") == reply
        with db:
            db.execute("INSERT OR REPLACE INTO rr_settings VALUES('market_context','0')")
        assert await add_market(bridge, reply, "Lebanon news", "rath") == reply
        assert not calls
        with db:
            db.execute("INSERT OR REPLACE INTO rr_settings VALUES('market_context','1')")
        result = await add_market(bridge, reply, "Lebanon news", "rath")
        assert "Oil rose" in result
        assert len(calls) == 1
    asyncio.run(run())
    db.close()


def test_power_and_mute_are_immediate():
    db = sqlite3.connect(":memory:")
    ensure_profiles(db)
    access = Access(db, OWNER_TWITCH_ID)
    assert not locked(db)
    assert not access.set_power("456", "bad", True)
    assert access.set_power(OWNER_TWITCH_ID, "off", True)
    assert locked(db)
    assert access.set_power(OWNER_TWITCH_ID, "on", False)
    assert not locked(db)
    assert access.set_mute(OWNER_TWITCH_ID, "mute", True)
    assert locked(db)
    assert access.set_mute(OWNER_TWITCH_ID, "resume", False)
    assert not locked(db)
    db.close()


def test_dashboard_move_requires_irc_confirmation():
    from irc_adapter import IRCAdapter
    async def run():
        db = sqlite3.connect(":memory:")
        ensure_profiles(db)
        access = Access(db, OWNER_TWITCH_ID, "456")
        db.execute("CREATE TABLE rr_identity_names(user_id TEXT PRIMARY KEY,login TEXT NOT NULL)")
        adapter = IRCAdapter.__new__(IRCAdapter)
        adapter.bridge = SimpleNamespace(db=db, access=access, transcript=SimpleNamespace(is_opted_out=lambda uid: False), live_stream={"id":"old"}, live_verified_until=100)
        adapter.channel, adapter.home_channel, adapter.room_id = "oldroom", "oldroom", "456"
        adapter.home_broadcaster = "456"
        adapter.pending_join = adapter.move_timeout = adapter._move_job = None
        adapter._chat_tasks = set()
        adapter._stream_lock, adapter.send_lock = asyncio.Lock(), asyncio.Lock()
        adapter.profile_overrides = {}
        adapter.crowd = SimpleNamespace(messages=[])
        adapter.publish_status = lambda: None
        sent = []
        async def send(line):
            sent.append(line)
        async def lookup(login):
            return "789", login
        adapter.ws = SimpleNamespace(send=send)
        adapter.lookup_login = lookup
        with db:
            db.execute("INSERT INTO rr_operations(kind,target,amount,status,created,updated,detail) VALUES('move','newroom',0,'queued',?,?, '')",(time.time(),time.time()))
        await adapter.process_operation()
        assert adapter.channel == "oldroom"
        assert sent == ["JOIN #newroom\r\n"]
        await adapter._complete_join("newroom", "999")
        assert adapter.channel == "oldroom"
        await adapter._complete_join("newroom", "789")
        assert adapter.channel == "newroom"
        assert adapter.bridge.live_stream is None
        assert access.invokes.broadcaster_id == ""
        assert sent[-1] == "PART #oldroom\r\n"
        assert db.execute("SELECT status FROM rr_operations").fetchone()[0] == "done"
        async def stream():
            return "stream-new"
        async def resolve_viewer(login):
            return "987", login
        adapter.stream_id = stream
        adapter.lookup_login = resolve_viewer
        with db:
            db.execute("INSERT INTO rr_operations(kind,target,amount,status,created,updated,detail) VALUES('grant','viewername',5,'queued',?,?, '')",(time.time(),time.time()))
        await adapter.process_operation()
        assert db.execute("SELECT status,detail FROM rr_operations ORDER BY id DESC LIMIT 1").fetchone() == ("done", "Applied to stream-new"), db.execute("SELECT detail FROM rr_operations ORDER BY id DESC LIMIT 1").fetchone()
        assert access.invokes.limit("987", "stream-new") is not None
        db.close()
    asyncio.run(run())
