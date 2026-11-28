"""Adding a stock: a failed history download (the CSE not answering, the database busy) keeps the stock and retries in
the background instead of failing the add with a 500 (seen on the Pi, 24 Nov 2026)."""
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import accounts, ingest
from cse_advisor.db import Base, Security, WatchlistItem


@pytest.fixture()
def S(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    Ses = sessionmaker(bind=eng, expire_on_commit=False)
    monkeypatch.setattr(ingest, "SessionLocal", Ses)                 # never the real database
    monkeypatch.setattr(ingest, "resolve_symbol", lambda q: "MEL.N0000")
    monkeypatch.setattr(ingest, "upsert_security", lambda s, sym: s.merge(Security(symbol=sym, cse_id=1, name="GREENTECH ENERGY PLC")))
    return Ses


def test_a_failed_download_keeps_the_stock_and_retries(S, monkeypatch):
    def boom(s, sec):
        raise RuntimeError("database is locked")
    retried = []
    monkeypatch.setattr(ingest, "backfill_history", boom)
    monkeypatch.setattr(ingest, "retry_history_async", lambda sym: retried.append(sym))
    assert ingest.add_to_watchlist("MEL", "u") == "MEL.N0000"
    assert retried == ["MEL.N0000"]
    with S() as s:
        assert s.scalar(select(WatchlistItem.symbol).where(WatchlistItem.user_id == "u")) == "MEL.N0000"
        assert "MEL.N0000" in accounts.watchlist_symbols(s, "u")


def test_the_retry_loads_history_then_analyses(S, monkeypatch):
    with S.begin() as s:
        s.add(Security(symbol="MEL.N0000", cse_id=1, name="GREENTECH ENERGY PLC"))
    calls = {"n": 0}
    def flaky(s, sec):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("timed out")
        return 250
    analysed = []
    from cse_advisor import engine as eng
    monkeypatch.setattr(ingest, "backfill_history", flaky)
    monkeypatch.setattr(eng, "analyze_symbol", lambda s, sym: analysed.append(sym))
    waits: list[int] = []
    assert ingest.retry_history("MEL.N0000", delays=(60, 120, 240), sleep=waits.append) is True
    assert waits == [60, 120] and analysed == ["MEL.N0000"]


def test_the_retry_gives_up_quietly(S, monkeypatch):
    with S.begin() as s:
        s.add(Security(symbol="MEL.N0000", cse_id=1, name="GREENTECH ENERGY PLC"))
    monkeypatch.setattr(ingest, "backfill_history", lambda s, sec: (_ for _ in ()).throw(RuntimeError("down")))
    assert ingest.retry_history("MEL.N0000", delays=(1, 1), sleep=lambda w: None) is False


def test_a_zero_price_bar_is_ignored_and_the_stock_still_analyses(monkeypatch):
    """MEL had one TradingView bar (2018-09-19) with open and low 0: log(0) crashed every engine, so the stock stayed
    'pending' for ever (25 Nov 2026)."""
    import datetime as dt
    from cse_advisor import engine as eng
    from cse_advisor.db import PriceDaily
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(e)
    Ses = sessionmaker(bind=e, expire_on_commit=False)
    with Ses.begin() as s:
        for i in range(30):
            d = dt.date(2018, 9, 1) + dt.timedelta(days=i)
            bad = d == dt.date(2018, 9, 19)
            s.add(PriceDaily(symbol="MEL.N0000", date=d, open=0.0 if bad else 2.0, high=1.9 if bad else 2.1, low=0.0 if bad else 1.9,
                             close=1.9 if bad else 2.0, volume=1000.0, turnover=2000.0, open_estimated=False, source="tv_adj"))
    with Ses() as s:
        df = eng.load_prices(s, "MEL.N0000")
    assert len(df) == 29 and (df[["open", "high", "low", "close"]] > 0).all().all()
