"""A statement's quarter profit checked against EPS x shares (13 Dec 2026): DIST's Jul-Sep 2026 quarter had stored the
six-month profit (7.80 bn); HNB a nine-month total; CTC / SPEN figures in Rs mn / Rs '000. No network, no real database."""
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import earnings_data as E
from cse_advisor.db import Base, EarningsCompany, EarningsQuarter, FinancialReport, Preference

SHARES = 4.6e9                                     # DIST: about 4.6 bn shares (3.964 bn / 0.8618)


@pytest.fixture()
def S():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, expire_on_commit=False)


def dist_history(s):
    """DIST's TradingView quarters (net income, revenue, EPS), Sep 2025 - Jun 2026."""
    for p, ni, rev, eps in [(date(2025, 9, 30), 4.276e9, 13.84e9, 0.9296), (date(2025, 12, 31), 4.287e9, 14.86e9, 0.9319),
                            (date(2026, 3, 31), 3.938e9, 15.81e9, 0.8562), (date(2026, 6, 30), 3.964e9, 14.47e9, 0.8618)]:
        s.add(EarningsQuarter(symbol="DIST.N0000", period_end=p, eps=eps, net_income=ni, revenue=rev, source="tv", status="verified"))


# ---------------------------------------------------------------- the check
def test_dist_six_month_total_is_replaced_by_eps_times_shares():
    f = E.fit_figures(7.799758e9, 15.26e9, 0.8338, SHARES, 14.6e9)
    assert f["cause"] == "the 6-month total"
    assert f["net_income"] == pytest.approx(0.8338 * SHARES)                    # about 3.84 bn
    assert f["revenue"] == 15.26e9                                              # the revenue was the quarter's: kept
    assert "7,799.8 mn" in f["note"] and "6-month total" in f["note"] and f["statement_ni"] == 7.799758e9


@pytest.mark.parametrize("ni,cause", [(3 * 0.8338 * SHARES, "the 9-month total"), (0.8338 * SHARES / 1000, "a figure in Rs '000"),
                                      (0.8338 * SHARES / 1e6, "a figure in Rs mn"), (-0.8338 * SHARES, "a figure that doesn't match the EPS")])
def test_other_misfits_are_named(ni, cause):
    f = E.fit_figures(ni, None, 0.8338, SHARES, None)
    assert f["cause"] == cause and f["net_income"] == pytest.approx(0.8338 * SHARES)


def test_a_profit_that_fits_is_left_alone():
    for ni in (0.8338 * SHARES, 0.8338 * SHARES * 1.3, 0.8338 * SHARES * 0.75):    # within 35%: share issues, minorities, rounding
        f = E.fit_figures(ni, 15e9, 0.8338, SHARES, 14e9)
        assert f["note"] is None and f["net_income"] == ni and f["revenue"] == 15e9


def test_near_break_even_or_unknown_shares_cannot_be_checked():
    assert E.ni_fits(5e6, 0.001, SHARES) is None                                # EPS under 0.01: no anchor
    assert E.ni_fits(5e6, 0.5, None) is None
    assert E.fit_figures(5e6, 1e9, 0.004, SHARES, 1e9)["note"] is None


def test_a_cumulative_revenue_is_dropped_with_the_profit():
    f = E.fit_figures(2 * 0.8338 * SHARES, 29.7e9, 0.8338, SHARES, 14.6e9)      # both from the 6-month column
    assert f["revenue"] is None and "revenue was dropped" in f["note"]
    g = E.fit_figures(0.8338 * SHARES, 14_600, 0.8338, SHARES, 14.6e9)          # the profit fits, the revenue is in Rs '000
    assert g["revenue"] is None and g["net_income"] == pytest.approx(0.8338 * SHARES)


def test_implied_shares_from_tradingview_quarters_else_the_share_count(S):
    with S.begin() as s:
        dist_history(s)
        s.add(EarningsCompany(symbol="NEW.N0000", shares=1e6))
        assert E.implied_shares(s, "DIST.N0000") == pytest.approx(4.6e9, rel=0.01)
        assert E.implied_shares(s, "NEW.N0000") == 1e6 and E.implied_shares(s, "NONE.N0000") is None
        assert E.recent_revenue(s, "DIST.N0000", date(2026, 9, 30)) == pytest.approx(14.86e9)   # the middle of 13.84 14.47 14.86 15.81


# ---------------------------------------------------------------- where it is applied
def test_a_new_statement_with_the_six_month_profit_stores_the_quarter(S, monkeypatch):
    monkeypatch.setattr(E, "read_quarter_eps", lambda text, period, hist, **kw: {"eps": 0.8338, "status": "verified", "agree": 2, "note": None})
    # the old misread: the six-month column taken as the quarter's (the column check now catches it first; this is the backstop)
    monkeypatch.setattr(E, "extract_figures", lambda text, title, *a: {"fields": {"net_profit": 7.799758e9, "revenue": 15.26e9},
                                                                       "column": "Group · quarter", "columns": {"net_profit": "Group · quarter", "revenue": "Group · quarter"}})
    monkeypatch.setattr(E.cashflow_data, "read_report", lambda s, rep, text: None)
    with S.begin() as s:
        dist_history(s)
        rep = FinancialReport(id=1, symbol="DIST.N0000", kind="interim", title="Interim Financial Statements for the period ended 30th September 2026",
                              path="x.pdf", uploaded=datetime(2026, 11, 12, 16, 0))
        s.add(rep)
        s.flush()
        E.read_report(s, rep, text="x" * 3000)
        q = s.get(EarningsQuarter, s.query(EarningsQuarter.id).filter_by(symbol="DIST.N0000", period_end=date(2026, 9, 30)).scalar())
        assert q.eps == 0.8338 and q.net_income == pytest.approx(3.835e9, rel=0.01)
        assert q.detail["ni_basis"] == "eps_x_shares" and q.detail["statement_ni"] == 7.799758e9 and "6-month total" in q.check


def tv_row(values_eps, values_ni, latest):
    return {"name": "DIST.N0000", "description": "DIST PLC", "close": 50.0, "earnings_per_share_diluted_fq_h": values_eps, "net_income_fq_h": values_ni,
            "total_revenue_fq_h": [None] * len(values_eps), "total_shares_outstanding_fundamental": SHARES,
            "fiscal_period_end_current": int(datetime(latest.year, latest.month, latest.day, tzinfo=timezone.utc).timestamp())}


def test_tradingview_replaces_a_derived_or_misfit_profit(S):
    sep = date(2026, 9, 30)
    with S.begin() as s:
        s.add(EarningsQuarter(symbol="DIST.N0000", period_end=sep, eps=0.8338, net_income=7.799758e9, source="pdf", status="verified"))
        E.refresh_tv(s, [tv_row([0.8338, 0.8618], [3.8361e9, 3.964e9], sep)])
        q = s.query(EarningsQuarter).filter_by(symbol="DIST.N0000", period_end=sep).one()
        assert q.source == "pdf" and q.net_income == 3.8361e9 and q.detail["ni_from_tv"]["was"] == 7.799758e9
    with S.begin() as s:                                                          # a profit that fits is kept
        s.add(EarningsQuarter(symbol="DIST.N0000", period_end=date(2026, 12, 31), eps=0.9, net_income=0.9 * SHARES * 1.1, source="pdf", status="verified"))
        E.refresh_tv(s, [tv_row([0.9, 0.8338], [0.9 * SHARES, 3.8361e9], date(2026, 12, 31))])
        assert s.query(EarningsQuarter).filter_by(period_end=date(2026, 12, 31)).one().net_income == pytest.approx(0.9 * SHARES * 1.1)


def test_the_repair_fixes_stored_quarters_once(S, monkeypatch):
    monkeypatch.setattr(E, "SessionLocal", S)
    with S.begin() as s:
        dist_history(s)
        s.add(EarningsQuarter(symbol="DIST.N0000", period_end=date(2026, 9, 30), eps=0.8338, net_income=7.799758e9, revenue=15.26e9,
                              source="pdf", status="verified", check="read from the statement"))
    out = E.repair_quarter_figures()
    assert [(f["symbol"], f["cause"]) for f in out["fixed"]] == [("DIST.N0000", "the 6-month total")]
    with S() as s:
        q = s.query(EarningsQuarter).filter_by(period_end=date(2026, 9, 30)).one()
        assert q.net_income == pytest.approx(3.835e9, rel=0.01) and q.revenue == 15.26e9 and q.detail["ni_note"].startswith("net profit from EPS")
        assert q.check.startswith("read from the statement; net profit from EPS") and s.get(Preference, E.REPAIR_KEY).value["fixed"] == 1
    assert E.repair_quarter_figures() == {"skipped": True}                       # once only
