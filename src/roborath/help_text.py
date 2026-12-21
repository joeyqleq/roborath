"""Concise, parser-backed Twitch help pages and command-topic text."""
from __future__ import annotations

import re


PAGES = {
    1: "Help 1/4 | Start with !rr and write your question. Try !rr latest Israel news, !rr tell me a joke, or !rr how many words have I said? Music and games: !rr help 2.",
    2: "Help 2/4 | Music: !rr trackid or !rr artist Roni Size. Mario: !rr mario scores or !rr win joey. Markets: !rr market 5. More: !rr help market, artist, trackid or mario. Privacy and reminders: !rr help 3.",
    3: "Help 3/4 | Privacy: !rr privacy, !rr optout, !rr optin. Reminders: !rr remind 20m stretch or !rr reminders. Owner controls: !rr help 4.",
    4: "Help 4/4 | Joeyleq only: !rr status, !rr show access, !rr give saeedmsr 5 invokes, !rr global allow, !rr global turn off, !rr die, !rr rise. More: !rr help permissions.",
}

TOPICS = {
    "ask": "!rr chooses the pipeline: conversation, exact chat statistics, news, verification or research. Examples: !rr latest Israel news; !rr verify this quote; !rr research competing sources. !rr ascii a cat requests ASCII art. Permissions and invoke limits still apply.",
    "search": "Try !rr latest NASA moon news. For a claim check, ask !rr verify the Earth orbits the Sun.",
    "verify": "Try !rr verify the Earth orbits the Sun. For a deeper answer, try !rr research how the Six-Day War began. Specialist access and source availability apply.",
    "fact": "Try !rr verify the Earth orbits the Sun. Specialist access and source availability apply.",
    "research": "Try !rr research how the Six-Day War began. Specialist access and source availability apply.",
    "mario": "Use !rr mario scores for this session or !rr mario leaderboard for all-time wins. Report first place with !rr win joey. Two matching votes confirm it. Owner: !rr mario on or !rr mario off.",
    "alerts": "Text alerts: !rr watch phone => knock knock. Watches expire after 12h and cool down for 5m. !rr help reminders explains timed reminders.",
    "triggers": "Joeyleq only: !rr rule add phone when phone => knock knock. Use !rr rule list to see rules, !rr rule disable phone to pause, or !rr rule remove phone to delete.",
    "reminders": "Queue: !rr remind 20m drink water. List: !rr reminders. Cancel: !rr reminder cancel 1. Delay: 1m to 7d, five outstanding per user. Delivery waits for verified live public mode and respects silence.",
    "privacy": "Use !rr privacy for retention details. !rr optout deletes your stored chat data and stops future capture. !rr optin resumes capture of new public chat.",
    "permissions": "Joeyleq only: !rr give saeedmsr 5 invokes adds five. !rr give saeedmsr unlimited invokes lifts the cap for this stream. !rr remove saeedmsr revokes access. !rr global allow reopens access. !rr global turn off blocks viewers.",
    "admin": "Joeyleq only: !rr status, !rr show access, !rr stop talking, !rr resume talking, !rr die, or !rr rise. For grants and limits use !rr help permissions.",
    "status": "Joeyleq only: !rr status shows state, stream, model and usage. !rr show access lists permissions. !rr show access 2 gets page two.",
    "stats": "!rr how many words did user alice say? !rr how many characters did user alice write? !rr when did user alice first speak? Counts exclude username mentions; characters exclude whitespace. First speech is not join/watch time. Captured chat only.",
    "leaderboard": "!rr who here has spoken the most? ranks by words. !rr leaderboard by messages or !rr leaderboard by characters selects other rankings. Up to four chatters; current stream, retained received chat. RoboRath is excluded.",
    "memory": "RoboRath keeps received public chat for up to 30 days. Ask for your own counts with !rr how many words have I said? Only Joeyleq can ask !rr what did alice say three hours ago? Gaps and deletions affect coverage.",
    "news": "!rr latest Israel news retrieves dated publisher summaries with a source. !rr latest world news also works. Coverage may be incomplete; no matching recent report means unavailable, not no event. RSS summaries are publisher reports, not independent proof.",
    "artist": "Use !rr artist joeyq or !rr artist Roni Size. If names collide, reply with the option number or type !rr artist 1. Counts are labeled by catalog.",
    "trackid": "Use !rr trackid or !rr track id in any live Twitch room. Viewers get 2 requests per rolling 24h. Joeyleq has no daily cap.",
    "market": "Use !rr market, !rr market 5 or !rr market 20 for delayed TA-35, TA-90, banks, S&P 500 and USD/ILS observations over trading sessions. Price movements alone cannot predict war.",
    "theme": "Joeyleq only: !rr theme status shows the temporary theme. !rr theme off stops it.",
    "trends": 'Trends: !rr has my username been searched for in Israel in the last 60 days? Or !rr was Martin Crank searched for in Finland in the last 30 days? Uses relative Trends interest, not people or exact search counts.',
}


def help_response(raw: str, *, specialist_enabled: bool | None = None) -> str | None:
    """Resolve help/commands requests. Text is kept below Twitch's 420-byte cap."""
    match = re.fullmatch(r"!rr\s+(help|commands)(?:\s+(\d+|[a-z]+))?", raw.strip(), re.I)
    if not match:
        return None
    command, arg = match.group(1).casefold(), (match.group(2) or "1").casefold()
    if command == "commands" and arg == "1":
        arg = "1"
    if arg.isdigit():
        page = int(arg)
        if page not in PAGES:
            return "Help pages: !rr help 1, 2, 3 or 4. Topics: !rr help ask, search, verify, mario, alerts, reminders, privacy, permissions or admin."
        text = PAGES[page]
        if page == 1 and specialist_enabled is False:
            text += " Fact/research relay is currently offline."
        return text
    return TOPICS.get(arg, "Try !rr help 1, 2, 3 or 4; topics include ask, search, verify, fact, research, mario, alerts, triggers, reminders, privacy, permissions and admin.")

