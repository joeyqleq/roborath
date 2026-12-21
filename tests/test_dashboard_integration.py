"""Dashboard controls against an isolated, populated SQLite database."""
import sqlite3
from datetime import datetime, timezone

import pytest

import dashboard
import dashboard_actions as actions
from operator_settings import get, read_secret, secret_path
from transcript import initialize


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBORATH_CREDENTIAL_DIR", str(tmp_path / "credentials"))
    db = sqlite3.connect(tmp_path / "test.sqlite3")
    actions.setup(db)
    initialize(db)
    db.execute("INSERT INTO rr_channel_settings VALUES('alpha','123','neutral',1)")
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    db.execute("INSERT INTO transcript_sessions(stream_id,first_observed_utc,last_observed_utc,broadcaster_id) VALUES(?,?,?,?)", ("stream1", now, now, "123"))
    db.execute("INSERT INTO transcript_messages(message_id,stream_id,twitch_user_id,login,text,created_utc,received_utc) VALUES(?,?,?,?,?,?,?)", ("m1", "stream1", "456", "alice", "<private test>", now, now))
    db.commit()
    yield db
    db.close()


def submit(db, action, **fields):
    return actions.update(db, {k: [str(v)] for k, v in dict(action=action, **fields).items()})


def test_render_all_tabs_and_archive(store):
    submit(store, "room_add", platform="twitch", room_id="alpha")
    for tab in dashboard.TABS:
        page = dashboard.render(store, "test-csrf", {"tab": [tab], "scope": ["twitch:alpha"]})
        assert "<html" in page and "test-csrf" in page
    page = dashboard.render(store, "test-csrf", {"tab": ["archive"], "scope": ["twitch:alpha"]})
    assert "&lt;private test&gt;" in page
    assert "<private test>" not in page


def test_profile_room_trigger_crud(store):
    submit(store, "style", name="customvoice", new=1, value="Speak plainly", route="qwen")
    submit(store, "room_add", platform="twitch", room_id="alpha")
    room = dict(scope="twitch:alpha", voice="customvoice", label="Alpha", enabled=1,
                mode="balanced", cooldown=300, hourly=4, min_users=2, history=3)
    submit(store, "room", **room)
    assert store.execute("SELECT profile,hourly FROM rr_rooms WHERE scope=?", ("twitch:alpha",)).fetchone() == ("customvoice", 4)
    with pytest.raises(ValueError):
        submit(store, "delete_voice", name="customvoice")
    rule = dict(scope="twitch:alpha", kind="word", phrase="hello", response="Hello there", cooldown=60, enabled=1)
    submit(store, "trigger", **rule)
    ident = store.execute("SELECT id FROM rr_triggers").fetchone()[0]
    submit(store, "trigger", id=ident, **{**rule, "response": "Greetings"})
    submit(store, "toggle_trigger", scope="twitch:alpha", id=ident)
    assert store.execute("SELECT response,enabled FROM rr_triggers").fetchone() == ("Greetings", 0)
    submit(store, "delete_trigger", scope="twitch:alpha", id=ident)
    with pytest.raises(ValueError):
        submit(store, "room_delete", scope="twitch:alpha")
    submit(store, "room_add", platform="twitch", room_id="beta")
    submit(store, "room_delete", scope="twitch:beta")
    submit(store, "room", **{**room, "voice": "neutral"})
    assert actions.configured_voice(store, "twitch:alpha") == "neutral"
    submit(store, "delete_voice", name="customvoice")
    assert not store.execute("SELECT 1 FROM rr_triggers").fetchone()
    assert not store.execute("SELECT 1 FROM rr_custom_profiles").fetchone()


def test_limits_power_gate_and_rollback(store):
    submit(store, "limits", viewer_limit=10, user_wait=15)
    assert get(store, "viewer_limit") == "10"
    with pytest.raises(ValueError):
        submit(store, "limits", viewer_limit=12, user_wait=0)
    assert get(store, "viewer_limit") == "10"
    submit(store, "power", value=0)
    access = actions.setup(store)
    assert access.powered_off()
    submit(store, "power", value=1)
    assert not access.powered_off()
    submit(store, "gate", value=0)
    assert not store.execute("SELECT enabled FROM rr_invoke_global").fetchone()[0]
    submit(store, "gate", value=1)
    assert store.execute("SELECT enabled FROM rr_invoke_global").fetchone()[0]


def test_connector_secrets_and_disconnect(store):
    token = "fake-test-credential-123456789"
    with pytest.raises(ValueError):
        submit(store, "connection", platform="discord", enabled=1)
    submit(store, "connection", platform="discord", token=token, enabled=1, direct="invoked")
    assert read_secret("discord") == token
    assert secret_path("discord").stat().st_mode & 0o077 == 0
    page = dashboard.render(store, "csrf", {"tab": ["connections"]})
    assert token not in page
    assert token not in str(store.execute("SELECT * FROM rr_control_log").fetchall())
    with pytest.raises(ValueError):
        submit(store, "disconnect", platform="discord")
    submit(store, "disconnect", platform="discord", confirm=1)
    assert not secret_path("discord").exists()
    assert get(store, "enabled:discord") == "0"


def test_archive_privacy_and_persisted_settings(store):
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    store.execute("INSERT INTO transcript_optouts VALUES(?,?)", ("789", now))
    store.execute("INSERT INTO transcript_messages(message_id,stream_id,twitch_user_id,login,text,created_utc,received_utc) VALUES(?,?,?,?,?,?,?)",
                  ("m2", "stream1", "789", "hidden", "opted-out secret", now, now))
    store.commit()
    page = dashboard.render(store, "csrf", {"tab": ["archive"], "scope": ["twitch:alpha"]})
    assert "opted-out secret" not in page
    submit(store, "limits", viewer_limit=17)
    path = store.execute("PRAGMA database_list").fetchone()[2]
    with sqlite3.connect(path) as reopened:
        assert get(reopened, "viewer_limit") == "17"


def test_invalid_trigger_and_room_are_atomic(store):
    submit(store, "room_add", platform="twitch", room_id="alpha")
    with pytest.raises(ValueError):
        submit(store, "trigger", scope="twitch:alpha", kind="word", phrase="hello",
               response="https://example.invalid", cooldown=10, enabled=1)
    assert store.execute("SELECT count(*) FROM rr_triggers").fetchone()[0] == 0
    with pytest.raises(ValueError):
        submit(store, "room", scope="twitch:alpha", voice="neutral", label="Alpha",
               enabled=1, mode="balanced", cooldown=30, hourly=999, min_users=2, history=3)
    assert store.execute("SELECT hourly FROM rr_rooms WHERE scope='twitch:alpha'").fetchone()[0] != 999
