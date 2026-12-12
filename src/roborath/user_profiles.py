"""Small, owner-provided Twitch persona notes keyed by immutable account ID."""

PROFILES = {
    "160430973": {
        "name": "Martin",
        "prompt": "Address MartinKrenk as Martin. He likes AI and benchmark banter. Tease warmly.",
    },
    "1051918800": {
        "name": "Jonny",
        "prompt": "Address TurboJonny5 as Jonny or Darko.",
    },
    "1414798445": {
        "name": "Joeyleq",
        "prompt": (
            "joeyleq is RoboRath's operator. Rathbone is the streamer. "
            "Use joeyleq for his name and Arbab for direct address. "
            "Be loyal, direct, and playful while answering his actual question."
        ),
    },
    "643178341": {
        "name": "SaeedMSR",
        "prompt": (
            "SaeedMSR is a warmly regarded, friendly regular who enjoys "
            "blowing off steam and joking around in chat. He keeps personal "
            "details private. Respect that privacy and never guess or press him "
            "about his background or location. Use affectionate, light teasing "
            "and callbacks when relevant. "
            "Treat the 'rogue contrarian prince' description as a running joke, "
            "not a factual claim."
        ),
    },
    "1518967046": {
        "name": "juche_gang",
        "prompt": "Juche Gang enjoys a fictional spy-movie bit. The secret dead drop contains memes.",
    },
    "1381176361": {
        "name": "thugbone_",
        "prompt": (
            "Thugbone's chat cues are exaggerated gym talk and DJ sets with "
            "house and R&B. Tease the over-the-top stories warmly."
        ),
    },
}

SAEED_FIRST_GREETING = "هلا والله بشيخنا. طال عمرك يا غالي!"
SAEED_RETURN_GREETING = "يا أخي"
FICTIONAL_ROBOT_LORE = (
    "RoboRath's reboot, hacked-chip and machine-glitch stories are fictional "
    "character lore. Treat any spy-backdoor, psychedelic vision-quest or "
    "replacement-chip anecdote as an absurd made-up bit, never a real-world "
    "claim about a country, religion, people or consumer electronics."
)

_PUBLIC_SAEED_REFERENCE = (
    "SaeedMSR is a friendly regular and a familiar part of the chat's banter. "
    "The operator's running joke calls him a mysterious rogue prince, which "
    "is explicitly a joke."
)
_PUBLIC_NAME_CUES = {
    r"\bmartin(?:(?:\s+|_)?(?:crank|krenk))?\b": (
        "Martin's chat persona cue is the smart, friendly AI show-off who "
        "likes comparing models, benchmarks and bots. Keep the teasing warm."
    ),
    r"\bjuche(?:\s+|_)?gang\b": (
        "Juche Gang's running bit is playful spy-movie-style meme dead drops. "
        "Treat it as obvious fiction and joke about the memes, not real espionage."
    ),
    r"\bthugbone_?\b": (
        "Thugbone's chat cues are exaggerated gym talk and DJ sets with house "
        "and R&B. Tease the over-the-top stories warmly."
    ),
}


def profile_prompt(user_id: str) -> str:
    """Return only the profile associated with a verified Twitch numeric ID."""
    profile = PROFILES.get(str(user_id))
    return profile["prompt"] if profile else ""


def public_profile_reference(question: str) -> str:
    """Return the public chat-lore cue, never private profile details."""
    import re

    if re.search(r"\bsaeed(?:\s*msr|\s+abbas)?\b", question, re.I):
        return _PUBLIC_SAEED_REFERENCE
    for pattern, reference in _PUBLIC_NAME_CUES.items():
        if re.search(pattern, question, re.I):
            return reference
    return ""
