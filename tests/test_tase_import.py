from datetime import date, datetime, timedelta
import sqlite3

import pytest

import tase_import as tase


@pytest.fixture
def db():
    conn = sqlite3.connect(":memory:")
    tase.initialize(conn)
    yield conn
    conn.close()


def test_import_official_header_and_inventory(db):
    text = ('\ufeffTA-35 End of Day\n'
            'Date,Index Base Price,Index Opening Price,Closing Index Price,High,Low,Overall Market Cap (K ILS)\n'
            '02/01/2024,4100,4120,"4,255.37",4260,4100,12345\n'
            '03/01/2024,4255,4260,"4,280.10",4300,4250,12350\n')
    assert tase.import_series(db, "TA35.TA", text) == 2
    assert tase.inventory(db) == [("TA35.TA", "TA-35", 2, "2024-01-02", "2024-01-03")]
    assert db.execute("SELECT close FROM rr_tase_private_closes WHERE session='2024-01-02'").fetchone()[0] == 4255.37


def test_tsv_study_and_clear(db):
    start = date(2024, 1, 1)
    text = "Date\tClosing Index Price\n" + "".join(
        f"{start + timedelta(days=i)}\t{100 + i}\n" for i in range(20))
    assert tase.import_series(db, "TA90.TA", text) == 20
    rows = tase.study(db, start + timedelta(days=8))
    assert rows[0][0:2] == ("TA-90", start + timedelta(days=8))
    assert rows[0][2:] == pytest.approx(((107/102-1)*100, (108/107-1)*100, (113/108-1)*100))
    tase.clear(db, "TA90.TA")
    assert tase.inventory(db) == []


@pytest.mark.parametrize("text", [
    "", "Date,Close\n01/01/2024,NaN\n", "Date,Close\n01/01/2024,-2\n",
    "Date,Close\n01/01/2024,4,255.37\n", "Date,Close\n01/01/2024,10\n01/01/2024,11\n",
    "Date,Close\n31/02/2024,10\n", "Date,Close\n01/01/2099,10\n",
    "Date,Close\n01/01/2024,10\ninvalid,12\n", "Date,Close\n" + "x"*60000,
    "Date,Close,Close\n01/01/2024,10,12\n", "Date,Close\n01/01/2024,10\x00",
])
def test_bad_import_preserves_existing(db, text):
    tase.import_series(db, "TA35.TA", "Date,Close\n01/01/2024,123\n")
    with pytest.raises(ValueError):
        tase.import_series(db, "TA35.TA", text)
    assert tase.inventory(db)[0][2] == 1
    assert db.execute("SELECT close FROM rr_tase_private_closes").fetchone()[0] == 123


def test_symbol_and_date_validation(db):
    with pytest.raises(ValueError):
        tase.import_series(db, "OTHER", "Date,Close\n01/01/2024,10")
    with pytest.raises(ValueError):
        tase.clear(db, "OTHER")
    with pytest.raises(TypeError):
        tase.study(db, datetime.now())
