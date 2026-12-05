"""The value study finds a planted edge and does not find one in noise; snapshots for the screener."""
import random
from datetime import date, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import value_study as V
from cse_advisor.db import AnnualFigure, Base, ListedMeta, MacroDaily, MarketClose, MarketDaily


def build(planted: bool, seed: int = 1):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng, expire_on_commit=False)()
    rnd = random.Random(seed)
    days = [date(2012, 6, 1) + timedelta(days=7 * i) for i in range(0, 52 * 14)]
    for d in days:
        s.add(MarketDaily(date=d, aspi=1000.0))
        if d.weekday() == 4:
            s.add(MacroDaily(code="lk_tbill_3m", date=d, close=9.0))
    for k in range(40):
        sym = f"C{k:02d}.N0000"
        s.add(ListedMeta(symbol=sym, name=sym, sector="Process Industries", industry="Textiles"))
        y_fcf = {}
        for y in range(2005, 2026):
            f = rnd.uniform(-50, 150)
            y_fcf[y] = f
            s.add(AnnualFigure(symbol=sym, fy_end=date(y, 12, 31), revenue=1000 + 30 * (y - 2005), net_income=100.0, eps=1.0, fcf=f))
        price = 10.0
        for d in days:
            # each 30 June the next year's move: with an edge, high free cash flow (last three known years) does better
            if d.month == 6 and d.day <= 7 and d.year >= 2013:
                known = [y_fcf[y] for y in range(d.year - 3, d.year)]
                tilt = (sum(known) / 3 - 50) / 100 * 0.4 if planted else 0.0
                price *= 1 + tilt + rnd.uniform(-0.1, 0.1)
            s.add(MarketClose(symbol=sym, date=d, close=price, volume=1e6, source="tv"))
    s.commit()
    return s


def test_a_planted_free_cash_flow_edge_is_found():
    s = build(planted=True)
    out = V.summarise(V.observations(s))
    fy = out["tests"]["fcf_yield"]["all"]
    assert fy["years"] >= 10 and fy["spread"] > 0.1 and fy["t"] >= 2 and fy["held"]
    assert any("Free cash flow yield" in x and "Held by the study's test" in x for x in out["verdict"])


def test_noise_is_not_an_edge():
    s = build(planted=False, seed=7)
    out = V.summarise(V.observations(s))
    assert not out["tests"]["fcf_yield"]["all"]["held"]
    assert not out["tests"]["mos"]["all"].get("held", False)


def test_only_figures_out_by_then_are_used():
    s = build(planted=False)
    df = V.observations(s)
    first = df[df["year"] == 2013]
    assert len(first) == 40                                     # FY2012 is out by 30 June 2013 (+150 days); FY2013 is not
    assert set(df["profile"]) == {"capital_heavy"}
