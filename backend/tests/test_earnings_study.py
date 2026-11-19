"""The earnings study (stage R5) on made-up data where the answer is known: entry at the first open the market could act
on, excess over the ASPI, grades known at the time, and the summary tables."""
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import earnings_study as ST
from cse_advisor.analysis.eps_reader import q_back
from cse_advisor.db import Base, EarningsQuarter, ListedMeta, MarketClose, MarketDaily


@pytest.fixture()
def S(monkeypatch, tmp_path):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    monkeypatch.setattr(ST, "SessionLocal", S)
    monkeypatch.setattr(ST, "FILE", tmp_path / "study.json")
    monkeypatch.setattr(ST, "START", date(2024, 1, 1))
    monkeypatch.setattr(ST, "MIN_N", 3)
    return S


def seed(S):
    days = pd.bdate_range("2023-06-01", "2026-06-30")
    rel = {}                                           # quarter end -> posting time (45 days later, 16:00: after the close)
    with S.begin() as s:
        for d in days:
            s.add(MarketDaily(date=d.date(), aspi=10000.0))            # a flat ASPI: excess = the stock's own return
        for sym, grow in (("UP.N0000", True), ("DOWN.N0000", False)):
            s.add(ListedMeta(symbol=sym, name=sym, sector="Finance"))
            px = 100.0
            q = q_back(date(2026, 3, 31), 0)
            quarters = [q_back(q, i) for i in range(12, -1, -1)]
            for i, p in enumerate(quarters):
                eps = (1.0 * 1.5 ** (i // 4)) if grow else (10.0 * 0.6 ** (i // 4))     # +50% / -40% on the same quarter a year before
                r = datetime.combine(p + timedelta(days=45), datetime.min.time()) + timedelta(hours=16)
                rel[(sym, p)] = r
                s.add(EarningsQuarter(symbol=sym, period_end=p, eps=eps, source="tv", status="verified", released_at=r))
            moves = {}
            for (sy, p), r in rel.items():
                if sy == sym:
                    nxt = days[days > pd.Timestamp(r.date())]
                    for k, d in enumerate(nxt[:20]):
                        moves[d] = 1.004 if grow else 0.996        # 20 sessions of drift after each result
            for d in days:
                px *= moves.get(d, 1.0)
                s.add(MarketClose(symbol=sym, date=d.date(), open=px, close=px, volume=1e6, source="tv"))


def test_events_and_summary_on_known_data(S):
    seed(S)
    df = ST.events()
    assert set(df["symbol"]) == {"UP.N0000", "DOWN.N0000"}
    up, down = df[df["symbol"] == "UP.N0000"], df[df["symbol"] == "DOWN.N0000"]
    assert set(up["grade"]) == {"STRONG BEAT"} and set(down["grade"]) == {"MISS"}
    # posted 16:00 (after the close): the entry is the next session's open, and the 20-session drift is captured
    one = up.iloc[0]
    assert pd.Timestamp(one["entry_date"]) > pd.Timestamp(one["released"][:10])
    assert one["x20"] == pytest.approx(1.004 ** 19 - 1, rel=0.05)                    # the entry day's own drift is in the open
    assert down["x20"].mean() < 0
    out = ST.summarise(df)
    g = {r["group"]: r for r in out["by_grade"]}
    assert g["STRONG BEAT"]["h20"]["mean"] > 0 > g["MISS"]["h20"]["mean"]
    assert out["all"]["h20"]["n"] == len(df.dropna(subset=["x20"]))
    assert any("Measurement of the past only" in x for x in out["verdict"])


def test_run_saves_and_reports_missing_prices(S):
    assert ST.run()["started"] is False and "price history" in ST.state["error"]
    seed(S)
    assert ST.run()["started"] and ST.saved()["events"] > 0
