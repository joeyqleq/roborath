"""Loopback-only operator dashboard. Launch through an SSH tunnel for remote use."""

import base64
from contextlib import closing
from datetime import datetime, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import re
from pathlib import Path
import secrets
import sqlite3
from urllib.parse import parse_qs
from uuid import uuid4

from access_control import TestAccess
from dj_profiles import PROFILES, RATH
from operator_settings import BUILTIN_FEATURES, ensure_profiles, feature_enabled, profiles

ASSETS = Path(__file__).parent / "dashboard.css"
OWNER = "1414798445"


def render(db, csrf):
    access = TestAccess(db, owner_id=OWNER)
    ensure_profiles(db)
    channel = db.execute("SELECT channel,profile FROM rr_channel_settings WHERE active=1").fetchone()
    room, profile = channel if channel else ("", "auto")
    scope = db.execute(
        """SELECT s.stream_id FROM transcript_sessions s JOIN rr_channel_settings c
        ON c.broadcaster_id=s.broadcaster_id WHERE c.active=1
        ORDER BY s.last_observed_utc DESC LIMIT 1"""
    ).fetchone()
    totals = db.execute(
        """SELECT COUNT(*), COUNT(DISTINCT twitch_user_id),
        COUNT(CASE WHEN COALESCE(reply_login,'') != '' THEN 1 END)
        FROM transcript_messages WHERE stream_id=? AND twitch_user_id!='1591621882'""",
        (scope[0] if scope else "",),
    ).fetchone()
    counts = db.execute(
        """SELECT status,COUNT(*) FROM chat_events WHERE stream_id=? AND command IS NOT NULL
        GROUP BY status ORDER BY COUNT(*) DESC""", (scope[0] if scope else "",),
    ).fetchall()
    hidden = f'<input type="hidden" name="csrf" value="{csrf}">'
    def form(action, fields):
        return f'<form method="post" action="/">{hidden}<input type="hidden" name="action" value="{action}">{fields}</form>'

    options = "".join(f'<option{" selected" if v == profile else ""}>{escape(v)}</option>'
                      for v in ("auto", RATH, *PROFILES, *profiles(db)))
    feature_rows = []
    for key, title in BUILTIN_FEATURES.items():
        enabled = feature_enabled(db, key)
        verb = "Disable" if enabled else "Enable"
        controls = (f'<input type="hidden" name="feature" value="{key}">'
                    f'<button aria-label="{verb} {escape(title)}" name="value" '
                    f'value="{0 if enabled else 1}">{verb}</button>')
        feature_rows.append(f'<li><span>{escape(title)}</span>{form("feature", controls)}</li>')
    metrics = "".join(f'<div><dt>{label}</dt><dd>{number:,}</dd></div>'
                      for label, number in zip(("Messages received", "Unique chatters", "Twitch replies"), totals))
    outcomes = "".join(f'<li><span>{escape(status.replace("_", " "))}</span><strong>{n:,}</strong></li>'
                       for status,n in counts) or '<li>No command activity recorded for this session.</li>'
    viewer_access = db.execute("SELECT enabled FROM rr_invoke_global WHERE singleton=1").fetchone()
    open_gate = bool(viewer_access and viewer_access[0])
    controls = form("mute", '<button name="value" value="1">Pause replies</button>'
                             '<button name="value" value="0">Resume replies</button>')
    controls += form("gate", f'<button name="value" value="{0 if open_gate else 1}">'
                              f'{"Block" if open_gate else "Reopen"} viewer access</button>')
    profile_form = form("profile", f'<label for="profile">Voice for this room</label><select id="profile" name="value">{options}</select>'
                                     '<button class="primary">Save profile</button>') if room else "<p>Join a Twitch channel to set its profile.</p>"
    custom = form("style", '<label for="name">Custom profile name</label>'
                  '<input id="name" name="name" pattern="[a-z][a-z0-9_-]{2,29}" required>'
                  '<label for="style">Voice notes</label>'
                  '<textarea id="style" name="value" maxlength="500" required></textarea>'
                  '<button>Save custom profile</button>')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta name="description" content="RoboRath channel controls and captured chat activity."><title>RoboRath control room</title><link rel="stylesheet" href="/style.css"></head><body>
<header><a href="/">RoboRath <span>Control room</span></a><nav><a href="#activity">Activity</a><a href="#controls">Controls</a><a href="#modules">Modules</a></nav></header>
<main><section class="stage" id="activity"><div><h1>{escape(room or 'No active channel')}</h1>
<p>{'Powered off' if access.powered_off() else 'Replies paused' if access.muted() else 'Powered on'} / {escape(profile)} / viewer gate {'open' if open_gate else 'closed'}</p></div>
<div class="mark" aria-hidden="true">▰<br>◈ ◈</div><dl>{metrics}</dl></section>
<div class="grid"><section id="controls"><h2>Channel controls</h2>{profile_form}{controls}
<p>Use !rr die and !rr rise in Twitch for power.</p><details><summary>Custom profiles</summary>{custom}</details></section>
<section><h2>Command activity</h2><ul>{outcomes}</ul></section>
<section id="modules"><h2>Modules</h2><ul>{"".join(feature_rows)}</ul></section></div></main></body></html>"""


def update(db, data):
    action = data.get("action", [""])[0]
    value = data.get("value", [""])[0]
    access = TestAccess(db, owner_id=OWNER)
    ensure_profiles(db)
    with db:
        if action == "mute" and value in {"0", "1"}:
            access.set_mute(OWNER, "dashboard-" + uuid4().hex, value == "1")
        elif action == "profile" and value in {"auto", RATH, *PROFILES, *profiles(db)}:
            db.execute("UPDATE rr_channel_settings SET profile=? WHERE active=1", (value,))
        elif action == "style":
            name = data.get("name", [""])[0]
            if not re.fullmatch(r"[a-z][a-z0-9_-]{2,29}", name) or name in {"auto", RATH, *PROFILES}:
                raise ValueError("Choose a unique profile name")
            if not value.strip() or len(value) > 500:
                raise ValueError("Voice notes must be 1–500 characters")
            db.execute("INSERT OR REPLACE INTO rr_custom_profiles VALUES (?,?)", (name, value.strip()))
        elif action == "gate" and value in {"0", "1"}:
            if value == "1":
                access.invokes.reopen(OWNER, "dashboard-" + uuid4().hex)
            else:
                access.invokes.apply(OWNER, "dashboard-" + uuid4().hex, (), "global_off")
        elif action == "feature" and value in {"0", "1"} and data.get("feature", [""])[0] in BUILTIN_FEATURES:
            db.execute("INSERT OR REPLACE INTO rr_runtime_flags VALUES (?,?,?)",
                       ("feature:" + data["feature"][0], value, datetime.now(timezone.utc).isoformat()))
        else:
            raise ValueError("Unknown control")


def main():
    token = os.getenv("ROBORATH_DASHBOARD_TOKEN", "")
    if len(token) < 24:
        raise SystemExit("Set ROBORATH_DASHBOARD_TOKEN to a secret of at least 24 characters.")
    expected = "Basic " + base64.b64encode(("owner:" + token).encode()).decode()
    csrf = secrets.token_urlsafe(32)
    path = os.getenv("GT_TWITCH_DB", "/var/lib/roborath/chat.sqlite3")
    port = int(os.getenv("ROBORATH_DASHBOARD_PORT", "8730"))

    class Handler(BaseHTTPRequestHandler):
        def authenticated(self):
            if secrets.compare_digest(self.headers.get("Authorization", "").encode(), expected.encode()):
                return True
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="RoboRath"')
            self.end_headers()
            return False

        def output(self, body, content_type):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body.encode())

        def do_GET(self):
            if not self.authenticated():
                return
            if self.path == "/style.css":
                return self.output(ASSETS.read_text(), "text/css; charset=utf-8")
            if self.path != "/":
                return self.send_error(404)
            try:
                with closing(sqlite3.connect(path, timeout=4)) as db:
                    page = render(db, csrf)
            except sqlite3.Error:
                return self.send_error(503, "Bot database unavailable")
            self.output(page, "text/html; charset=utf-8")

        def do_POST(self):
            if not self.authenticated():
                return
            if self.path != "/":
                return self.send_error(404)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError()
                self.connection.settimeout(5)
                data = parse_qs(self.rfile.read(size).decode(), max_num_fields=8)
                if not secrets.compare_digest(data.get("csrf", [""])[0].encode(), csrf.encode()):
                    return self.send_error(403)
                with closing(sqlite3.connect(path, timeout=4)) as db:
                    update(db, data)
            except (ValueError, OSError):
                return self.send_error(400)
            except sqlite3.Error:
                return self.send_error(503, "Bot database unavailable")
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
