import asyncio
from types import SimpleNamespace as NS

import pytest

import discord_transport as transport


def message(**changes):
    values = dict(author=NS(id=42, bot=False), channel=NS(id=123, name="general",
                  type=NS(value=0), is_nsfw=lambda: False), guild=NS(id=9),
                  id=456, content="hello <@99>", mentions=[NS(id=99)], type=NS(value=0),
                  webhook_id=None, reference=NS(resolved=NS(author=NS(id=99))))
    values.update(changes)
    return NS(**values)


def test_guild_event_and_reply():
    event = transport.message_event(message(), 99, {"123"})
    assert event == ("123", "42", "456", "hello", dict(direct=False, addressed=True,
                     reply_to_bot=True, adult_room=False, room_name="general"))


@pytest.mark.parametrize("changes", [
    {"author": NS(id=42, bot=True)}, {"webhook_id": 7}, {"type": NS(value=7)},
    {"content": ""}, {"system": True},
])
def test_reject_untrusted(changes):
    assert transport.message_event(message(**changes), 99, {"123"}) is None


def test_allowlist_and_ordinary_chat():
    assert transport.message_event(message(), 99, set()) is None
    event = transport.message_event(message(content="hello", mentions=[], reference=None), 99, {"123"})
    assert event[3] == "hello" and not event[4]["addressed"]
    assert not event[4]["reply_to_bot"]


def test_dm_opt_in_excludes_group_dm():
    channel = NS(id=123, type=NS(value=1))
    msg = message(guild=None, channel=channel)
    assert transport.message_event(msg, 99, {"123"}) is None
    assert transport.message_event(msg, 99, {"dm:42"})[0] == "dm:42"
    channel.type.value = 3
    assert transport.message_event(msg, 99, {"dm:42"}) is None


def test_chunk_delivery_and_failure():
    sent = []

    async def deliver(text, **kwargs):
        sent.append(text)

    asyncio.run(transport._send_chunks(deliver, "x" * 4000))
    assert list(map(len, sent)) == [1900, 1900, 200]
    with pytest.raises(ValueError):
        asyncio.run(transport._send_chunks(deliver, ""))


def test_registration_is_explicit_and_single_command(monkeypatch):
    calls = []

    async def request(*args):
        calls.append(args)
        return {"name": "rr"}

    monkeypatch.setattr(transport, "_request", request)
    assert asyncio.run(transport.register_rr("secret", "123")) == {"name": "rr"}
    assert calls[0][1:3] == ("POST", "/applications/123/commands")
    assert calls[0][3]["integration_types"] == [0, 1]
    with pytest.raises(ValueError):
        asyncio.run(transport.register_rr("secret", "../bad"))


def test_sdk_start_and_shutdown(monkeypatch):
    discord = pytest.importorskip("discord")
    seen = []

    async def start(client, token):
        seen.append((client.intents.message_content, client.intents.members))
        await client.on_ready()

    monkeypatch.setattr(discord.Client, "start", start)
    statuses = []
    asyncio.run(transport.run("test", None, statuses.append, lambda: set(), slash=True))
    assert seen == [(True, False)]
    assert statuses == ["Discord connected"]


def test_sdk_error_is_sanitized(monkeypatch):
    discord = pytest.importorskip("discord")

    async def start(client, token):
        raise ValueError("secret " + token)

    monkeypatch.setattr(discord.Client, "start", start)
    with pytest.raises(RuntimeError, match="Discord connection failed") as error:
        asyncio.run(transport.run("sensitive", None, lambda _: None, lambda: set()))
    assert "sensitive" not in str(error.value)
