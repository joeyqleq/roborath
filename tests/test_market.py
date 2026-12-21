import asyncio
from datetime import date, datetime, timezone, timedelta
import sqlite3

import httpx
import pytest

from market import MarketContext, _daily_closes, _event_window, _observation, market_question, regional_question


def payload(symbol="TA35.TA", stamp=None):
    stamp = stamp or datetime.now(timezone.utc)
    dates = [int((stamp - timedelta(days=n)).timestamp()) for n in range(25, -1, -1)]
    return {"chart": {"result": [{"meta": {"symbol": symbol,
        "regularMarketTime": int(stamp.timestamp()), "regularMarketPrice": 110},
        "timestamp": dates, "indicators": {"quote": [{"close": [100] * len(dates)}]}}]}}


def test_observation_returns_prior_daily_changes():
    now = datetime.now(timezone.utc)
    price, _, changes = _observation(payload(stamp=now), "TA35.TA", now)
    assert price == 110
    assert changes == pytest.approx({1: 10, 5: 10, 20: 10})


@pytest.mark.parametrize("days", [8, -1])
def test_reject_stale_or_future(days):
    now = datetime.now(timezone.utc)
    with pytest.raises(ValueError):
        _observation(payload(stamp=now - timedelta(days=days)), "TA35.TA", now)


def test_reject_wrong_symbol_and_nan():
    now = datetime.now(timezone.utc)
    data = payload()
    with pytest.raises(ValueError):
        _observation(data, "OTHER", now)
    data["chart"]["result"][0]["meta"]["regularMarketPrice"] = float("nan")
    with pytest.raises(ValueError):
        _observation(data, "TA35.TA", now)


def test_panel_partial_failure_and_cache():
    calls = []
    def respond(request):
        symbol = request.url.path.rsplit("/", 1)[-1]
        calls.append(symbol)
        if symbol == "TA90.TA":
            return httpx.Response(503)
        return httpx.Response(200, json=payload(symbol))
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            market = MarketContext(client)
            brief = await market.brief()
            assert "Unavailable: TA-90" in brief
            assert "20 prior sessions" in brief
            assert "cannot establish causes" in brief
            assert "TA-35" in await market.quote()
            context = await market.context()
            assert "TA-35" in context and "USD/ILS" in context
            assert len(context.encode()) <= 118
            chat = await market.chat(5)
            assert "TA-35" in chat and "S&P 500" in chat
            assert len(chat.encode()) <= 270
            db = sqlite3.connect(":memory:")
            db.execute("CREATE TABLE rr_market_cache(symbol TEXT PRIMARY KEY,label TEXT,price REAL,stamp REAL,daily REAL,weekly REAL,monthly REAL,checked REAL)")
            db.execute("INSERT INTO rr_market_cache(symbol) VALUES ('old')")
            await market.persist(db)
            rows = db.execute("SELECT symbol,daily,weekly,monthly FROM rr_market_cache").fetchall()
            assert len(rows) == 4
            assert all(row[0] != "old" and row[1] == pytest.approx(10) for row in rows)
            db.close()
    asyncio.run(run())
    assert len(calls) == 5


def test_all_fail_returns_empty_and_caches():
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(429)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            market = MarketContext(client)
            assert await market.brief() == ""
            assert await market.quote() == ""
    asyncio.run(run())
    assert len(calls) == 5


def test_question_detection():
    assert market_question("How is TASE doing?")
    assert regional_question("Israel election")
    assert not market_question("What is the weather?")
    for query in ("market", "market 5", "TA-90", "TA banks", "USD/ILS"):
        assert market_question(query)


def test_event_windows_and_missing_gaps():
    start = date(2025, 1, 1)
    closes = {start + timedelta(days=i): 100 + i for i in range(20)}
    event = start + timedelta(days=8)
    result = _event_window(closes, event)
    assert result[0] == event.isoformat()
    assert result[1:] == pytest.approx(((107 / 102 - 1) * 100,
                                        (108 / 107 - 1) * 100,
                                        (113 / 108 - 1) * 100))
    assert _event_window(closes, start - timedelta(days=1)) is None
    assert _event_window(closes, start + timedelta(days=18))[3] is None
    del closes[start + timedelta(days=7)]
    assert _event_window(closes, event)[2] == pytest.approx((108 / 106 - 1) * 100)
    for i in range(1, 8):
        closes.pop(start + timedelta(days=i), None)
    assert _event_window(closes, event) is None


def test_daily_closes_excludes_today_and_stale_data():
    now = datetime.now(timezone.utc)
    values = _daily_closes(payload(stamp=now), "TA35.TA", now)
    assert values and max(values) < now.astimezone(__import__("zoneinfo").ZoneInfo("Asia/Jerusalem")).date()
    with pytest.raises(ValueError):
        _daily_closes(payload(), "OTHER", now)
    assert not _daily_closes(payload(stamp=now - timedelta(days=20)), "TA35.TA", now)


def test_study_uses_history_cache_and_resolves_next_session():
    calls = []
    now = datetime.now(timezone.utc)
    def respond(request):
        calls.append(request)
        symbol = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json=payload(symbol, now))
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            market = MarketContext(client)
            event = (now - timedelta(days=10)).date()
            rows = await market.study(event)
            assert len(rows) == 5 and all(len(row) == 5 for row in rows)
            assert await market.study(event) == rows
            assert await market.study(now.date() + timedelta(days=1)) == []
    asyncio.run(run())
    assert len(calls) == 5
