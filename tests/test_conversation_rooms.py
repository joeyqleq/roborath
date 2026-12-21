"""Offline integration coverage for room conversations and Twitch planning."""
import asyncio
from datetime import datetime, timezone
import sqlite3
import time
from types import SimpleNamespace as NS

import pytest

import operator_settings as settings
import room_runtime as runtime
import transcript
from invokes import InvokeStore


class Router:
    def __init__(self):
        self.calls = []

    async def complete(self, prompt, **kwargs):
        self.calls.append((prompt, kwargs))
        return NS(text="A concise response.")


class Http:
    def __getattr__(self, name):
        raise AssertionError("Unexpected HTTP access: " + name)


@pytest.fixture
def bridge(tmp_path):
    db = sqlite3.connect(tmp_path / "rooms.sqlite")
    settings.ensure_profiles(db)
    db.execute("CREATE TABLE rr_runtime_flags(key TEXT PRIMARY KEY,value TEXT,updated REAL)")
    transcript.initialize(db)
    InvokeStore(db)
    b = NS(db=db, router=Router(), http=Http(), sent=[])
    for platform in ("discord", "whatsapp"):
        settings.put(db, "enabled:" + platform, 1)
    db.commit()
    yield b
    db.close()


def room(b, scope, **changes):
    config = settings.default_room(scope, "neutral")
    config.update(enabled=1, **changes)
    b.db.execute("""INSERT OR REPLACE INTO rr_rooms VALUES(
        :scope,:label,:profile,:enabled,:mode,:cooldown,:hourly,:min_users,:history,:adult)""", config)
    b.db.commit()


def receive(b, c, platform, rid, sender, mid, text, **kwargs):
    async def send(answer):
        b.sent.append((platform, rid, sender, answer))
    asyncio.run(c.receive(platform, rid, sender, mid, text, send, **kwargs))


def test_unaddressed_chatter_does_not_call_model_and_remains_scoped(bridge):
    b = bridge
    room(b, "discord:123456789012345", mode="off")
    c = runtime.Conversation(b)
    for i in range(130):
        receive(b, c, "discord", "123456789012345", str(i % 3), str(i), "Coffee is good")
    assert not b.sent
    assert not b.router.calls
    assert b.db.execute("SELECT count(*) FROM rr_external_messages").fetchone()[0] == 130


def test_scoped_history_and_distinct_platforms(bridge):
    b = bridge
    scopes = ["discord:123456789012345", "discord:dm:123456789012346", "whatsapp:personal"]
    for scope in scopes:
        room(b, scope, mode="off")
    c = runtime.Conversation(b)
    for i, scope in enumerate(scopes):
        platform, rid = scope.split(":", 1)
        receive(b, c, platform, rid, "same", "first", "!rr Explain pattern " + str(i))
    for i, scope in enumerate(scopes):
        platform, rid = scope.split(":", 1)
        receive(b, c, platform, rid, "same", "second", "!rr Explain another pattern")
        context = b.router.calls[-1][1]["conversation_context"]
        assert "pattern " + str(i) in context
        assert all("pattern " + str(j) not in context for j in range(3) if j != i)
    receive(b, c, "discord", "123456789012345", "other", "third", "!rr Explain another pattern")
    assert not b.router.calls[-1][1]["conversation_context"]


def test_optout_replay_and_optin(bridge):
    b = bridge
    room(b, "discord:123456789012345", mode="off")
    c = runtime.Conversation(b)
    args = (b, c, "discord", "123456789012345", "viewer")
    receive(*args, "a", "!rr Explain patterns")
    receive(*args, "a", "!rr Explain patterns")
    assert len(b.sent) == 1
    receive(*args, "b", "!rr optout")
    assert b.db.execute("SELECT count(*) FROM rr_external_messages").fetchone()[0] == 0
    receive(*args, "c", "!rr Explain patterns")
    assert len(b.sent) == 2
    receive(*args, "d", "!rr optin")
    receive(*args, "d", "!rr optin")
    receive(*args, "e", "!rr Explain patterns")
    assert len(b.sent) == 4
    assert len(b.router.calls) == 2


@pytest.mark.parametrize("flag", ["muted", "powered_off"])
def test_power_and_mute_block_direct_and_ambient(bridge, flag):
    b = bridge
    room(b, "discord:123456789012345", mode="lively", min_users=1)
    b.db.execute("INSERT INTO rr_runtime_flags VALUES(?, '1', 0)", (flag,))
    c = runtime.Conversation(b)
    receive(b, c, "discord", "123456789012345", "a", "1", "!rr Explain music")
    receive(b, c, "discord", "123456789012345", "a", "2", "The music is good")
    assert not b.sent and not b.router.calls


def test_feature_switch_and_cooldown(bridge):
    b = bridge
    scope = "discord:123456789012345"
    room(b, scope, mode="lively", min_users=1, cooldown=60)
    c = runtime.Conversation(b)
    b.db.execute("INSERT INTO rr_runtime_flags VALUES('feature:interjections','0',0)")
    receive(b, c, "discord", scope[8:], "a", "1", "The music is good")
    assert not b.sent
    b.db.execute("UPDATE rr_runtime_flags SET value='1' WHERE key='feature:interjections'")
    receive(b, c, "discord", scope[8:], "a", "2", "The music is good")
    receive(b, c, "discord", scope[8:], "b", "3", "The music is loud")
    assert len(b.sent) == 1
    assert len(b.router.calls) == 1


def test_prompt_trigger_treats_chat_as_data(bridge):
    b = bridge
    scope = "discord:123456789012345"
    room(b, scope, mode="off")
    b.db.execute("INSERT INTO rr_triggers(scope,phrase,kind,response,cooldown,enabled) VALUES(?,?,?,?,?,1)",
                 (scope, "bass", "prompt", "Discuss the bass line.", 60))
    c = runtime.Conversation(b)
    receive(b, c, "discord", scope[8:], "a", "1", "bass sounds great")
    assert len(b.sent) == 1
    prompt, kwargs = b.router.calls[0]
    assert "Discuss the bass line." in prompt
    assert "bass sounds great" in kwargs["conversation_context"]
    receive(b, c, "discord", scope[8:], "a", "2", "bass sounds great")
    assert len(b.sent) == 1


def test_private_requests_and_adult_consent_are_restricted(bridge):
    b = bridge
    room(b, "whatsapp:personal", profile="alexis", mode="off")
    c = runtime.Conversation(b)
    receive(b, c, "whatsapp", "personal", "a", "1", "!rr adult on", direct=True)
    receive(b, c, "whatsapp", "personal", "a", "2", "!rr show chat logs", direct=True)
    assert "unavailable" in b.sent[0][-1].lower()
    assert "reserved" in b.sent[1][-1].lower()
    assert not b.router.calls
    assert not b.db.execute("SELECT 1 FROM rr_external_privacy WHERE flag='adult'").fetchone()


def test_stats_and_market_switch(bridge):
    b = bridge
    room(b, "whatsapp:personal", mode="off")
    c = runtime.Conversation(b)
    receive(b, c, "whatsapp", "personal", "a", "1", "!rr my stats", direct=True)
    assert "1 messages" in b.sent[-1][-1]
    b.db.execute("INSERT INTO rr_runtime_flags VALUES('feature:market','0',0)")
    receive(b, c, "whatsapp", "personal", "a", "2", "!rr market 5", direct=True)
    assert "off" in b.sent[-1][-1].lower()


def test_twitch_planning_excludes_commands_and_optouts(bridge):
    b = bridge
    settings.put(b.db, "twitch_access", "public")
    scope = "twitch:example"
    room(b, scope, profile="neutral", mode="lively", min_users=1)
    b.live_stream = {"id": "stream"}
    b.live_verified_until = time.monotonic() + 60
    b.access = NS(invokes=NS(access=lambda user: True))
    b.transcript = NS(is_opted_out=lambda user: False)
    adapter = NS(bridge=b, ws=True, channel="example", room_id="room",
                 voice_profile=lambda: "neutral", pending_join=False)
    stamp = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    b.db.execute("INSERT INTO transcript_sessions(stream_id,first_observed_utc,last_observed_utc,broadcaster_id) VALUES(?,?,?,?)",
                 ("stream", stamp, stamp, "room"))
    def payload(mid, text):
        b.db.execute("INSERT INTO transcript_messages(stream_id,message_id,twitch_user_id,login,created_utc,received_utc,text) VALUES(?,?,?,?,?,?,?)",
                     ("stream", mid, "a", "viewer", stamp, stamp, text))
        return dict(chatter_user_id="a", chatter_user_login="viewer", message_id=mid, message={"text": text})
    assert runtime.plan_twitch(adapter, payload("1", "!rr hello"), "stream") is None
    p = payload("2", "The music sounds great")
    b.db.execute("INSERT INTO transcript_optouts VALUES(?,?)", ("a", stamp))
    assert runtime.plan_twitch(adapter, p, "stream") is None
    b.db.execute("DELETE FROM transcript_optouts")
    result = runtime.plan_twitch(adapter, p, "stream")
    assert result is not None
    result.close()
    assert runtime.plan_twitch(adapter, p, "stream") is None


def test_mixed_turns_followups_and_direct_mode(bridge):
    b = bridge
    scope = "discord:123456789012345"
    room(b, scope, mode="off")
    c = runtime.Conversation(b)
    rid = scope[8:]
    receive(b, c, "discord", rid, "a", "1", "A quiet observation")
    receive(b, c, "discord", rid, "a", "2", "Explain the pattern", addressed=True)
    receive(b, c, "discord", rid, "a", "3", "Could you expand?", reply_to_bot=True)
    assert len(b.sent) == 2
    context = b.router.calls[-1][1]["conversation_context"]
    assert "Explain the pattern" in context
    assert "A quiet observation" not in context
    b.db.execute("INSERT INTO rr_runtime_flags VALUES('feature:followups','0',0)")
    receive(b, c, "discord", rid, "a", "4", "Could you expand?", reply_to_bot=True)
    assert len(b.sent) == 2
    room(b, "whatsapp:personal", mode="off")
    settings.put(b.db, "direct_mode:whatsapp", "mentions")
    receive(b, c, "whatsapp", "personal", "a", "5", "A private observation", direct=True)
    assert len(b.sent) == 2
    receive(b, c, "whatsapp", "personal", "a", "6", "!rr Explain the pattern", direct=True)
    assert len(b.sent) == 3


def test_whatsapp_linked_identity_isolation(bridge):
    b = bridge
    room(b, "whatsapp:personal", mode="off")
    c = runtime.Conversation(b)
    settings.put(b.db, "identity:whatsapp", "first")
    receive(b, c, "whatsapp", "personal", "a", "1", "!rr Explain alpha", direct=True)
    settings.put(b.db, "identity:whatsapp", "second")
    receive(b, c, "whatsapp", "personal", "a", "1", "!rr Explain beta", direct=True)
    assert len(b.sent) == 2
    assert "alpha" not in b.router.calls[-1][1]["conversation_context"]


def test_restricted_discord_consent_and_revocation(bridge):
    b = bridge
    scope = "discord:123456789012345"
    room(b, scope, profile="alexis", mode="off", adult=1)
    settings.put(b.db, "discord_restricted", "1")
    c = runtime.Conversation(b)
    rid = scope[8:]
    receive(b, c, "discord", rid, "a", "1", "!rr adult on", adult_room=False)
    assert "unavailable" in b.sent[-1][-1].lower()
    receive(b, c, "discord", rid, "a", "2", "!rr adult on", adult_room=True)
    assert "on" in b.sent[-1][-1].lower()
    receive(b, c, "discord", rid, "a", "3", "!rr Explain a dance", adult_room=True)
    assert b.router.calls[-1][1]["adult"] is True
    receive(b, c, "discord", rid, "b", "4", "!rr Explain a dance", adult_room=True)
    assert b.router.calls[-1][1]["adult"] is False
    receive(b, c, "discord", rid, "a", "5", "!rr adult off", adult_room=True)
    receive(b, c, "discord", rid, "a", "6", "!rr Explain a dance", adult_room=True)
    assert b.router.calls[-1][1]["adult"] is False
    assert not b.db.execute("SELECT 1 FROM rr_external_privacy WHERE flag='adult'").fetchone()


def test_regional_market_context_respects_profile_and_switch(bridge):
    b = bridge

    class Market:
        async def context(self):
            return "Dated observation"

    b.market = Market()
    answer = asyncio.run(runtime.add_market(b, "A factual answer.", "Explain Lebanon politics", "rath"))
    assert answer == "A factual answer. | Dated observation"
    assert asyncio.run(runtime.add_market(b, "A factual answer.", "Explain Lebanon politics", "neutral")) == "A factual answer."
    b.db.execute("INSERT INTO rr_runtime_flags VALUES('feature:market','0',0)")
    assert asyncio.run(runtime.add_market(b, "A factual answer.", "Explain Lebanon politics", "rath")) == "A factual answer."
