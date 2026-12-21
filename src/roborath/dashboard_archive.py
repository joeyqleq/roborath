"""Read-only owner dashboard fragment for retained Twitch chat."""
from datetime import datetime, timedelta, timezone
from html import escape
import re
import json

from text_metrics import content_counts

PAGE_SIZE = 200


def render_archive(db, csrf, data):
    """Render a private archive fragment. Caller must authenticate and check CSRF."""
    def field(name, default=""):
        values = data.get(name, [])
        return str(values[0]) if values else default

    def esc(value):
        return escape(str(value), quote=True)

    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=30)).isoformat(timespec="microseconds")
    rooms = db.execute(
        "SELECT channel,broadcaster_id FROM rr_channel_settings "
        "WHERE broadcaster_id IS NOT NULL AND broadcaster_id != '' ORDER BY channel"
    ).fetchall()
    scope = field("scope")
    room_map = {"twitch:" + str(channel): (channel, bid) for channel, bid in rooms}
    if scope not in room_map:
        scope = next(iter(room_map), "")
    options = "".join(
        f'<option value="{esc(key)}"{" selected" if key == scope else ""}>{esc(channel)}</option>'
        for key, (channel, _) in room_map.items()
    )
    parts = ['<section><h2>Twitch chat archive</h2>',
             '<p>Private operator view. Retained public chat from the last 30 days.</p>']
    if not scope:
        return "".join(parts) + '<p>No configured Twitch rooms.</p></section>'
    bid = room_map[scope][1]
    sessions = db.execute(
        """SELECT stream_id,first_observed_utc,last_observed_utc,stream_started_utc
        FROM transcript_sessions WHERE broadcaster_id=? AND last_observed_utc>=?
        ORDER BY last_observed_utc DESC,stream_id DESC""", (bid, cutoff)
    ).fetchall()
    stream = field("stream")
    session_map = {str(row[0]): row for row in sessions}
    if stream not in session_map:
        stream = next(iter(session_map), "")
    streams = "".join(
        f'<option value="{esc(sid)}"{" selected" if sid == stream else ""}>{esc(sid)} · {esc(last)}</option>'
        for sid, first, last, started in sessions
    )
    query = field("query")[:500]
    try:
        page = max(1, int(field("target_page", "1") if field("jump") else field("page", "1")))
    except ValueError:
        page = 1
    # Stream choices and search terms remain in POST bodies.
    parts.append(
        '<form method="post" action="/">'
        f'<input type="hidden" name="csrf" value="{esc(csrf)}">'
        '<input type="hidden" name="action" value="archive">'
        '<input type="hidden" name="tab" value="archive">'
        f'<label>Twitch room<select name="scope">{options}</select></label>'
        f'<label>Stream<select name="stream">{streams}</select></label>'
        f'<label>Literal text search<input name="query" value="{esc(query)}" autocomplete="off"></label>'
        '<button class="primary" type="submit">View archive</button></form>'
    )
    if not stream:
        return "".join(parts) + '<p>No retained streams for this room.</p></section>'
    _, first, last, started = session_map[stream]
    parts.append(f'<h3>Coverage</h3><p>First observed: {esc(first)} · Last observed: {esc(last)}</p>')
    if started:
        parts.append(f'<p>Stream started: {esc(started)}</p>')
    parts.append('<p>Only received messages are available. Full-stream coverage is unknown.</p>')
    gaps = db.execute(
        "SELECT start_utc,end_utc,reason FROM transcript_gaps WHERE stream_id=? "
        "ORDER BY start_utc", (stream,)
    ).fetchall()
    if gaps:
        parts.append('<ul>' + "".join(
            f'<li>{esc(start)} – {esc(end or "ongoing")}: {esc(reason)}</li>'
            for start, end, reason in gaps
        ) + '</ul>')
    else:
        parts.append('<p>No recorded connection gaps. Unobserved periods may still exist.</p>')

    archive = db.execute("SELECT status,digest_json,error_kind FROM transcript_archive_runs WHERE stream_id=?", (stream,)).fetchone()
    if archive:
        status, raw_digest, error = archive
        parts.append(f'<h3>Local stream digest</h3><p>{esc(status.title())}{" · " + esc(error) if error else ""}</p>')
        if status == "complete" and raw_digest:
            try:
                digest = json.loads(raw_digest)
                if digest.get("summary"):
                    parts.append("<p>" + esc(digest["summary"]) + "</p>")
                parts.append("<p>Generated from captured discussion. Statements reflect chat opinions and require independent verification.</p>")
            except (ValueError, TypeError):
                parts.append("<p>Digest unavailable.</p>")
        elif status == "exported":
            parts.append("<p>Transcript file saved. Local model digest awaits completion.</p>")
    base = """stream_id=? AND created_utc>=? AND deleted_utc IS NULL
        AND twitch_user_id NOT IN (SELECT twitch_user_id FROM transcript_optouts)"""
    args = (stream, cutoff)
    users = {}
    received = {}
    for uid, login, body, reply in db.execute(
        "SELECT twitch_user_id,login,text,reply_login FROM transcript_messages WHERE "
        + base + " ORDER BY created_utc,message_id", args
    ):
        entry = users.setdefault(uid, {"login": login, "messages": 0, "words": 0,
                                       "characters": 0, "replies": 0})
        entry["login"] = login
        words, chars = content_counts(body, login, reply or "")
        entry["messages"] += 1
        entry["words"] += words
        entry["characters"] += chars
        entry["replies"] += bool(reply)
        if reply:
            received[reply.casefold()] = received.get(reply.casefold(), 0) + 1
    parts.append('<h3>Chat activity</h3><p>Whole retained stream. Replies use native reply metadata. '
                 'Words and characters exclude username mentions and whitespace from character counts.</p>')
    parts.append('<div class="table-wrap"><table><thead><tr><th>User</th><th>Messages</th>'
                 '<th>Words</th><th>Characters</th><th>Replies sent</th><th>Replies received</th></tr></thead><tbody>')
    for entry in sorted(users.values(), key=lambda v: (-v["messages"], v["login"].casefold())):
        parts.append('<tr>' + "".join(f'<td>{esc(entry[key])}</td>' for key in
                     ("login", "messages", "words", "characters", "replies")) +
                     f'<td>{received.get(entry["login"].casefold(), 0)}</td></tr>')
    parts.append('</tbody></table></div>')
    where = base
    if query:
        where += " AND instr(lower(text),lower(?)) > 0"
        args += (query,)
    count = db.execute("SELECT COUNT(*) FROM transcript_messages WHERE " + where, args).fetchone()[0]
    pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    rows = db.execute(
        "SELECT login,text FROM transcript_messages WHERE " + where +
        " ORDER BY created_utc,message_id LIMIT ? OFFSET ?", args + (PAGE_SIZE, (page - 1) * PAGE_SIZE)
    )
    lines = "".join(esc(login) + ": " + esc(re.sub(r"[\r\n]+", " ", body)) + "\n" for login, body in rows)
    parts.append(f'<h3>Transcript</h3><p>{count} messages · Page {page} of {pages}</p>')
    parts.append(f'<pre>{lines}</pre>')
    parts.append('<form method="post" action="/">'
                 f'<input type="hidden" name="csrf" value="{esc(csrf)}">'
                 '<input type="hidden" name="action" value="archive">'
                 '<input type="hidden" name="tab" value="archive">'
                 f'<input type="hidden" name="scope" value="{esc(scope)}">'
                 f'<input type="hidden" name="stream" value="{esc(stream)}">'
                 f'<input type="hidden" name="query" value="{esc(query)}">')
    if page > 1:
        parts.append(f'<button name="page" value="{page - 1}">Previous</button>')
    parts.append(f'<label>Page<input type="number" name="target_page" min="1" max="{pages}" value="{page}"></label>'
                 '<button class="primary" type="submit" name="jump" value="1">Go</button>')
    if page < pages:
        parts.append(f'<button name="page" value="{page + 1}">Next</button>')
    parts.append('</form></section>')
    return "".join(parts)
