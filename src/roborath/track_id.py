"""On-demand audio identification for the currently joined public channel."""

import asyncio
from operator_settings import num
import io
import re
import sqlite3
import sys
import time
import wave
from urllib.parse import urlsplit


TRACK_REQUEST = re.compile(
    r"!rr\s+(?:ask\s+)?"
    r"(track\s*id|(?:what(?:'s| is) (?:this|the) (?:song|track)|what is the name of this song))"
    r"[?.!]*", re.I,
)


class AudioUnavailable(RuntimeError):
    pass


async def command_output(*args, timeout):
    process = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode:
        raise AudioUnavailable()
    return output


async def sample_twitch(channel):
    if not re.fullmatch(r"[a-z0-9_]{3,25}", channel):
        raise ValueError("Invalid Twitch channel")
    manifest = await command_output(
        sys.executable, "-m", "streamlink", "--no-config", "--stream-url",
        "--retry-open", "1", f"https://www.twitch.tv/{channel}", "audio_only,worst",
        timeout=12,
    )
    url = manifest.decode().strip()
    host = urlsplit(url).hostname or ""
    if urlsplit(url).scheme != "https" or not host.endswith((".ttvnw.net", ".twitch.tv")):
        raise AudioUnavailable()
    pcm = await command_output(
        "ffmpeg", "-nostdin", "-v", "error", "-live_start_index", "-1", "-i", url,
        "-t", "12", "-vn", "-ar", "16000", "-ac", "1", "-f", "s16le", "pipe:1",
        timeout=26,
    )

    if len(pcm) < 16000 * 2 * 4:
        raise AudioUnavailable()
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(pcm)
    return output.getvalue()


async def recognize(audio):
    # Lazy import keeps ordinary chat operational without the music extra.
    from shazamio import Shazam

    async with Shazam() as shazam:
        result = await asyncio.wait_for(shazam.recognize(audio), timeout=20)
        data = result if isinstance(result, dict) else result.model_dump()
        track = data.get("track")
        if not data.get("matches") or not track:
            return None
        return parse_match(track)


def parse_match(track):
    metadata = {}
    for section in track.get("sections") or []:
        if not isinstance(section, dict):
            continue
        for entry in section.get("metadata") or []:
            if isinstance(entry, dict):
                metadata[str(entry.get("title", "")).casefold()] = entry.get("text")
    return {
        "artist": track.get("subtitle"),
        "title": track.get("title"),
        "label": metadata.get("label"),
        "released": metadata.get("released") or metadata.get("release date"),
    }


def format_match(match):
    if not match or not match.get("artist") or not match.get("title"):
        return "No clean match. A blend, bootleg or unreleased tune can throw the ID off."
    def clean(value):
        return re.sub(r"[\x00-\x1f\x7f]", " ", str(value)).strip()[:90]
    text = f"{clean(match['artist'])} / {clean(match['title'])}"
    for field in ("released", "label"):
        if match.get(field):
            text += f" | {clean(match[field])}"
    return text


class TrackID:
    def __init__(self, db: sqlite3.Connection, *, owner_id=""):
        self.db = db
        self.owner_id = owner_id
        self.lock = asyncio.Lock()
        self.cache = None
        db.execute("""CREATE TABLE IF NOT EXISTS rr_track_requests (
            message_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, requested_at REAL NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS rr_track_user_time ON rr_track_requests(user_id,requested_at)")
        db.commit()

    def reserve(self, user_id, message_id, now=None):
        now = time.time() if now is None else now
        with self.db:
            self.db.execute("DELETE FROM rr_track_requests WHERE requested_at <= ?", (now - 86400,))
            if self.db.execute("SELECT 1 FROM rr_track_requests WHERE message_id=?", (message_id,)).fetchone():
                return "duplicate"
            count = self.db.execute("SELECT count(*) FROM rr_track_requests WHERE user_id=?", (user_id,)).fetchone()[0]
            if count >= num(self.db, 'track_limit') and user_id != self.owner_id:
                return "limited"
            self.db.execute("INSERT INTO rr_track_requests VALUES (?,?,?)", (message_id, user_id, now))
        return "reserved"

    async def identify(self, channel, stream_id, user_id, message_id):
        if self.lock.locked():
            return "Track ID is already listening. Try again when it finishes."
        async with self.lock:
            reservation = self.reserve(user_id, message_id)
            if reservation == "duplicate":
                return ""
            if reservation == "limited":
                return "You’ve reached the track ID limit for the last 24 hours."
            key = (channel, stream_id)
            try:
                if self.cache and self.cache[0] == key and time.monotonic() < self.cache[1]:
                    return self.cache[2]
                match = await recognize(await sample_twitch(channel))
                reply = format_match(match)
                if match:
                    self.cache = (key, time.monotonic() + 12, reply)
                return reply
            except asyncio.CancelledError:
                self.refund(message_id)
                raise
            except Exception as exc:
                self.refund(message_id)
                raise AudioUnavailable() from exc

    def refund(self, message_id):
        with self.db:
            self.db.execute("DELETE FROM rr_track_requests WHERE message_id=?", (message_id,))
