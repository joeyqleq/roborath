"""Short, original jokes aimed at public institutions and everyday culture."""
from __future__ import annotations

import hashlib
import re

# The joke targets are political power, bureaucracy, or familiar cultural moments.
# Every entry is self-contained, avoids claims about private conduct, and fits Twitch.
JOKES = {
    "israeli_politics": (
        "The coalition announced a unity government. They unified around the shared goal of scheduling another meeting.",
        "Israeli coalition math is amazing: add six parties, subtract one compromise, and somehow the cabinet gets bigger.",
        "The Knesset has so many committees, even the committee to streamline committees needs its own subcommittee.",
        "A politician promised a new direction. The coalition formed a committee to decide which direction counts as forward.",
        "The cabinet reshuffle was so fast the nameplates needed their own campaign manager.",
        "The coalition's agreement is 80 pages long. Page 81 is just everyone writing 'I thought we agreed something else.'",
        "Israeli politics has cliffhangers, plot twists, and a season finale every time someone says 'confidence vote.'",
        "They called it a unity government. The unity lasted just long enough to agree on the font for the press release.",
        "The opposition asked for accountability. The government replied with a cabinet reshuffle and a fresh batch of nameplates.",
        "A coalition meeting is like group chat with ministerial budgets: everyone's typing, nobody's agreeing, and somehow there's a new admin.",
        "The Knesset's most renewable resource is a political comeback tour.",
        "A policy got unanimous support after the room agreed to define unanimous in a way everyone could live with.",
        "Their compromise was historic: both sides agreed to postpone disagreeing until the next coalition crisis.",
    ),
    "netanyahu": (
        "Bibi's political comeback tour has so many seasons, Netflix asked if the finale was actually final.",
        "Netanyahu's exit speech probably had a sequel teaser and a post-credits scene.",
        "Bibi left office and the podium looked relieved. It finally gets a few minutes without a sequel announcement.",
        "The political exit was dramatic enough to need a soundtrack. The coalition spreadsheet already has the sequel date.",
        "Netanyahu's political career has more reboots than RoboRath. At least my reboot comes with fewer press conferences.",
        "Bibi's leaving the stage, but the curtains are still checking whether he has another encore clause.",
    ),
    "israeli_government": (
        "The government promised transparency. They put the announcement behind three committees and a very opaque glass door.",
        "The ministry launched a simplification plan with 14 forms, 6 approvals, and a form to request the other forms.",
        "The press office says the policy is straightforward. The policy document has a table of contents with its own table of contents.",
        "A public inquiry asked one simple question. The answer arrived with a logo, a spokesperson, and no verb.",
        "The new policy is efficient: it moves the paperwork from one department to a department with a nicer logo.",
        "The officials promised a clean break. They kept the same filing cabinet and changed the label.",
    ),
    "jewish_everyday": (
        "At a Passover seder, 'when do we eat?' is the one question that gets unanimous support across every generation.",
        "The seder's Four Questions are followed by the fifth: 'Who put the good stuff on the high shelf?'",
        "Hebrew punctuation writes right to left. A Knesset coalition agreement reads in every direction at once.",
        "The family said, 'Let's keep the holiday meal simple.' Then three generations offered footnotes.",
        "A holiday table is where one recipe can arrive with three traditions, four annotations, and a very strong sequel.",
        "The group chat voted to keep the holiday menu short. The vote produced 37 amendments and a new dessert.",
        "At the holiday table, someone asked for the recipe. Three cousins sent the same recipe with four competing footnotes.",
    ),
    "generic_politics": (
        "The billionaire said we're all in this together, then boarded a private jet to a more exclusive version of together.",
        "The government promised to tighten its belt. It bought a consultant to locate the belt.",
        "The lobbyist called it grassroots. The grass was imported, and the roots had a billing address.",
        "The press release said workers are family. Funny how the family budget always starts with cutting the workers.",
        "Austerity is when officials say there's no money, then discover a hidden drawer labeled 'corporate tax break.'",
        "The billionaire called wealth inequality a ladder. Conveniently, he owns every rung.",
        "The committee promised to hear workers. It heard them, thanked them, and went back to the donor's voicemail.",
        "A politician called it a fresh start. The same donors sent flowers.",
    ),
}
_EXPLICIT_JOKE = re.compile(r"\b(?:tell|give|crack|write|make|do)\b.{0,50}\b(?:joke|roast|pun|one.?liner)\b|\b(?:joke|roast|pun|one.?liner)\b", re.I)
_TARGETS = (
    ("netanyahu", re.compile(r"\b(?:bibi|netanyahu|benjamin netanyahu)\b", re.I)),
    ("israeli_politics", re.compile(r"\b(?:israel(?:i)?|knesset|coalition|eisenkot|israeli politics)\b", re.I)),
    ("israeli_government", re.compile(r"\b(?:israeli government|israel government|ministry|cabinet)\b", re.I)),
    ("jewish_everyday", re.compile(r"\b(?:jew(?:ish)?|passover|seder|hebrew|hanukkah|rosh hashanah)\b", re.I)),
    ("generic_politics", re.compile(r"\b(?:politic(?:s|ian)?|billionaires?|capitalis[mt]|government|lobby|workers?)\b", re.I)),
)


def curated_joke(question: str, message_id: str = "") -> str | None:
    """Return a relevant joke only after an explicit joke request."""
    if not _EXPLICIT_JOKE.search(question):
        return None
    for category, pattern in _TARGETS:
        if pattern.search(question):
            jokes = JOKES[category]
            seed = hashlib.sha256((question.casefold() + "|" + message_id).encode()).digest()
            return jokes[int.from_bytes(seed[:4], "big") % len(jokes)]
    return None
