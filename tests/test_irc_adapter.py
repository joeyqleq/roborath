import asyncio
import os
import sys
import tempfile
from pathlib import Path

os.environ["TWITCH_IRC_NICK"] = "greenbot"
os.environ["TWITCH_CHANNEL_LOGIN"] = "examplechannel"
os.environ["ROBORATH_OWNER_TWITCH_USER_ID"] = "1414798445"
os.environ["ROBORATH_OWNER_ONLY_TEST_MODE"] = "false"
with tempfile.TemporaryDirectory() as tmp:
    os.environ["GT_TWITCH_DB"] = str(Path(tmp) / "twitch.sqlite3")
    import bridge as bridge_module
    old_db_path=bridge_module.DB_PATH
    bridge_module.DB_PATH=os.environ["GT_TWITCH_DB"]
    import irc_adapter as ia
    old_nick,old_channel,old_test,old_interval=ia.NICK,ia.CHANNEL,ia.OWNER_ONLY_TEST,ia.MIN_REPLY_INTERVAL
    ia.NICK,ia.CHANNEL,ia.OWNER_ONLY_TEST="greenbot","examplechannel",False
    ia.MIN_REPLY_INTERVAL=0
    from irc_adapter import IRCAdapter, parse_tags, parse_privmsg, sanitize_public_reply, address_owner
    from user_profiles import profile_prompt, public_profile_reference, SAEED_FIRST_GREETING, SAEED_RETURN_GREETING
    assert address_owner("The opposition leader won.") == "Arbab, The opposition leader won."
    assert address_owner("Captain, that's done.") == "Arbab, that's done."
    assert address_owner("That's done, Boss.") == "Arbab, That's done."
    assert "private" in profile_prompt("643178341")
    assert "as Martin" in profile_prompt("160430973")
    assert "Jonny or Darko" in profile_prompt("1051918800")
    assert sanitize_public_reply("one\ufffctwo") == "one two"
    assert profile_prompt("unknown") == ""
    assert "friendly regular" in public_profile_reference("do you know Saeed?")
    assert "private" not in public_profile_reference("who is Saeed?")
    assert "benchmarks" in public_profile_reference("Martin Crank")
    assert "benchmarks" in public_profile_reference("Martin_Crank")
    assert "fiction" in public_profile_reference("Juche Gang")
    assert "fiction" in public_profile_reference("juchegang")
    assert "house" in public_profile_reference("Thugbone")
    assert "house" in profile_prompt("1381176361")
    assert profile_prompt("86065753") == ""
    assert profile_prompt("205155634") == ""
    assert "fictional" in profile_prompt("1518967046")
    text=sanitize_public_reply("Hey @viewer! @viewer ready for Mario? #MK8DX 🏁 🎮", "viewer")
    assert "@viewer" not in text
    assert "#MK8DX" not in text and "🏁" not in text and "🎮" not in text
    assert sanitize_public_reply("You can't prove that.", "viewer").startswith("You can't")
    assert "What's on your mind" not in sanitize_public_reply(
        "Nothing much. What's on your mind?", "viewer")

    assert parse_tags("id=abc;display-name=Name\\sHere") == {"id":"abc","display-name":"Name Here"}
    raw = "@id=abc-123;user-id=1234;room-id=777;display-name=Viewer :viewer!viewer@viewer.tmi.twitch.tv PRIVMSG #examplechannel :!fact Is this correct?"
    channel, event = parse_privmsg(raw)
    assert channel == "examplechannel"
    assert event["message_id"] == "abc-123"
    assert event["chatter_user_id"] == "1234"
    assert event["room_id"] == "777"
    assert event["message"]["text"] == "!fact Is this correct?"
    assert parse_privmsg("PING :tmi.twitch.tv") is None
    class FakeSocket:
        def __init__(self): self.sent = []
        async def send(self, text): self.sent.append(text)
    async def _run_regression():
        bridge = IRCAdapter()
        bridge.ws = FakeSocket()
        bridge.bridge.access.change("1414798445","fixture-grant","1234","viewer","conversation",True)
        # The parent snippet no longer renders as a mini-thread by default.
        bridge.bridge.db.execute(
            "INSERT INTO chat_events(message_id,stream_id,twitch_user_id,twitch_login,created_utc,request_text) "
            "VALUES ('abc-123','stream','1234','viewer','2026-11-09T12:00:00Z','!ask hello')")
        bridge.bridge.db.execute(
            "UPDATE chat_events SET status='observed' WHERE message_id='abc-123'")
        bridge.bridge.db.commit()
        await bridge.reply("Evidence suggests the claim is false.", "abc-123")
        row=bridge.bridge.db.execute(
            "SELECT command,answer_text,status FROM chat_events WHERE message_id='abc-123'").fetchone()
        assert row[0]=='control' and row[2]=='answered' and 'false' in row[1]
        assert bridge.ws.sent[0].startswith("PRIVMSG #examplechannel :@viewer ")
        assert "@reply-parent-msg-id=" not in bridge.ws.sent[0]
        assert "false." in bridge.ws.sent[0]
        await bridge.reply("Hey @viewer, @viewer: Mario mode is off. #MK8DX 🏁", "abc-123")
        sent=bridge.ws.sent[-1]
        assert sent.count("@viewer")==1,sent
        assert "#MK8DX" not in sent and "🏁" not in sent
        for message_id, user_id, login in (
            ("saeed-first", "643178341", "saeedmsr"),
            ("saeed-second", "643178341", "saeedmsr"),
            ("saeed-unaddressed", "643178341", "saeedmsr"),
            ("owner-title", "1414798445", "joeyleq"),
        ):
            request = "hello everyone" if message_id == "saeed-unaddressed" else "!rr hello"
            bridge.bridge.db.execute(
                "INSERT INTO chat_events(message_id,stream_id,twitch_user_id,twitch_login,created_utc,request_text) "
                "VALUES (?,?,?,?,'2026-11-09T12:00:00Z',?)",
                (message_id, "stream", user_id, login, request))
        bridge.bridge.access.change("1414798445", "fixture-saeed-grant", "643178341",
                                     "saeedmsr", "conversation", True)
        bridge.bridge.db.commit()
        await bridge.reply("Good to see you.", "saeed-first")
        assert SAEED_FIRST_GREETING in bridge.ws.sent[-1]
        await bridge.reply("How's it going?", "saeed-second")
        assert SAEED_RETURN_GREETING in bridge.ws.sent[-1]
        assert SAEED_FIRST_GREETING not in bridge.ws.sent[-1]
        bridge.bridge._owner_admin_replies.add("saeed-unaddressed")
        await bridge.reply("A general channel notice.", "saeed-unaddressed")
        assert SAEED_FIRST_GREETING not in bridge.ws.sent[-1]
        assert SAEED_RETURN_GREETING not in bridge.ws.sent[-1]
        await bridge.reply("Boss, here's the answer.", "owner-title")
        assert "Arbab," in bridge.ws.sent[-1] and "Boss" not in bridge.ws.sent[-1]
        assert bridge.bridge.db.execute(
            "SELECT COUNT(*) FROM rr_profile_greetings WHERE twitch_user_id='643178341'").fetchone()[0] == 1
        bridge.room_id = ""
        assert (await bridge.stream_id()).startswith("uncertain-")
        await bridge.bridge.http.aclose()
        bridge.bridge.db.close()
    try:
        asyncio.run(_run_regression())
    finally:
        bridge_module.DB_PATH=old_db_path
        ia.NICK,ia.CHANNEL,ia.OWNER_ONLY_TEST,ia.MIN_REPLY_INTERVAL=old_nick,old_channel,old_test,old_interval
print("PASS: IRC tags, message parsing, chat replies, stream fallback")
