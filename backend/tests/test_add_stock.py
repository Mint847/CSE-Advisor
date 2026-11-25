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
