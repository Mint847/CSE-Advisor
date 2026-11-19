"""The earnings card and signal (stages R1-R2): the two analyst cards (@DANUKALIVE, 10 Nov 2026) reproduced to the cent,
the signal rules, and the whole snapshot on a small database."""
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor.analysis import earnings as E
from cse_advisor.analysis.eps_reader import q_back
from cse_advisor.db import Base, EarningsCompany, EarningsQuarter, FinancialReport, ListedMeta, MarketClose

DEC25, MAR26, JUN26, SEP26 = date(2025, 12, 31), date(2026, 3, 31), date(2026, 6, 30), date(2026, 9, 30)


def r2(x):
    return round(x + 1e-9, 2)


# ---------------------------------------------------------------- the analysts' cards, exactly
@pytest.mark.parametrize("eps,price,ttm,fwd,pe,values,increases,qoq", [
    # ASHO.N: 197.19 / 325.24 / 257.93 / 281.02 at 2,991.50
    ([197.19, 325.24, 257.93, 281.02], 2991.50, 1061.38, 1145.21, 2.82, [3227.77, 3435.63, 4580.84], [8, 15, 53], 9),
    # SMOT.N: 89.43 / 136.37 / 117.35 / 126.51 at 1,559.00
    ([89.43, 136.37, 117.35, 126.51], 1559.00, 469.66, 506.74, 3.32, [1682.08, 2026.96, 2533.70], [8, 30, 63], 8),
])
def test_the_analyst_cards_to_the_cent(eps, price, ttm, fwd, pe, values, increases, qoq):
    h = dict(zip((DEC25, MAR26, JUN26, SEP26), eps))
    c = E.card(h, SEP26, price)
    assert c["complete"] and r2(c["ttm"]) == ttm and r2(c["fwd_ttm"]) == fwd and r2(c["pe"]) == pe and round(c["qoq"] * 100) == qoq
    grid = E.value_grid(c["fwd_ttm"], price, c["pe"], [])
    assert [g["label"] for g in grid] == ["Current P/E", "P/E", "P/E"]
    assert [r2(g["value"]) for g in grid] == values
    assert [round(g["increase"] * 100) for g in grid] == increases


def test_value_steps_above_pe_10_and_extra_rows():
    grid = E.value_grid(10.0, 100.0, 19.36, [("Sector median P/E", 13.7), ("Market P/E", 19.36)])
    assert [g["per"] for g in grid] == [19.36, 20.0, 25.0, 13.7]          # duplicate of the current P/E dropped
    assert E.value_grid(-1.0, 100.0, None, []) == []


def test_incomplete_quarters_and_growth_from_a_loss():
    assert E.card({SEP26: 1.0, JUN26: 1.0, DEC25: 1.0}, SEP26, 10.0) == {"complete": False, "reason": "missing quarter 2026-03-31"}
    assert E.growth(0.5, -1.0) == pytest.approx(1.5) and E.growth(1, 0) is None
    assert E.pct_text(82.3) == "up from a very small base" and E.pct_text(0.49) == "+49%"


def test_quarter_labels_follow_the_financial_year():
    assert E.quarter_label(SEP26, 3) == {"label": "JUL-SEP 26", "fiscal": "Q2 FY26/27"}
    assert E.quarter_label(MAR26, 3) == {"label": "JAN-MAR 26", "fiscal": "Q4 FY25/26"}
    assert E.quarter_label(SEP26, 12) == {"label": "JUL-SEP 26", "fiscal": "Q3 FY2026"}


# ---------------------------------------------------------------- the signal
def eight(latest_four, year_before):
    qs = [q_back(SEP26, i) for i in range(7, -1, -1)]
    return dict(zip(qs, year_before + latest_four))


VAL = {"ref_pe": 10.0, "ref_label": "the sector median"}


@pytest.mark.parametrize("four,before,grade", [
    ([10, 11, 12, 13], [8, 8, 8, 9], "STRONG BEAT"),           # +44% YoY, up on last quarter, TTM growing
    ([10, 11, 14, 13], [8, 8, 8, 9], "BEAT"),                  # +44% but down on last quarter: not STRONG
    ([10, 11, 12, 10], [8, 8, 8, 9], "BEAT"),                  # +11%
    ([10, 11, 12, 9.5], [8, 8, 8, 9], "IN LINE"),
    ([10, 11, 12, 7], [8, 8, 8, 9], "MISS"),
    ([10, 11, 12, -1], [8, 8, 8, 9], "LOSS"),
    ([-3, -2, -1, 2], [8, 8, 8, -1], "TURNAROUND"),
])
def test_grades(four, before, grade):
    c = E.card(eight(four, before), SEP26, 100.0)
    assert E.signal(c, "verified", VAL, None)["grade"] == grade


def test_valuation_reaction_rank_and_label():
    c = E.card(eight([10, 11, 12, 13], [8, 8, 8, 9]), SEP26, 100.0)       # forward TTM 49: forward P/E 2.04
    sig = E.signal(c, "verified", VAL, {"change": 0.02, "base_date": "2026-11-10", "sessions": 1, "volume_ratio": 3.0})
    assert sig["valuation"] == "CHEAP" and sig["reaction"] == "NOT YET PRICED" and sig["rank"] == 100
    assert sig["label"] == "STRONG BEAT · CHEAP · NOT YET PRICED"
    sig = E.signal(c, "verified", {"ref_pe": 2.0, "ref_label": "x"}, {"change": 0.2, "base_date": "d", "sessions": 3, "volume_ratio": None})
    assert sig["valuation"] == "FAIR" and sig["reaction"] == "ALREADY MOVED" and sig["rank"] == 65


def test_an_unconfirmed_figure_is_never_graded():
    c = E.card(eight([10, 11, 12, 13], [8, 8, 8, 9]), SEP26, 100.0)
    sig = E.signal(c, "unverified", VAL, None)
    assert sig["gradable"] is False and sig["grade"] is None and "confirmed" in sig["why"]


def test_profit_far_ahead_of_revenue_is_flagged():
    c = E.card(eight([10, 11, 12, 18], [8, 8, 8, 9]), SEP26, 100.0)
    assert any("one-off" in n for n in E.signal(c, "verified", VAL, None, revenue_yoy=0.02)["notes"])


# ---------------------------------------------------------------- the whole snapshot
@pytest.fixture()
def S():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    E._peers.update(at=0.0, key=None, data=None)
    return sessionmaker(bind=eng, expire_on_commit=False)


def test_snapshot_of_asho(S):
    asho = [27.0806, 90.9072, 134.2764, 170.573, 134.5627, 188.7897, 197.1883, 325.2386, 257.9286, 281.02]     # Jun-24 .. Sep-26
    with S.begin() as s:
        s.add(ListedMeta(symbol="ASHO.N0000", name="Lanka Ashok Leyland", sector="Consumer Durables"))
        s.add(EarningsCompany(symbol="ASHO.N0000", name="LANKA ASHOK LEYLAND PLC"))
        for i, v in enumerate(asho):
            p = q_back(SEP26, len(asho) - 1 - i)
            s.add(EarningsQuarter(symbol="ASHO.N0000", period_end=p, eps=v, source="pdf" if p == SEP26 else "tv", status="verified",
                                  released_at=datetime(2026, 11, 10, 15, 24) if p == SEP26 else None, report_id=53486 if p == SEP26 else None))
        s.add(FinancialReport(id=53486, symbol="ASHO.N0000", kind="quarterly", title="Interim Financial Statements for the Quarter ended 30th September 2026",
                              path="cmt/x.pdf", uploaded=datetime(2026, 11, 10, 15, 24), eps_status="verified"))
        s.add(FinancialReport(id=1, symbol="ASHO.N0000", kind="annual", title="Annual Report 2025/26", path="a", period_date=datetime(2026, 3, 31)))
        for d, c, v in ((date(2026, 11, 7), 2700.0, 300), (date(2026, 11, 10), 2991.5, 3051), (date(2026, 11, 11), 3159.0, 10247)):
            s.add(MarketClose(symbol="ASHO.N0000", date=d, close=c, volume=v, source="cse"))
    with S() as s:
        o = E.snapshot(s, "ASHO.N0000")
    c = o["card"]
    assert o["available"] and o["latest"]["label"] == "JUL-SEP 26" and o["latest"]["fiscal"] == "Q2 FY26/27" and not o["fy_assumed"]
    assert r2(c["ttm"]) == 1061.38 and r2(c["fwd_ttm"]) == 1145.21 and o["price"]["price"] == 3159.0
    # statement at 15:24, after the 14:30 close: the market first reacted on 11 Nov, from the 10 Nov close
    assert o["reaction"]["base_date"] == "2026-11-10" and o["reaction"]["change"] == pytest.approx(3159 / 2991.5 - 1)
    assert o["signal"]["grade"] == "STRONG BEAT" and o["signal"]["reaction"] == "MOVING"
    assert o["card_quarters"][-1]["url"] == "https://cdn.cse.lk/cmt/x.pdf"
    assert any("TradingView normally confirms" in q for q in o["quality"])


def test_snapshot_says_when_a_newer_statement_could_not_be_read(S):
    with S.begin() as s:
        for i in range(8):
            s.add(EarningsQuarter(symbol="LPL.N0000", period_end=q_back(JUN26, i), eps=0.05, source="tv", status="verified"))
        s.add(FinancialReport(id=53561, symbol="LPL.N0000", kind="quarterly", title="Interim Financial Statements for the Quarter ended 30th September 2026",
                              path="p.pdf", uploaded=datetime(2026, 11, 11, 16, 58), eps_status="unreadable"))
    with S() as s:
        o = E.snapshot(s, "LPL.N0000")
    assert o["pending_statement"]["label"] == "JUL-SEP 26" and "scanned" in o["quality"][0]
    assert E.snapshot(S(), "NONE.N0000")["available"] is False


def test_bulk_figures_and_eqs_fields(S):
    from cse_advisor import eqs
    with S.begin() as s:
        for sym, base, px in (("AAA.N0000", 1.0, 10.0), ("BBB.N0000", 2.0, 100.0)):
            s.add(ListedMeta(symbol=sym, name=sym, sector="Finance"))
            for i in range(8):
                s.add(EarningsQuarter(symbol=sym, period_end=q_back(SEP26, i), eps=base * (2.0 if i == 0 else 1.0), source="tv", status="verified"))
            s.add(MarketClose(symbol=sym, date=date(2026, 11, 11), close=px, source="cse"))
    with S() as s:
        b = E.bulk(s)
    a = b["AAA.N0000"]
    assert a["ttm"] == 5.0 and a["pe"] == 2.0 and a["yoy_q"] == 1.0 and a["grade"] == "STRONG BEAT" and a["label"] == "JUL-SEP 26"
    rows = [{"symbol": k, "earn": v} for k, v in b.items()]
    out = eqs.run(rows, {"filters": [{"field": "e_grade", "op": "is", "value": "STRONG BEAT"}, {"field": "pe", "op": "<", "value": 5}],
                         "sort": {"field": "eps_yoy", "dir": "desc"}})
    assert [r["symbol"] for r in out["rows"]] == ["AAA.N0000"] and out["rows"][0]["values"]["eps_yoy"] == 100.0


def test_statement_after_the_close_waits_for_the_next_session(S):
    with S.begin() as s:
        s.add(MarketClose(symbol="X.N0000", date=date(2026, 11, 11), close=50.0, volume=100, source="cse"))
    with S() as s:
        r = E.reaction(s, "X.N0000", datetime(2026, 11, 11, 16, 58))
    assert r["waiting"] and r["change"] is None and r["base_date"] == "2026-11-11"
    assert E.signal(E.card(eight([10, 11, 12, 13], [8, 8, 8, 9]), SEP26, 100.0), "verified", VAL, r)["reaction"] is None
