"""Private, manually supplied TASE historical index closes. Never used for chat."""
import csv
from datetime import date, datetime
import io
import math
import re
from zoneinfo import ZoneInfo

from market import _event_window

LABELS = {"TA35.TA": "TA-35", "TA90.TA": "TA-90", "TA-BANKS.TA": "TA Banks-5"}
MAX_BYTES = 56 * 1024


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS rr_tase_private_closes(
        symbol TEXT NOT NULL, session TEXT NOT NULL, close REAL NOT NULL,
        imported_at TEXT NOT NULL, PRIMARY KEY(symbol, session))""")


def _symbol(symbol):
    if symbol not in LABELS:
        raise ValueError("Unsupported TASE symbol")
    return symbol


def _header(value):
    return " ".join(value.lstrip("\ufeff").strip().casefold().split())


def _date(value):
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            pass
    raise ValueError("Invalid session date")


def _price(value):
    value = value.strip()
    # Accept comma thousands separators only when grouped correctly.
    if not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", value):
        raise ValueError("Invalid closing price")
    price = float(value.replace(",", ""))
    if not math.isfinite(price) or not 0 < price <= 1_000_000_000:
        raise ValueError("Invalid closing price")
    return price


def _parse(text):
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_BYTES or "\x00" in text:
        raise ValueError("Invalid or oversized CSV/TSV")
    text = text.lstrip("\ufeff")
    candidates = []
    for delimiter in (",", "\t", ";"):
        try:
            rows = list(csv.reader(io.StringIO(text), delimiter=delimiter, strict=True))
        except csv.Error:
            continue
        for index, row in enumerate(rows[:30]):
            names = [_header(cell) for cell in row]
            date_cols = [i for i, name in enumerate(names) if name in ("date", "session date")]
            close_cols = [i for i, name in enumerate(names)
                          if name in ("closing index price", "close", "closing price")]
            if len(date_cols) == len(close_cols) == 1:
                candidates.append((rows, index, date_cols[0], close_cols[0]))
                break
    if len(candidates) != 1:
        raise ValueError("Expected a unique Date and Closing Index Price header")
    rows, index, date_col, close_col = candidates[0]
    column_count = len(rows[index])
    result = {}
    today = datetime.now(ZoneInfo("Asia/Jerusalem")).date()
    for row in rows[index + 1:]:
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != column_count:
            raise ValueError("Historical row has an unexpected number of columns")
        day = _date(row[date_col])
        if day > today:
            raise ValueError("Future session date")
        price = _price(row[close_col])
        if day in result:
            raise ValueError("Duplicate session date")
        result[day] = price
    if not result:
        raise ValueError("No historical closes found")
    return result


def import_series(db, symbol, text):
    symbol = _symbol(symbol)
    values = _parse(text)
    stamp = datetime.now().astimezone().isoformat()
    with db:
        db.execute("DELETE FROM rr_tase_private_closes WHERE symbol=?", (symbol,))
        db.executemany("INSERT INTO rr_tase_private_closes(symbol,session,close,imported_at) "
                       "VALUES (?,?,?,?)",
                       [(symbol, day.isoformat(), price, stamp) for day, price in values.items()])
    return len(values)


def inventory(db):
    rows = db.execute("SELECT symbol,COUNT(*),MIN(session),MAX(session) "
                      "FROM rr_tase_private_closes GROUP BY symbol ORDER BY symbol").fetchall()
    return [(symbol, LABELS[symbol], count, first, last)
            for symbol, count, first, last in rows if symbol in LABELS]


def clear(db, symbol):
    with db:
        db.execute("DELETE FROM rr_tase_private_closes WHERE symbol=?", (_symbol(symbol),))


def study(db, event_date):
    if isinstance(event_date, datetime) or not isinstance(event_date, date):
        raise TypeError("event_date must be a date")
    result = []
    for symbol, label in LABELS.items():
        rows = db.execute("SELECT session,close FROM rr_tase_private_closes "
                          "WHERE symbol=? ORDER BY session", (symbol,)).fetchall()
        closes = {date.fromisoformat(day): price for day, price in rows}
        window = _event_window(closes, event_date)
        if window:
            session, before, day_change, after = window
            result.append((label, date.fromisoformat(session), before, day_change, after))
    return result
