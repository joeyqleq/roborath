"""Delayed market observations for contextual, non-causal reporting."""
import asyncio
from datetime import date, datetime, timedelta, timezone
import math
import re
import time
from zoneinfo import ZoneInfo

import httpx

SOURCE = "https://finance.yahoo.com/quote/TA35.TA/"
ENDPOINT = "https://query1.finance.yahoo.com/v8/finance/chart/TA35.TA"
CHART_BASE = "https://query1.finance.yahoo.com/v8/finance/chart/"
INSTRUMENTS = (
    ("TA35.TA", "TA-35", "pts"),
    ("TA90.TA", "TA-90", "pts"),
    ("TA-BANKS.TA", "TA Banks-5", "pts"),
    ("^GSPC", "S&P 500", "pts"),
    ("ILS=X", "USD/ILS", "ILS per USD"),
)


def market_question(text):
    return bool(re.fullmatch(r"\s*(?:markets?|market report)(?:\s+(?:1|5|20)(?:\s+(?:days?|sessions?))?)?[!? ]*",text,re.I)
                or re.search(r"\b(?:israeli? (?:stock )?markets?|tel aviv (?:stock )?markets?|ta[- ]?35|ta[- ]?90|ta[- ]?banks(?:[- ]?5)?|tase|tel aviv stock exchange|usd\s*/\s*ils)\b", text, re.I))


def regional_question(text):
    return bool(re.search(r"\b(?:israel\w*|netanyahu|eisenkot|gaza|palestin\w*|lebanon|hezbollah|iran)\b", text, re.I))


def _positive(value):
    if isinstance(value, bool):
        raise ValueError("Invalid price")
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError("Invalid price")
    return value


def _observation(payload, symbol, now):
    result = payload["chart"]["result"][0]
    meta = result["meta"]
    if meta["symbol"] != symbol:
        raise ValueError("Unexpected symbol")
    stamp = datetime.fromtimestamp(float(meta["regularMarketTime"]), timezone.utc)
    age = (now - stamp).total_seconds()
    if not -300 <= age <= 7 * 86400:
        raise ValueError("Stale observation")
    price = _positive(meta["regularMarketPrice"])
    # Compare with earlier daily closes. Daily timestamps can denote session
    # opens, so exclude the quote's UTC date even if its timestamp is earlier.
    previous = {}
    timestamps = result.get("timestamp") or []
    closes = (result.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    for ts, close in zip(timestamps, closes):
        try:
            day = datetime.fromtimestamp(float(ts), timezone.utc).date()
            if day < stamp.date():
                previous[day] = _positive(close)
        except (ValueError, TypeError, OverflowError, OSError):
            continue
    history = [previous[day] for day in sorted(previous, reverse=True)]
    changes = {}
    for n in (1, 5, 20):
        if len(history) >= n:
            changes[n] = (price / history[n - 1] - 1) * 100
    return price, stamp, changes


def _daily_closes(payload, symbol, now):
    result = payload["chart"]["result"][0]
    meta = result["meta"]
    if meta["symbol"] != symbol:
        raise ValueError("Unexpected symbol")
    zone = ZoneInfo("Asia/Jerusalem" if symbol.endswith(".TA") else
                    "America/New_York" if symbol == "^GSPC" else "UTC")
    today = now.astimezone(zone).date()
    stamps = result.get("timestamp") or []
    closes = (result.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    values = {}
    for stamp, close in zip(stamps, closes):
        try:
            day = datetime.fromtimestamp(float(stamp), zone).date()
            if today - timedelta(days=731) <= day < today:
                values[day] = _positive(close)
        except (ValueError, TypeError, OverflowError, OSError):
            continue
    if not values or (today - max(values)).days > 7:
        return {}
    return values


def _event_window(closes, event_date):
    days = sorted(closes)
    if not days or event_date < days[0] or event_date > days[-1]:
        return None
    index = next((i for i, day in enumerate(days) if day >= event_date), None)
    if index is None or index < 1:
        return None

    def change(start, end):
        if start < 0 or end >= len(days):
            return None
        # Long gaps can indicate missing observations. Avoid reporting a
        # return across them as though every session were present.
        if any((days[i] - days[i - 1]).days > 7 for i in range(start + 1, end + 1)):
            return None
        return (closes[days[end]] / closes[days[start]] - 1) * 100

    if change(index - 1, index) is None:
        return None
    return (days[index].isoformat(), change(index - 6, index - 1),
            change(index - 1, index), change(index, index + 5))


def _compact(prefix, parts, suffix, limit):
    while parts:
        result = prefix + " | ".join(parts) + suffix
        if len(result.encode("utf-8")) <= limit:
            return result
        parts.pop()
    return ""


class MarketContext:
    def __init__(self, http):
        self.http = http
        self.cached = (0.0, {})
        self.lock = asyncio.Lock()
        self.history_cached = (0.0, {})
        self.history_lock = asyncio.Lock()

    async def _fetch(self, symbol):
        try:
            response = await self.http.get(
                CHART_BASE + symbol, params={"range": "3mo", "interval": "1d"},
                headers={"User-Agent": "Mozilla/5.0"}, timeout=3,
            )
            response.raise_for_status()
            return _observation(response.json(), symbol, datetime.now(timezone.utc))
        except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError, OverflowError, OSError, AttributeError):
            return None

    async def _panel(self):
        async with self.lock:
            if time.monotonic() < self.cached[0]:
                return self.cached[1]
            values = await asyncio.gather(*(self._fetch(s) for s, _, _ in INSTRUMENTS))
            panel = {s: v for (s, _, _), v in zip(INSTRUMENTS, values) if v is not None}
            self.cached = (time.monotonic() + (600 if panel else 60), panel)
            return panel

    @staticmethod
    def _line(symbol, label, unit, observation, extended=False):
        price, stamp, changes = observation
        digits = 4 if symbol == "ILS=X" else 2
        parts = [f"{label} {price:,.{digits}f} {unit}"]
        for n in ((1, 5, 20) if extended else (1,)):
            if n in changes:
                parts.append(f"{n} prior sessions: {changes[n]:+.2f}%")
        parts.append(f"as of {stamp:%Y-%m-%d %H:%M UTC}")
        return ", ".join(parts)

    async def quote(self):
        panel = await self._panel()
        if "TA35.TA" not in panel:
            return ""
        symbol, label, unit = INSTRUMENTS[0]
        return self._line(symbol, label, unit, panel[symbol]) + " (delayed)"

    async def brief(self):
        panel = await self._panel()
        if not panel:
            return ""
        lines = [self._line(s, label, unit, panel[s], True)
                 for s, label, unit in INSTRUMENTS if s in panel]
        missing = [label for s, label, _ in INSTRUMENTS if s not in panel]
        if missing:
            lines.append("Unavailable: " + ", ".join(missing))
        return ("Delayed market data (Yahoo Finance). Changes compare the latest quote with "
                "the indicated prior daily closes, so the latest session may be incomplete. "
                + " | ".join(lines)
                + ". Market moves alone cannot establish causes or predict war or elections.")

    async def context(self):
        panel = await self._panel()
        parts = []
        for symbol, label in (("TA35.TA", "TA-35"), ("ILS=X", "USD/ILS")):
            if symbol in panel:
                price, stamp, changes = panel[symbol]
                change = f" {changes[1]:+.1f}%" if 1 in changes else ""
                parts.append(f"{label} {price:.2f}{change} {stamp:%m-%d}")
        return _compact("Yahoo delayed: ", parts, "; cause unknown.", 118)

    async def persist(self, db):
        panel = await self._panel()
        checked = datetime.now(timezone.utc).timestamp()
        # Refresh atomically in the caller's connection.
        with db:
            db.execute("DELETE FROM rr_market_cache")
            for symbol, label, _ in INSTRUMENTS:
                if symbol in panel:
                    price, stamp, changes = panel[symbol]
                    db.execute("INSERT INTO rr_market_cache "
                               "(symbol,label,price,stamp,daily,weekly,monthly,checked) "
                               "VALUES (?,?,?,?,?,?,?,?)",
                               (symbol, label, price, stamp.timestamp(), changes.get(1),
                                changes.get(5), changes.get(20), checked))

    async def chat(self, window=1):
        if window not in (1, 5, 20):
            raise ValueError("window must be 1, 5 or 20")
        panel = await self._panel()
        parts = []
        for symbol, label, _ in INSTRUMENTS:
            if symbol not in panel:
                continue
            price, stamp, changes = panel[symbol]
            change = f" {changes[window]:+.1f}%" if window in changes else " n/a"
            digits = 4 if symbol == "ILS=X" else 2
            parts.append(f"{label} {price:.{digits}f}{change} {stamp:%m-%d}")
        return _compact(f"Yahoo delayed {window} sessions: ", parts, "", 270)

    async def _history(self, symbol):
        try:
            response = await self.http.get(
                CHART_BASE + symbol, params={"range": "2y", "interval": "1d"},
                headers={"User-Agent": "Mozilla/5.0"}, timeout=5,
            )
            response.raise_for_status()
            return _daily_closes(response.json(), symbol, datetime.now(timezone.utc))
        except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError,
                OverflowError, OSError, AttributeError):
            return {}

    async def study(self, event_date: date):
        if isinstance(event_date, datetime) or not isinstance(event_date, date):
            raise TypeError("event_date must be a date")
        if event_date > datetime.now(timezone.utc).date():
            return []
        async with self.history_lock:
            if time.monotonic() >= self.history_cached[0]:
                histories = await asyncio.gather(*(self._history(s) for s, _, _ in INSTRUMENTS))
                self.history_cached = (time.monotonic() + (600 if any(histories) else 60),
                                       dict(zip((s for s, _, _ in INSTRUMENTS), histories)))
            histories = self.history_cached[1]
        rows = []
        for symbol, label, _ in INSTRUMENTS:
            result = _event_window(histories.get(symbol, {}), event_date)
            if result:
                rows.append((label, *result))
        return rows
