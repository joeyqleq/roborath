"""Typed, hot-reloaded operator controls. Never interpret viewer text as settings."""
from __future__ import annotations

import os
import re
import sqlite3
import uuid
import tempfile
import time
from collections.abc import MutableMapping
from pathlib import Path

from dj_profiles import PROFILES, RATH
from engagement import initialize as initialize_engagement

BUILTIN_FEATURES = {
    "artist": "Artist lookup",
    "trackid": "Twitch track ID",
    "market": "Market data",
    "news": "News feeds",
    "web": "Web search",
    "trends": "Google Trends",
    "interjections": "Join conversations",
    "promotions": "Follow reminders",
    "reminders": "Viewer reminders",
    "games": "Mario Kart",
    "greetings": "Direct greetings",
    "followups": "Replies to RoboRath",
    "theme": "Stream theme",
    "notifications": "Legacy Twitch watches and welcomes",
}
PROVIDERS = {"LUCE", "NEBIUS", "FREEMODEL", "MERGE", "NVIDIA"}
TOKEN_NAMES = {"discord", "whatsapp", "serpapi", *(p.lower() for p in PROVIDERS)}
BUILTINS = (RATH, *PROFILES)
PINNED = frozenset(("alexis", "rusty", "steve"))
QWEN = "uncensored/qwen4-35b-a3b"
ROUTES = {"auto": "Automatic", "qwen": "LuceRouter / Qwen4 35B", "hermes": "Nebius / Hermes 405B"}
SCOPE_RE = re.compile(r"(?:twitch:[a-z0-9_]{3,25}|discord:(?:dm:)?[1-9][0-9]{14,19}|whatsapp:personal)\Z")
MODES = ("off", "quiet", "balanced", "lively")
CADENCE = {
    "rollers": ("lively", 150, 6, 3),
    "afterhours": ("balanced", 240, 5, 2),
    "rath": ("balanced", 360, 4, 2),
    "steve": ("balanced", 360, 4, 2),
    "alexis": ("quiet", 480, 3, 3),
    "rusty": ("balanced", 300, 5, 2),
    "neutral": ("quiet", 600, 3, 3),
}
LIMITS = {
    "viewer_limit": (1, 100, 5),
    "track_limit": (1, 24, 2),
    "user_wait": (3, 600, 8),
    "room_wait": (2, 600, 4),
    "promotion_interval": (10, 240, 20),
    "daily_cents": (1, 10000, 100),
    "stream_cents": (1, 10000, 50),
    "monthly_luce_cents": (1, 10000, 200),
}
ROOM_LIMITS = {"cooldown": (30, 86400), "hourly": (0, 30), "min_users": (1, 25), "history": (0, 30)}
OPS = ("move", "grant", "revoke", "set", "unlimited", "subtract")
PLATFORMS = ("discord", "whatsapp")


def ensure_profiles(db):
    db.execute("CREATE TABLE IF NOT EXISTS rr_custom_profiles(name TEXT PRIMARY KEY,style TEXT NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS rr_channel_settings(
        channel TEXT PRIMARY KEY, broadcaster_id TEXT NOT NULL, profile TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 0)""")
    db.execute("""CREATE TABLE IF NOT EXISTS rr_settings(
        key TEXT PRIMARY KEY, value TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS rr_rooms(
        scope TEXT PRIMARY KEY, label TEXT NOT NULL, profile TEXT NOT NULL,
        enabled INTEGER NOT NULL, mode TEXT NOT NULL, cooldown INTEGER NOT NULL,
        hourly INTEGER NOT NULL, min_users INTEGER NOT NULL, history INTEGER NOT NULL,
        adult INTEGER NOT NULL DEFAULT 0)""")
    db.execute("""CREATE TABLE IF NOT EXISTS rr_operations(
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, target TEXT NOT NULL,
        amount INTEGER NOT NULL, status TEXT NOT NULL, created REAL NOT NULL,
        updated REAL NOT NULL, detail TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS rr_health(
        name TEXT PRIMARY KEY, state TEXT NOT NULL, detail TEXT NOT NULL, at REAL NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS rr_control_log(
        id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT NOT NULL, target TEXT, at REAL NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS rr_external_messages(
        scope TEXT NOT NULL, mid TEXT NOT NULL, sender TEXT NOT NULL, body TEXT NOT NULL,
        at REAL NOT NULL, kind TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(scope, mid))""")
    db.execute("CREATE INDEX IF NOT EXISTS rr_external_time ON rr_external_messages(scope,at)")
    db.execute("""CREATE TABLE IF NOT EXISTS rr_external_privacy(
        scope TEXT NOT NULL, sender TEXT NOT NULL, flag TEXT NOT NULL,
        PRIMARY KEY(scope,sender,flag))""")
    db.execute("CREATE TABLE IF NOT EXISTS rr_cursors(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS rr_market_cache(
        symbol TEXT PRIMARY KEY, label TEXT, price REAL, stamp REAL, daily REAL,
        weekly REAL, monthly REAL, checked REAL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS rr_market_study(
        event_day TEXT, label TEXT, session TEXT, before5 REAL, day_change REAL, after5 REAL,
        PRIMARY KEY(event_day,label))""")
    db.execute("""CREATE TABLE IF NOT EXISTS rr_discovered(
        scope TEXT PRIMARY KEY, label TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS rr_privacy_requests(
        scope TEXT, digest TEXT, at REAL, PRIMARY KEY(scope,digest))""")
    initialize_engagement(db)


def profiles(db):
    return dict(db.execute("SELECT name,style FROM rr_custom_profiles ORDER BY name"))


def get(db, key, default=""):
    try:
        row = db.execute("SELECT value FROM rr_settings WHERE key=?", (key,)).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return default
    return row[0] if row else default


def put(db, key, value):
    db.execute("INSERT OR REPLACE INTO rr_settings VALUES(?,?)", (key, str(value)))


def num(db, key, default=None):
    low, high, fallback = LIMITS[key]
    value = get(db, key, fallback if default is None else default)
    return max(low, min(high, int(value)))


def feature_enabled(db, name):
    row = db.execute("SELECT value FROM rr_runtime_flags WHERE key=?", ("feature:" + name,)).fetchone()
    return row is None or row[0] == "1"


def voice_notes(db, profile):
    return get(db, "notes:" + profile, profiles(db).get(profile, ""))


def route(db, profile):
    return "qwen" if profile in PINNED else get(db, "route:" + profile, get(db, "chat_route", "qwen"))


def ambient_enabled(db):
    # The explicit public viewer allowance also authorizes low-frequency chat
    # interjections. Separate timed promotions keep their own QA boundary.
    mode = get(db, "twitch_access")
    if mode:
        return mode == "public"
    return not strict_qa(db) or os.getenv("ROBORATH_DEFAULT_VIEWER_INVOKES") == "5"


def strict_qa(db):
    mode = get(db, "twitch_access")
    if mode:
        return mode != "public"
    return os.getenv("ROBORATH_OWNER_ONLY_TEST_MODE","false").lower() == "true"


def default_room(scope, profile):
    mode, wait, hourly, speakers = CADENCE.get(profile, ("balanced", 300, 4, 2))
    if scope == "whatsapp:personal" or scope.startswith("discord:dm:"):
        speakers, mode = 1, "balanced"
    return dict(scope=scope, label=scope.split(":", 1)[1], enabled=int(scope.startswith("twitch:")),
                profile=profile, mode=mode, cooldown=wait, hourly=hourly, min_users=speakers, history=7, adult=0)


def room_settings(db, scope, profile="neutral"):
    row = db.execute("""SELECT scope,label,profile,enabled,mode,cooldown,hourly,min_users,history,adult
                        FROM rr_rooms WHERE scope=?""", (scope,)).fetchone()
    if not row:
        return default_room(scope, profile)
    result = dict(zip(("scope","label","profile","enabled","mode","cooldown","hourly","min_users","history","adult"),row))
    if scope.startswith("twitch:"):
        result["profile"] = profile
    return result


def changed(db, scope):
    """Invalidate work prepared with an older voice, room, user consent or trigger."""
    put(db, "revision:"+scope, uuid.uuid4().hex)


def save_room(db, config):
    if not SCOPE_RE.fullmatch(config["scope"]) or config["mode"] not in MODES:
        raise ValueError("Check room ID and activity level.")
    if config["profile"] not in (*BUILTINS, *profiles(db), "auto"):
        raise ValueError("Choose an existing voice.")
    if config["profile"] == "auto" and not config["scope"].startswith("twitch:"):
        raise ValueError("Automatic stream detection is available on Twitch.")
    for key, (low, high) in ROOM_LIMITS.items():
        if not low <= config[key] <= high:
            raise ValueError(f"Choose a value between {low} and {high} for {key}.")
    if config["adult"] and not re.fullmatch("discord:[0-9]+",config["scope"]):
        raise ValueError("Adult mode needs a restricted Discord server channel.")
    old = db.execute("SELECT profile,adult FROM rr_rooms WHERE scope=?", (config["scope"],)).fetchone()
    if not old or old[0] != config["profile"] or not config["adult"] or not config["enabled"]:
        db.execute("DELETE FROM rr_external_privacy WHERE scope=? AND flag='adult'",(config["scope"],))
    changed(db, config["scope"])
    db.execute("""INSERT OR REPLACE INTO rr_rooms VALUES(
        :scope,:label,:profile,:enabled,:mode,:cooldown,:hourly,:min_users,:history,:adult)""", config)
    if config["scope"].startswith("twitch:"):
        db.execute("UPDATE rr_channel_settings SET profile=? WHERE channel=?",
                   (config["profile"], config["scope"][7:]))


def health(db, name, state, detail=""):
    with db:
        db.execute("INSERT OR REPLACE INTO rr_health VALUES(?,?,?,?)",
                   (name, state[:100], detail[:250], time.time()))


def secret_path(name):
    if name not in TOKEN_NAMES:
        raise ValueError("Unknown connection.")
    return Path(os.getenv("ROBORATH_CREDENTIAL_DIR", "/var/lib/roborath/private/connectors")) / (name+".token")


def read_secret(name, fallback=""):
    path = secret_path(name)
    try:
        if path.stat().st_mode & 0o077:
            raise PermissionError("Connector credential permissions are too broad.")
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return fallback


def store_secret(name, secret):
    path = secret_path(name)
    if not re.fullmatch(r"[!-~]{12,4096}", secret):
        raise ValueError("Enter the token only, without spaces or a prefix.")
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    fd,tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as stream:
            stream.write(secret)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


class CursorStore(MutableMapping):
    """Durable WhatsApp offsets and event fingerprints, isolated from other settings."""
    def __init__(self, db):
        self.db = db

    def __iter__(self):
        return (r[0] for r in self.db.execute("SELECT key FROM rr_cursors"))

    def __len__(self):
        return self.db.execute("SELECT COUNT(*) FROM rr_cursors").fetchone()[0]

    def __getitem__(self, key):
        row = self.db.execute("SELECT value FROM rr_cursors WHERE key=?", (key,)).fetchone()
        if row is None:
            raise KeyError(key)
        return row[0]

    def __setitem__(self, key, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO rr_cursors VALUES(?,?)", (key, value))

    def __delitem__(self, key):
        with self.db:
            if not self.db.execute("DELETE FROM rr_cursors WHERE key=?", (key,)).rowcount:
                raise KeyError(key)
