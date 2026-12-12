"""Opt-in Google Trends interest lookup through SerpApi."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import os
import re

import httpx

_COUNTRIES = {
    "israel": "IL", "united states": "US", "usa": "US", "united kingdom": "GB",
    "uk": "GB", "canada": "CA", "lebanon": "LB", "uae": "AE",
    "united arab emirates": "AE", "australia": "AU", "france": "FR",
    "germany": "DE", "finland": "FI", "denmark": "DK", "ukraine": "UA",
}
_SIGNAL = re.compile(
    r"\b(?:searched|search(?:es|ed)? for|google trends|search interest|search volume)\b", re.I
)
_ASK = re.compile(
    r"\b(?:is|was|has|have|did|check|tell me|find out|see)\b.{0,90}"
    r"\b(?:searched|search(?:es|ed)? for|google trends|search interest|search volume)\b"
    r"|\b(?:search(?:ed)? for|google trends)\b.{0,90}\b(?:name|username|nickname|in .{2,30})\b",
    re.I,
)


@dataclass(frozen=True)
class TrendsRequest:
    term: str
    geo: str
    start: date
    end: date


def is_trends_question(question: str) -> bool:
    return bool(_SIGNAL.search(question) and _ASK.search(question))


def parse_request(question: str, default_term: str, today: date | None = None) -> TrendsRequest | None:
    """Parse an explicit Trends question; use the authenticated sender only for self-reference."""
    if not is_trends_question(question):
        return None
    today = today or datetime.now(timezone.utc).date()
    geo = "IL"
    country_match = re.search(r"\bin\s+([a-z][a-z ]{1,24}?)(?=\s+(?:during|over|for|in the last|in last|last|past|from|between)\b|[?.!,]|$)", question, re.I)
    if country_match:
        country = " ".join(country_match[1].casefold().split())
        if country not in _COUNTRIES:
            return None
        geo = _COUNTRIES[country]

    days = 60
    range_match = re.search(r"\b(?:last|past)\s+(\d{1,3})\s+days?\b", question, re.I)
    if range_match:
        days = max(1, min(365, int(range_match[1])))
    else:
        month_match = re.search(r"\b(?:last|past)\s+(\d{1,2})\s+months?\b", question, re.I)
        if month_match:
            days = max(1, min(365, int(month_match[1]) * 30))
    start, end = today - timedelta(days=days-1), today

    # Explicit quoted term has priority and safely supports real names and alternate handles.
    explicit = re.search(r"""\b(?:search(?:ed)? for|searched|search interest for)\s+["']([^"']{1,100})["']""", question, re.I)
    term = explicit[1].strip() if explicit else ""
    active = re.search(r"\b(?:did|do|does|have|has)\s+(?:people|anyone|someone|anybody|users)\s+(?:ever\s+)?search(?:ed)?\s+for\s+(.+?)(?=\s+(?:in|during|over|for the last)\b|[?!]|$)", question, re.I)
    if active and not term:
        term = active[1].strip(" \"'")
        if term.casefold() in {"my name", "my username", "my nickname", "me"}:
            term = default_term
    if not term:
        match = re.search(
            r"\b(?:is|was|has|have|did)\s+(.{1,70}?)\s+"
            r"(?:being\s+)?(?:searched|search(?:es|ed)? for)\b", question, re.I
        )
        if match:
            candidate = match[1].strip()
            if re.fullmatch(r"(?:my|his|her|their)\s+(?:username|nickname|name)(?:\s+been)?", candidate, re.I):
                candidate = ""
            if candidate and candidate.casefold() not in {"this name", "that name"}:
                term = candidate.strip(" ?.,\"\'")
    if not term:
        if not default_term or not re.fullmatch(r"[a-zA-Z0-9_]{2,25}", default_term):
            return None
        term = default_term
    term = re.sub(r"\s+(?:in|during|over|for|last|past)\s+.*$", "", term, flags=re.I).strip()
    if not term or len(term) > 100:
        return None
    return TrendsRequest(term=term, geo=geo, start=start, end=end)


def _reportable_signal(payload: dict) -> bool | None:
    if payload.get("error") or payload.get("search_metadata", {}).get("status") not in (None, "Success"):
        return None
    series = payload.get("interest_over_time", {}).get("timeline_data")
    if not isinstance(series, list):
        return None
    observed = False
    for point in series:
        values = point.get("values", []) if isinstance(point, dict) else []
        for value in values:
            if not isinstance(value, dict):
                continue
            score = value.get("extracted_value")
            if score is not None:
                observed = True
                if isinstance(score, (int, float)) and score > 0:
                    return True
    return False if observed else None


async def lookup_trends(request: TrendsRequest, http, api_key: str | None = None) -> str:
    """Return a careful binary reportable-signal answer or an explicit unavailable result."""
    key = api_key if api_key is not None else os.getenv("SERPAPI_API_KEY", "")
    if not key:
        return "Google Trends isn't connected yet; no search was run."
    params = {
        "engine": "google_trends",
        "q": request.term,
        "geo": request.geo,
        "date": f"{request.start.isoformat()} {request.end.isoformat()}",
        "data_type": "TIMESERIES",
        "api_key": key,
    }
    try:
        response = await http.get("https://serpapi.com/search.json", params=params, timeout=12)
        response.raise_for_status()
        signal = _reportable_signal(response.json())
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        return "Google Trends lookup is unavailable right now."
    period = f"{request.start.isoformat()} to {request.end.isoformat()}"
    if signal is True:
        return f"Yes: Google Trends shows reportable search interest for “{request.term}” in {request.geo}, {period}. This is a relative index, not a search count or evidence about who searched."
    if signal is False:
        return f"No reportable signal for “{request.term}” in {request.geo}, {period}. Low-volume terms can be suppressed, so this does not prove zero searches."
    return f"Insufficient Trends data for “{request.term}” in {request.geo}, {period}; that does not establish zero searches."
