import asyncio
import sqlite3
from types import SimpleNamespace

import channels_service as service
from operator_settings import ensure_profiles
from access_control import TestAccess as Access


def setup_supervisor():
    db = sqlite3.connect(":memory:")
    ensure_profiles(db)
    Access(db, "")
    db.commit()
    async def persist(db):
        return None
    b = SimpleNamespace(db=db, router=None, market=SimpleNamespace(persist=persist))
    return db, service.Supervisor(b)


def setting(db, key, value):
    with db:
        db.execute("INSERT OR REPLACE INTO rr_settings VALUES(?,?)", (key, value))


def test_idle_and_reload(monkeypatch):
    async def scenario():
        db, supervisor = setup_supervisor()
        tokens = {}
        monkeypatch.setattr(service, "read_secret", lambda name: tokens.get(name, ""))
        calls = []
        async def discord(token, receive, status, rooms, **kwargs):
            calls.append((token, kwargs))
            status("Discord connected")
            await asyncio.Event().wait()
        monkeypatch.setattr(service.discord_transport, "run", discord)
        await supervisor.tick(0)
        assert not supervisor.tasks
        setting(db, "enabled:discord", "1")
        await supervisor.tick(1)
        assert not supervisor.tasks
        tokens["discord"] = "offline-test"
        await supervisor.tick(2)
        await asyncio.sleep(0)
        assert calls == [("offline-test", {"message_content": False, "slash": True})]
        old = supervisor.tasks["discord"]
        setting(db, "discord_content", "1")
        await supervisor.tick(3)
        await asyncio.sleep(0)
        assert old.cancelled()
        assert calls[-1][1]["message_content"]
        setting(db, "identity:discord", "new")
        old = supervisor.tasks["discord"]
        await supervisor.tick(4)
        assert old.cancelled()
        await supervisor.close()
        db.close()
    asyncio.run(scenario())


def test_crash_isolation_and_whatsapp_allowlist(monkeypatch):
    async def scenario():
        db, supervisor = setup_supervisor()
        monkeypatch.setattr(service, "read_secret", lambda name: "offline-test")
        async def failed(*args, **kwargs):
            raise RuntimeError("sensitive")
        async def healthy(*args, **kwargs):
            await asyncio.Event().wait()
        monkeypatch.setattr(service.discord_transport, "run", failed)
        monkeypatch.setattr(service.whatsapp_transport, "run", healthy)
        setting(db, "enabled:discord", "1")
        setting(db, "enabled:whatsapp", "1")
        await supervisor.tick(0)
        await asyncio.sleep(0)
        assert "whatsapp" not in supervisor.tasks
        db.execute("INSERT INTO rr_rooms VALUES(?,?,?,?,?,?,?,?,?,?)",
                   ("whatsapp:personal", "Personal", "neutral", 1, "off", 300, 4, 1, 7, 0))
        db.commit()
        await supervisor.tick(1)
        assert "discord" not in supervisor.tasks
        assert "whatsapp" in supervisor.tasks
        await supervisor.tick(2)
        assert "discord" in supervisor.tasks
        assert db.execute("SELECT state FROM rr_health WHERE name='channels'").fetchone()[0] == "Running"
        assert not db.execute("SELECT 1 FROM rr_health WHERE detail LIKE '%sensitive%'").fetchone()
        await supervisor.close()
        db.close()
    asyncio.run(scenario())
