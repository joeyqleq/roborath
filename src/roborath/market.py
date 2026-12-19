"""Delayed TA-35 quote for sourced market context."""
from datetime import datetime, timezone
import math
import re
import time

import httpx

SOURCE = "https://finance.yahoo.com/quote/TA35.TA/"
ENDPOINT = "https://query1.finance.yahoo.com/v8/finance/chart/TA35.TA"


def market_question(text):
    return bool(re.search(r"\b(?:ta[- ]?35|tase|tel aviv stock exchange)\b", text, re.I))


def regional_question(text):
    return bool(re.search(r"\b(?:israel\w*|netanyahu|eisenkot|gaza|palestin\w*|lebanon|hezbollah|iran)\b", text, re.I))


class MarketContext:
    def __init__(self, http):
        self.http = http
        self.cached = (0.0, "")

    async def quote(self):
        if time.monotonic() < self.cached[0]:
            return self.cached[1]
        quote = ""
        try:
            response = await self.http.get(ENDPOINT, params={"range": "5d", "interval": "1d"},
                                           headers={"User-Agent": "Mozilla/5.0"}, timeout=3)
            response.raise_for_status()
            meta = response.json()["chart"]["result"][0]["meta"]
            if meta["symbol"] != "TA35.TA":
                raise ValueError("Unexpected index")
            stamp = datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc)
            price = float(meta["regularMarketPrice"])
            change = float(meta["regularMarketChangePercent"])
            age = (datetime.now(timezone.utc) - stamp).total_seconds()
            if not (math.isfinite(price) and price > 0 and math.isfinite(change) and -300 <= age <= 7*86400):
                raise ValueError("Invalid or stale quote")
            quote = f"TA-35 {price:,.2f} pts ({change:+.2f}%) as of {stamp:%Y-%m-%d %H:%M UTC}, delayed"
        except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError, OverflowError, OSError):
            pass
        self.cached = (time.monotonic() + (600 if quote else 60), quote)
        return quote
