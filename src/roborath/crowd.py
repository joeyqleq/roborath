"""Local, bounded reactions to Twitch crowd activity."""

from collections import deque
from dataclasses import dataclass
import re
import time

MUSIC = re.compile(r"\b(?:drop|bassline|chune|riddim|rewind|wheel\s+up|pull\s+up|reload|selecta|double\s+drop|blend|dubplate|big\s+tune|wicked\s+tune|(?:love|big\s+up)\s+(?:the\s+)?dj)\b", re.I)
PATWA = re.compile(r"\b(?:wah\s+gwaan?|wagwan|inna\s+di\s+dance|bruk\s+out|big\s+up|large\s+up|shell\s+it|wo+i+)\b", re.I)
CALLOUT = re.compile(r"^(?:o{2,}h*|wo+i+|wo+w+|ye+a+h+|fi+re+|she+sh+|le+t'?s\s+go+)[ !.🔥]+$", re.I)
REPLIES = {
    "rollers": {
        "rewind": ("wheel it uppp crew's calling for it 🔥", "woiii chat wants that one from the top"),
        "bass": ("oi oi the massive's going offff 🔥", "big up selecta chat just woke the whole block", "woiii that tune's got chat doing laps 💃", "nahhh the crew's fully locked in 🔥"),
    },
    "afterhours": {
        "blend": ("proper blend chat clocked that one", "okaaay chat heard that transition 🔥"),
        "rewind": ("whole room asking for another lap 🔥", "run that one back yeah"),
        "bass": ("okaaay the floor's awake now 🔥", "chat's gone heads down on this one", "that one's got the room movinggg 💃"),
    },
}


@dataclass(frozen=True)
class CrowdMessage:
    user: str
    at: float
    musical: bool
    rewind: bool
    blend: bool
    patwa: bool


class Crowd:
    def __init__(self):
        self.messages = deque(maxlen=80)
        self.scope = None
        self.last = float("-inf")
        self.cursor = 0
        self.recent_posts = deque(maxlen=6)

    def observe(self, stream, profile, payload, now=None):
        now = time.monotonic() if now is None else now
        scope = (stream, profile)
        if self.scope != scope:
            self.scope = scope
            self.messages.clear()
        if profile not in REPLIES:
            return None
        text = payload["message"]["text"].strip()
        if not text or text.startswith(("!", "/")) or "://" in text:
            return None
        text = re.sub(r"(.)\1{3,}", r"\1\1\1", text.casefold())
        musical = bool(MUSIC.search(text))
        emotes = payload.get("emotes", "").count(",") + payload.get("emotes", "").count("/") + bool(payload.get("emotes"))
        patwa = bool(PATWA.search(text))
        reaction = patwa or musical or emotes >= 2 or bool(re.search(r"[🔥💃🕺🎶🙌]{1,}", text)) or bool(CALLOUT.fullmatch(text + " "))
        if not reaction:
            return None
        while self.messages and self.messages[0].at <= now - 11:
            self.messages.popleft()
        user = payload["chatter_user_id"]
        self.messages.append(CrowdMessage(user, now, musical, bool(re.search(r"wheel\s+up|pull\s+up|rewind|reload", text)), bool(re.search(r"\b(?:blend|transition)\b", text)), patwa))
        users = {item.user for item in self.messages}
        musical_users = {item.user for item in self.messages if item.musical}
        patwa_users = {item.user for item in self.messages if item.patwa}
        while self.recent_posts and self.recent_posts[0] <= now - 3600:
            self.recent_posts.popleft()
        if now - self.last < 150 or len(self.recent_posts) >= 6:
            return None
        if not (len(users) >= 5 or (len(users) >= 3 and musical_users) or
                (profile == "rollers" and len(users) >= 3 and len(patwa_users) >= 2)):
            return None
        kind = "rewind" if any(item.rewind for item in self.messages) else "bass"
        if kind == "bass" and profile == "afterhours" and any(item.blend for item in self.messages):
            kind = "blend"
        bank = REPLIES[profile][kind]
        answer = bank[self.cursor % len(bank)]
        self.cursor += 1
        self.last = now
        self.recent_posts.append(now)
        self.messages.clear()
        return answer
