"""Output contract for a human-readable, non-spamming Twitch chat assistant."""
from __future__ import annotations
import json
import html
import re
import unicodedata

# Conservative UTF-8 budget allows IRC command prefixes, reply tags and emoji.
MAX_IRC_BYTES = 420
URL = re.compile(r"https?://[^\s<>\])}]+", re.IGNORECASE)
COMMAND_PREFIX = re.compile(r"^\s*\x01")
_CONTROL_TAG = re.compile(
    r"</?\s*(?:think|analysis|tool_call|function_call|tool_calls|assistant|system|developer)\b|"
    r"<\|\s*/?\s*(?:think|analysis|tool_call|function_call|tool_calls|assistant|system|developer)\s*\|>",
    re.IGNORECASE,
)
_UNSAFE_CONTROL_TAG = re.compile(
    r"</?\s*(?:tool_call|function_call|tool_calls|assistant|system|developer)\b|"
    r"<\|\s*/?\s*(?:tool_call|function_call|tool_calls|assistant|system|developer)\s*\|>",
    re.IGNORECASE,
)
_REASONING_BLOCK = re.compile(r"^\s*<(think|analysis)>.*?</\1>\s*", re.IGNORECASE | re.DOTALL)


class UnsafeModelOutput(ValueError):
    """The upstream response is not safe to expose as a public answer."""


def validate_final_output(value) -> str:
    """Accept only plain assistant text, rejecting protocol/tool artifacts.

    Ordinary JSON is allowed and can be humanized below. Objects that represent
    tool calls (or tool-role messages) are rejected instead of flattened into chat.
    """
    if not isinstance(value, str):
        raise UnsafeModelOutput("assistant final content must be plain text")
    text = value.strip()
    if not text:
        raise UnsafeModelOutput("empty assistant final content")
    protocol_view = html.unescape(unicodedata.normalize("NFKC", text))
    protocol_view = "".join(c for c in protocol_view if unicodedata.category(c) != "Cf")
    if _UNSAFE_CONTROL_TAG.search(protocol_view):
        raise UnsafeModelOutput("model returned an internal control marker")
    candidate = protocol_view
    # Hermes and some compatible reasoning models put private deliberation in
    # a leading, explicitly closed block and the user-facing answer after it.
    # Strip only that complete leading block. Missing/empty final text and any
    # reasoning marker elsewhere still fail closed below.
    while match := _REASONING_BLOCK.match(candidate):
        candidate = candidate[match.end():]
    if not candidate.strip():
        raise UnsafeModelOutput("reasoning response omitted final content")
    if _CONTROL_TAG.search(candidate):
        raise UnsafeModelOutput("model returned an internal control marker")
    raw_candidate = text
    while match := _REASONING_BLOCK.match(raw_candidate):
        raw_candidate = raw_candidate[match.end():]
    if raw_candidate == text and candidate != protocol_view:
        # Encoded or compatibility-normalized tags were safely recognized in
        # the protocol view, so use its extracted final text to avoid leaking
        # the wrapper back onto the wire.
        raw_candidate = candidate
    fenced = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\n?```", candidate, flags=re.I | re.S)
    if fenced:
        candidate = fenced.group(1).strip()
    if candidate[:1] in "{[":
        try:
            payload = json.loads(candidate)
        except (ValueError, TypeError):
            payload = None
        def contains_tool_schema(item):
            if isinstance(item, dict):
                if ({"name", "arguments"} <= item.keys() or {"tool", "arguments"} <= item.keys()
                        or str(item.get("role", "")).casefold() == "tool"):
                    return True
                if "tool_calls" in item or "function_call" in item:
                    return True
                return any(contains_tool_schema(value) for value in item.values())
            if isinstance(item, list):
                return any(contains_tool_schema(value) for value in item)
            return False
        if contains_tool_schema(payload):
            raise UnsafeModelOutput("model returned a tool invocation")
        if payload is None and re.search(
                r"\{\s*[\"']?name[\"']?\s*:\s*[^,}]+,\s*[\"']?arguments[\"']?\s*:|"
                r"\{\s*[\"']?arguments[\"']?\s*:\s*[^,}]+,\s*[\"']?name[\"']?\s*:",
                candidate, re.I):
            raise UnsafeModelOutput("malformed structured tool invocation")
    if re.search(r"\b(?:tool[_\s]call|function[_\s]call)\b", protocol_view, re.I) and re.search(
            r"\b(?:arguments|search_tools)\b", protocol_view, re.I):
        raise UnsafeModelOutput("model returned tool-call syntax")
    return raw_candidate.strip()

def utf8_clip(text: str, budget: int = MAX_IRC_BYTES) -> str:
    """Clip by bytes, not characters; don't split Unicode multibyte sequences."""
    if budget < 4: raise ValueError("budget too small")
    text = str(text).strip()
    if len(text.encode("utf-8")) <= budget: return text
    raw = text.encode("utf-8")[: budget - len("...".encode())]
    return raw.decode("utf-8", "ignore").rstrip(" .,:;") + "..."

def humanize(text: str) -> str:
    """Remove Markdown/JSON scaffolding; preserve uncertainty and source text."""
    if not isinstance(text, str) or not text.strip():
        return "no answer available yet"
    text = validate_final_output(text)
    if text[:1] in ('{','['):
        try:
            data = json.loads(text)
            if isinstance(data,dict):
                fields = [data.get(k) for k in ("summary","answer","verdict","reason")]
                text = ". ".join(str(x) for x in fields if x)
                if not text: text = "result is available in the private report"
            elif isinstance(data,list):
                text = "; ".join(map(str,data[:3]))
        except (ValueError,TypeError): pass
    text = re.sub(r"```[a-z]*\n?|\n?```", "", text, flags=re.I)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 (\2)", text)
    text = re.sub(r"^\s*(?:[-*#]+|\d+\.)\s*", "", text, flags=re.M)
    text = re.sub(r"[\r\n\t ]+", " ", text).strip()
    return COMMAND_PREFIX.sub("", text)

def compress_for_chat(text: str, budget: int = MAX_IRC_BYTES) -> str:
    """Keep all replies single-line and bounded; source URL handling upstream."""
    text = humanize(text)
    if len(text.encode("utf-8")) > budget:
        # Clip only at word boundaries; informal replacements changed arbitrary
        # substrings (for example, "you" inside "young") and garbled answers.
        text = text.strip()
    return utf8_clip(text,budget)

def sentence_clip(text: str, budget: int = 365) -> str:
    """Prefer complete sentences over Twitch's confusing mid-word truncation."""
    clean = humanize(text)
    if len(clean.encode("utf-8")) <= budget:
        return clean
    links = URL.findall(clean)
    if links:
        # Preserve complete source URLs even when the prose must be shortened.
        suffix = " Sources: " + " ".join(links)
        if len(suffix.encode("utf-8")) >= budget:
            raise UnsafeModelOutput("source URLs exceed the response byte budget")
        body_budget = budget - len(suffix.encode("utf-8"))
        prose=URL.sub("",clean).strip()
        body = sentence_clip(prose, body_budget) if prose and body_budget >= 24 else ""
        return (body + suffix).strip()
    words = clean.split()
    compact = {"you":"u", "your":"ur", "too":"2", "and":"&"}
    shortened = " ".join(compact.get(word.casefold(), word) for word in words)
    if len(shortened.encode()) <= budget:
        return shortened
    sentences = re.split(r"(?<=[.!?])\s+", shortened)
    complete = ""
    for sentence in sentences:
        candidate = (complete + " " + sentence).strip()
        if len(candidate.encode()) > budget:
            break
        complete = candidate
    if complete:
        return complete
    # When a single long sentence has a complete opening clause, keep it.
    opening = re.split(r"[,;:]\s+|\s+[–—]\s+", shortened, maxsplit=1)[0]
    if len(opening.encode()) + 1 <= budget:
        return opening.rstrip(".") + "."
    fallback = "My answer ran over the chat limit."
    return fallback if len(fallback.encode()) <= budget else "Too long."


def without_raw_links(text: str, replacement: str = "[source link unavailable]") -> str:
    """Never expose long raw URLs in Twitch chat when shortener is unavailable."""
    clean = validate_final_output(text)
    def keep_short_link(match):
        url = match.group(0)
        try:
            from urllib.parse import urlsplit
            host = (urlsplit(url).hostname or "").casefold()
        except ValueError:
            host = ""
        # Preserve the short links generated by the configured citation
        # shortener; suppress arbitrary long source URLs that exceed chat limits.
        return url if host in {"is.gd", "bit.ly", "t.co", "tinyurl.com"} and len(url.encode("utf-8")) <= 64 else replacement
    return URL.sub(keep_short_link, clean)

def messages(text: str, capability: str, budget: int = MAX_IRC_BYTES) -> list[str]:
    """Produce one public message while preserving the source link."""
    if capability not in ("fact", "research", "security", "help"):
        raise ValueError("unknown response capability")
    return [sentence_clip(without_raw_links(humanize(text)), budget)]
