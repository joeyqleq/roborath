"""Persistent controls shared by the local operator UI and Twitch process."""

BUILTIN_FEATURES = {
    "artist": "Artist lookup",
    "trackid": "Live track ID",
    "market": "TA-35 market context",
}


def feature_enabled(db, name):
    row = db.execute("SELECT value FROM rr_runtime_flags WHERE key=?", ("feature:" + name,)).fetchone()
    return row is None or row[0] == "1"

def ensure_profiles(db):
    db.execute("""CREATE TABLE IF NOT EXISTS rr_custom_profiles (
        name TEXT PRIMARY KEY, style TEXT NOT NULL
    )""")


def profiles(db):
    return dict(db.execute("SELECT name,style FROM rr_custom_profiles"))
