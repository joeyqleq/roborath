import sqlite3
from datetime import datetime, timedelta, timezone

from dashboard_archive import render_archive
from transcript import initialize


def setup_archive():
    db = sqlite3.connect(":memory:")
    initialize(db)
    db.execute("CREATE TABLE rr_channel_settings(channel TEXT, broadcaster_id TEXT)")
    db.executemany("INSERT INTO rr_channel_settings VALUES(?,?)", [("alpha", "1"), ("beta", "2")])
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    old = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat(timespec="microseconds")
    db.executemany(
        "INSERT INTO transcript_sessions(stream_id,first_observed_utc,last_observed_utc,broadcaster_id) VALUES(?,?,?,?)",
        [("s1", now, now, "1"), ("s2", now, now, "2"), ("old", old, old, "1")],
    )
    def message(mid, stream, uid, login, body, created=now, deleted=None, reply=""):
        db.execute("""INSERT INTO transcript_messages
            (message_id,stream_id,twitch_user_id,login,text,created_utc,received_utc,deleted_utc,reply_login)
            VALUES(?,?,?,?,?,?,?,?,?)""", (mid, stream, uid, login, body, created, created, deleted, reply))
    message("1", "s1", "u", "alice", "<hello> 100%")
    message("2", "s2", "v", "bob", "other room")
    message("3", "s1", "x", "hidden", "optout secret")
    message("4", "s1", "y", "deleted", "deleted secret", deleted=now)
    message("5", "s1", "z", "old", "expired secret", created=old)
    db.execute("INSERT INTO transcript_optouts VALUES(?,?)", ("x", now))
    db.execute("INSERT INTO transcript_gaps(stream_id,start_utc,reason) VALUES(?,?,?)", ("s1", now, "<offline>"))
    return db, message


def test_scoping_search_escaping_and_coverage():
    db, _ = setup_archive()
    html = render_archive(db, "<csrf>", {"scope": ["twitch:alpha"], "stream": ["s2"], "query": ["100%"]})
    assert "alice: &lt;hello&gt; 100%" in html
    assert "&lt;offline&gt;" in html and "&lt;csrf&gt;" in html
    assert "other room" not in html and "secret" not in html
    assert "1 messages" in html
    assert "Full-stream coverage is unknown" in html
    other = render_archive(db, "csrf", {"scope": ["twitch:beta"], "stream": ["s2"]})
    assert "bob: other room" in other and "100%" not in other


def test_pagination_and_activity():
    db, message = setup_archive()
    for i in range(205):
        message("extra" + str(i), "s1", "u", "alice", "entry " + str(i), reply="bob")
    html = render_archive(db, "csrf", {"scope": ["twitch:alpha"], "stream": ["s1"], "page": ["2"]})
    assert "Page 2 of 2" in html and "Previous" in html
    assert "<td>206</td>" in html and "<td>205</td>" in html
    html = render_archive(db, "csrf", {"scope": ["twitch:alpha"], "stream": ["s1"],
                                       "jump": ["1"], "target_page": ["999999999999999999999"]})
    assert "Page 2 of 2" in html


def test_empty_and_invalid_room():
    db, _ = setup_archive()
    assert "alice:" in render_archive(db, "csrf", {"scope": ["twitch:unknown"]})
    db.execute("DELETE FROM rr_channel_settings")
    assert "No configured Twitch rooms" in render_archive(db, "csrf", {})
