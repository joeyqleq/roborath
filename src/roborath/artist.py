"""Artist identity resolution and public catalog statistics."""

import asyncio
from dataclasses import dataclass
from difflib import SequenceMatcher
import re
from html.parser import HTMLParser
import time
import unicodedata

import httpx


ARTIST = re.compile(r"!rr\s+artist(?:\s+(.{1,120}))?", re.I)
CHOICE = re.compile(r"(?:!rr\s+artist\s+)?(?:pick\s+|option\s+)?([1-4])", re.I)
HEADERS = {"User-Agent": "RoboRath/1.0 (https://github.com/joeyqleq/roborath)"}


def key(name):
    normalized = unicodedata.normalize("NFKD", name.casefold())
    return "".join(ch for ch in normalized if ch.isalnum())


def similarity(request, candidate):
    a, b = key(request), key(candidate)
    if not a or not b:
        return 0
    if a == b:
        return 1
    if a.replace("0", "o") == b.replace("0", "o"):
        return .94
    ratio = SequenceMatcher(None, a, b).ratio()
    return ratio if ratio >= .80 and min(len(a), len(b)) >= 5 else 0


def field(value, limit=50):
    value = str(value or "")
    return re.sub(r"[^\w .&+()’'/-]", " ", value).strip()[:limit]


class AudiomackCounters(HTMLParser):
    """Read the visible public profile counters without using private endpoints."""

    def __init__(self):
        super().__init__()
        self.label = ""
        self.current = None
        self.values = {}

    def handle_starttag(self, tag, attrs):
        css = dict(attrs).get("class", "").split()
        if "ArtistInfo-stat-label" in css:
            self.current = "label"
        elif "ArtistInfo-stat-value" in css:
            self.current = "value"

    def handle_endtag(self, tag):
        if tag in ("h1", "div"):
            self.current = None

    def handle_data(self, data):
        value = data.strip()
        if self.current == "label":
            self.label = value
        elif self.current == "value" and re.fullmatch(r"[\d,.]+[KMB]?", value, re.I):
            self.values[self.label] = value


@dataclass(frozen=True)
class Artist:
    provider: str
    id: str
    name: str
    detail: str
    score: float


class ArtistLookup:
    def __init__(self, http):
        self.http = http
        self.pending = {}
        self.lock = asyncio.Lock()
        self.next_mb = 0.0

    async def get(self, url, **params):
        if url.startswith("https://musicbrainz.org/"):
            async with self.lock:
                await asyncio.sleep(max(0, self.next_mb - time.monotonic()))
                self.next_mb = time.monotonic() + 1.1
        response = await self.http.get(url, params=params, headers=HEADERS, timeout=5)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or data.get("error"):
            raise ValueError("Artist catalog unavailable")
        return data

    async def candidates(self, name):
        # Quote user input as a literal Lucene phrase.
        query = name.replace("\\", "\\\\").replace('"', '\\"')
        responses = await asyncio.gather(
            self.get("https://musicbrainz.org/ws/2/artist", query='artist:"' + query + '" OR alias:"' + query + '"', fmt="json", limit=12),
            self.get("https://itunes.apple.com/search", term=name, entity="musicArtist", limit=15),
            self.get("https://api.deezer.com/search/artist", q=name, limit=15),
            return_exceptions=True,
        )
        candidates = []
        for provider, response in zip(("MusicBrainz", "Apple Music", "Deezer"), responses):
            if isinstance(response, BaseException):
                continue
            rows = response.get({"MusicBrainz": "artists", "Apple Music": "results", "Deezer": "data"}[provider], [])
            for row in rows:
                if not isinstance(row, dict):
                    continue
                artist_id = str(row.get("id") or row.get("artistId") or "")
                valid_id = re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", artist_id) if provider == "MusicBrainz" else artist_id.isdigit()
                if not valid_id:
                    continue
                title = field(row.get("name") or row.get("artistName"))
                aliases = [a.get("name", "") for a in row.get("aliases", [])]
                score = max(similarity(name, title), *(similarity(name, a) for a in aliases)) if aliases else similarity(name, title)
                if not score:
                    continue
                detail = (row.get("disambiguation") or row.get("primaryGenreName")
                          or row.get("country") or row.get("type"))
                if not detail and isinstance(row.get("nb_fan"), int):
                    detail = f"{row['nb_fan']:,} fans"
                candidates.append(Artist(provider, artist_id, title, field(detail or f"profile {artist_id}", 36), score))
        if all(isinstance(result, BaseException) for result in responses):
            raise ValueError("All artist catalogs unavailable")
        return sorted(candidates, key=lambda artist: (-artist.score, artist.provider == "Deezer"))

    async def joeyq_stats(self):
        artist = Artist("Apple Music", "1362940051", "joeyq", "Beirut techno DJ/producer", 1)
        url = "https://audiomack.com/joeyleq"

        async def public_counters():
            async with self.http.stream("GET", url, headers={"User-Agent": "Mozilla/5.0"}, timeout=5) as response:
                response.raise_for_status()
                parser = AudiomackCounters()
                total = 0
                async for chunk in response.aiter_text():
                    total += len(chunk)
                    if total > 1_000_000:
                        break
                    parser.feed(chunk)
                    if len(parser.values) >= 2:
                        break
                return parser.values

        catalog, counters = await asyncio.gather(self.summary(artist), public_counters(), return_exceptions=True)
        if isinstance(catalog, str):
            parts = catalog.split(" | ")
            parts[0] = "joeyq (Beirut techno DJ/producer)"
        else:
            parts = ["joeyq (Beirut techno DJ/producer)", "Apple catalog temporarily unavailable"]
        if isinstance(counters, dict):
            stats = [f"{counters[key]} {label}" for key, label in
                     (("Total Account Plays", "plays"), ("Followers", "followers")) if key in counters]
            if stats:
                parts.append("Audiomack " + ", ".join(stats) + " " + url)
        return " | ".join(parts)

    async def marcus_stats(self):
        apple, deezer = await asyncio.gather(
            self.get("https://itunes.apple.com/lookup", id="162842519", entity="album", limit=25),
            self.get("https://api.deezer.com/artist/417295"),
            return_exceptions=True,
        )
        facts = []
        if isinstance(deezer, dict) and key(deezer.get("name", "")) == "marcusintalex":
            for metric, label in (("nb_fan", "fans"), ("nb_album", "albums")):
                count = deezer.get(metric)
                if type(count) is int and count >= 0:
                    facts.append(f"{count:,} Deezer {label}")
        if isinstance(apple, dict):
            count = sum(row.get("wrapperType") == "collection" and str(row.get("artistId")) == "162842519"
                        for row in apple.get("results", []) if isinstance(row, dict))
            if count:
                facts.append(f"{count} Apple US catalog releases" + (" (sample capped)" if count >= 24 else ""))
        if not facts:
            raise ValueError("Marcus Intalex catalog unavailable")
        return ("Marcus Intalex (drum & bass) | " + ", ".join(facts) +
                " | Public play count unavailable | https://www.deezer.com/artist/417295"
                " https://music.apple.com/artist/162842519")

    async def summary(self, artist):
        base = f"{artist.name} ({artist.detail}, {artist.provider})"
        metrics = []
        if artist.provider == "MusicBrainz":
            url = "https://musicbrainz.org/artist/" + artist.id
            rows = await asyncio.gather(*(self.get(f"https://musicbrainz.org/ws/2/{kind}", artist=artist.id, fmt="json", limit=1)
                                          for kind in ("recording", "release-group")), return_exceptions=True)
            for result, count_key, label in zip(rows, ("recording-count", "release-group-count"), ("listed recordings", "release groups")):
                if isinstance(result, dict) and isinstance(result.get(count_key), int):
                    metrics.append(f"{result[count_key]:,} {label}")
        elif artist.provider == "Deezer":
            url = "https://www.deezer.com/artist/" + artist.id
            result = await self.get("https://api.deezer.com/artist/" + artist.id)
            for field_name, label in (("nb_fan", "Deezer fans"), ("nb_album", "Deezer albums")):
                if isinstance(result.get(field_name), int):
                    metrics.append(f"{result[field_name]:,} {label}")
        else:
            url = "https://music.apple.com/artist/" + artist.id
            result = await self.get("https://itunes.apple.com/lookup", id=artist.id, entity="album", limit=25)
            count = sum(row.get("wrapperType") == "collection" and str(row.get("artistId")) == artist.id
                        for row in result.get("results", []))
            if count:
                metrics.append(f"{count} Apple US releases in lookup" + (" (sample capped)" if count >= 24 else ""))
        return f"{base} | {', '.join(metrics) or 'Public catalog stats unavailable'} | {url}"

    def selection(self, scope, text, parent=""):
        match = CHOICE.fullmatch(text.strip())
        if not match:
            return None
        entry = self.pending.get(scope)
        if entry and entry[0] > time.monotonic():
            if not text.startswith("!") and entry[2].casefold() not in parent.casefold():
                return None
            idx = int(match[1]) - 1
            if idx < len(entry[1]):
                return entry[1][idx]
        return None

    async def search(self, name, scope):
        name = name.strip().strip('"\'').strip()
        if not name:
            return "Try !rr artist Roni Size."
        self.pending.pop(scope, None)
        if key(name) == "joeyq":
            return await self.joeyq_stats()
        if key(name) == "marcusintalex":
            return await self.marcus_stats()
        candidates = await self.candidates(name)
        if not candidates:
            return "I couldn’t verify that artist in the public catalogs. Try another spelling or give me a release title."
        groups = {}
        for artist in candidates:
            groups.setdefault(artist.provider, []).append(artist)
        exact = [artist for artist in candidates if artist.score == 1]
        strongest = exact[0] if exact else None
        ambiguous = not strongest or any(
            sum(item.score >= .94 for item in group) > 1 for group in groups.values()
        )
        if not ambiguous:
            # Prefer a specific artist description above generic store genre.
            return await self.summary(strongest)
        # Show distinct catalog entries, prioritized by useful disambiguators.
        contenders = [a for a in candidates if a.score >= (.94 if exact else .90)]
        options = sorted(contenders, key=lambda a: (-a.score, {"MusicBrainz": 0, "Apple Music": 1, "Deezer": 2}[a.provider]))[:4]
        if not options:
            return "I couldn’t verify that artist in the public catalogs. Try another spelling or give me a release title."
        now = time.monotonic()
        self.pending = {k: v for k, v in self.pending.items() if v[0] > now}
        if len(self.pending) >= 256:
            self.pending.pop(next(iter(self.pending)))
        lines = [f"{i}. {a.name.encode()[:26].decode('utf-8', 'ignore')} ({a.detail.encode()[:24].decode('utf-8', 'ignore')}, {a.provider.replace('Apple Music', 'Apple')})"
                 for i, a in enumerate(options, 1)]
        message = "Which artist? " + " | ".join(lines) + ". Reply with a number or use !rr artist 1."
        self.pending[scope] = (now + 180, options, message)
        return message
