"""Which periods a quarterly statement prints (3 months, the year to date, or both), and reading older statements for
quarters TradingView lacks (15 Dec 2026, after LWL showed no EPS or P/E). Short excerpts of real CSE layouts; no network,
no real database."""
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import earnings_data as E
from cse_advisor.analysis.eps_reader import read_quarter_eps
from cse_advisor.analysis.report_parser import extract_figures, statement_spans, ytd_months
from cse_advisor.db import Base, EarningsQuarter, FinancialReport, Preference

MAR, JUN, SEP = date(2026, 3, 31), date(2026, 6, 30), date(2026, 9, 30)
FILL = "\n".join(f"Note {i}: these interim statements were prepared under SLFRS and are subject to audit." for i in range(40))


def doc(body: str) -> str:
    return f"{FILL}\n=== PAGE 3 ===\n{body}\n{FILL}"


# LWL Sep 2026 style: 3 months and 6 months side by side, "- Rs." between the label and the figures
BOTH = doc("""STATEMENT OF PROFIT OR LOSS
Group
Three months ended 30 September  Six months ended 30 September
2026 2025 2026 2025
Revenue 11,463,612 9,820,100 22,442,000 19,500,000
Profit for the period 77,012 85,000 365,100 300,000
Basic earnings per share - Rs. 0.28 0.31 1.34 1.10""")
# LWL Jun 2026 style: the quarter only
Q_ONLY = doc("""Group
Three months ended 30 September
2026 2025
Revenue 11,463,612 9,820,100
Profit for the period 77,012 85,000
Basic earnings per share - Rs. 0.28 0.31""")
# "for the period ended": the year to date only (six months for a March year-end)
YTD_ONLY = doc("""Group
For the period ended 30 September
2026 2025
Revenue 22,442,000 19,500,000
Profit for the period 365,100 300,000
Basic earnings per share (Rs.) 1.34 1.10""")
# six months printed before the quarter: the quarter column is still the one taken
YTD_FIRST = doc("""Group
Six months ended 30 September  Three months ended 30 September
2026 2025 2026 2025
Revenue 22,442,000 19,500,000 11,463,612 9,820,100
Profit for the period 365,100 300,000 77,012 85,000""")
# LWL Mar 2026 style: figures printed one per line under the label, blank lines between
VERTICAL = doc("""Group
Three months ended 31 March  Year ended 31 March
Basic earnings per share (Rs.)

(0.09)

0.40

1.53

1.80""")


# ---------------------------------------------------------------- what each statement covers
def test_year_to_date_months_follow_the_fiscal_year():
    assert ytd_months(SEP, 3) == 6 and ytd_months(JUN, 3) == 3 and ytd_months(MAR, 3) == 12
    assert ytd_months(SEP, 12) == 9 and ytd_months(MAR, 12) == 3


@pytest.mark.parametrize("text,period,kind,spans,words", [
    (BOTH, SEP, "quarter_and_ytd", [3, 6], "3-month and 6-month columns"),
    (Q_ONLY, SEP, "quarter_only", [3], "3-month (quarter) columns"),
    (YTD_ONLY, SEP, "ytd_only", [6], "6-month (year-to-date) columns only"),
    (VERTICAL, MAR, "quarter_and_ytd", [3, 12], "3-month and 12-month columns"),
])
def test_statement_periods_are_told_apart(text, period, kind, spans, words):
    got = statement_spans(text, period, 3)
    assert (got["kind"], got["spans"], got["words"]) == (kind, spans, words)


def test_the_quarter_column_is_taken_whichever_comes_first():
    for text in (BOTH, YTD_FIRST):
        f = extract_figures(text, "", 6)
        assert f["fields"]["net_profit"] == 77012 and f["fields"]["revenue"] == 11463612
        assert "quarter" in f["columns"]["net_profit"]
    f = extract_figures(YTD_ONLY, "", 6)
    assert f["fields"]["net_profit"] == 365100 and "cumulative" in f["columns"]["net_profit"]


# ---------------------------------------------------------------- the EPS line
HIST = {date(2025, 6, 30): 0.79, date(2025, 9, 30): 0.31, date(2025, 12, 31): 0.2, MAR: -0.09, JUN: 1.06}


def test_a_dash_before_rs_is_not_a_zero_and_the_year_to_date_is_kept():
    r = read_quarter_eps(BOTH, SEP, HIST)
    assert r["status"] == "verified" and r["eps"] == 0.28 and (r["ytd_eps"], r["ytd_months"]) == (1.34, 6)


def test_a_year_to_date_only_statement_gives_the_quarter_by_subtraction():
    r = read_quarter_eps(YTD_ONLY, SEP, HIST, ytd_only=True)
    assert r["eps"] == 0.28 and r["basis"] == "6-month figure less earlier quarters" and r["ytd_eps"] == 1.34
    r = read_quarter_eps(YTD_ONLY, SEP, {date(2025, 9, 30): 0.31}, ytd_only=True)     # June unknown: no quarter figure
    assert r["eps"] is None and "year-to-date" in r["note"]


def test_figures_printed_one_per_line():
    r = read_quarter_eps(VERTICAL, MAR, {date(2025, 3, 31): 0.40, date(2025, 6, 30): 0.79, date(2025, 9, 30): 0.31, date(2025, 12, 31): 0.5})
    assert r["status"] == "verified" and r["eps"] == -0.09


def test_history_restated_for_a_share_issue_still_verifies():
    """LWL Sep 2026: TradingView's history is adjusted for the rights issue (x1.012); the statement prints the old figures."""
    text = doc("Group\nThree months ended 30 September  Six months ended 30 September\nBasic earnings per share (Rs.) 0.28 1.04 1.34 1.15")
    r = read_quarter_eps(text, SEP, {date(2025, 9, 30): 1.0277, date(2025, 6, 30): 0.1072})
    assert r["status"] == "verified" and r["eps"] == 0.28 and "share issue" in r["basis"] and r["ytd_eps"] == 1.34
    r = read_quarter_eps(text, SEP, {date(2025, 9, 30): 1.0277})                        # one column alone can't confirm a factor
    assert r["status"] != "verified"


# ---------------------------------------------------------------- figures stored for the quarter
@pytest.fixture()
def S():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, expire_on_commit=False)


def q(s, period, eps, ni=None, rev=None, source="tv", status="verified", **detail):
    s.add(EarningsQuarter(symbol="LWL.N0000", period_end=period, eps=eps, net_income=ni, revenue=rev, source=source, status=status, detail=detail or None))


def test_a_year_to_date_profit_less_the_earlier_quarters_is_the_quarter(S):
    spans = {"kind": "ytd_only", "ytd_months": 6}
    figs = {"fields": {"net_profit": 365.1e6, "revenue": 22.44e9}, "columns": {"net_profit": "Group · cumulative", "revenue": "Group · cumulative"}}
    with S.begin() as s:
        assert E.quarter_figures(s, "LWL.N0000", SEP, figs, spans)[0] == {"net_income": None, "revenue": None}   # June unknown
        q(s, JUN, 1.06, 288.1e6, 10.98e9)
        s.flush()
        got, notes = E.quarter_figures(s, "LWL.N0000", SEP, figs, spans)
        assert got["net_income"] == pytest.approx(77.0e6) and got["revenue"] == pytest.approx(11.46e9) and "6-month figure less" in notes[0]
        bad = {**figs, "fields": {"net_profit": 365.1e6, "revenue": 5e9}}            # a year to date below June alone: misread
        got, notes = E.quarter_figures(s, "LWL.N0000", SEP, bad, spans)
        assert got["revenue"] is None and any("misread" in n for n in notes)


def test_company_columns_are_never_used(S):
    figs = {"fields": {"net_profit": 1e6, "revenue": 2e6}, "columns": {"net_profit": "Company · quarter", "revenue": "Company · quarter"}}
    with S.begin() as s:
        assert E.quarter_figures(s, "LWL.N0000", SEP, figs, {"kind": "quarter_and_ytd", "ytd_months": 6})[0] == {"net_income": None, "revenue": None}


def test_a_printed_eps_that_doesnt_fit_the_profit_is_worked_out_from_it():
    """LWL Jun 2026 printed 1.82 against 288.1 mn profit on 273 m shares: 1.06, which September's six months confirm."""
    f = E.fit_figures(288.1e6, 10.98e9, 1.82, 273e6, 10e9, eps_checked=False)
    assert f["cause"] == "eps_from_profit" and f["eps"] == pytest.approx(1.0553, abs=1e-4) and f["net_income"] == 288.1e6
    f = E.fit_figures(288.1e6, 10.98e9, 1.82, 273e6, 10e9, eps_checked=True)      # an EPS matched to history wins instead
    assert "eps" not in f and f["net_income"] == pytest.approx(1.82 * 273e6)


def test_nav_printed_in_cents():
    assert E.nav_scaled(2882, [("equity / shares", 28.9)])[0] == pytest.approx(28.82)
    assert E.nav_scaled(2882, [("equity / shares", None), ("the previous NAV", 28.4)])[0] == pytest.approx(28.82)
    v, note = E.nav_scaled(2882, [("the share price", 38.8)])
    assert v == pytest.approx(28.82) and "cents" in note
    assert E.nav_scaled(28.82, [("the previous NAV", 28.4)]) == (28.82, None)
    assert E.nav_scaled(2882, [("the share price", 3000)]) == (2882, None)            # a dear share: a real Rs 2,882 NAV


def test_an_unconfirmed_earlier_quarter_is_corrected_from_the_year_to_date(S):
    with S.begin() as s:
        q(s, JUN, 1.0387, 288.1e6, source="pdf", status="unverified")
        rep = FinancialReport(id=9, symbol="LWL.N0000", kind="quarterly", title="Interim Financial Statements for the period ended 30th September 2026", path="x.pdf")
        s.add(rep)
        s.flush()
        got = E._correct_from_ytd(s, rep, SEP, 0.28, 1.34, 6)
        jun = s.query(EarningsQuarter).filter_by(period_end=JUN).one()
        assert got == {"period": "2026-06-30", "was": 1.0387, "now": 1.06} and jun.eps == 1.06 and jun.status == "verified"
        assert "6-month EPS" in jun.check
        jun.source = "tv"                                                               # TradingView's figures are never touched
        jun.eps = 0.9
        assert E._correct_from_ytd(s, rep, SEP, 0.28, 1.34, 6) is None and jun.eps == 0.9


# ---------------------------------------------------------------- older statements for missing quarters
def report(s, rid, period_title, uploaded, status=None):
    s.add(FinancialReport(id=rid, symbol="LWL.N0000", kind="quarterly", title=f"Interim Financial Statements for the period ended {period_title}",
                          path=f"{rid}.pdf", uploaded=uploaded, eps_status=status))


def test_statements_behind_missing_quarters_are_read_oldest_first_once(S, monkeypatch):
    monkeypatch.setattr(E, "SessionLocal", S)
    today = date(2026, 12, 15)
    with S.begin() as s:
        report(s, 1, "31st March 2026", datetime(2026, 5, 30), "no_eps")
        report(s, 2, "30th June 2026", datetime(2026, 8, 14), "no_eps")
        report(s, 3, "30th June 2026", datetime(2026, 8, 20), "no_eps")       # an amended June statement: the newer one is read
        report(s, 4, "30th September 2026", datetime(2026, 11, 14), "verified")
        report(s, 5, "31st December 2023", datetime(2024, 2, 14))             # older than 8 quarters: left alone
        q(s, SEP, 0.28, source="pdf", status="verified")                      # already confirmed
    assert E.gap_reports(S(), today=today) == [1, 3]
    seen: list[int] = []

    def fake_read(s, rep, text=None):
        seen.append(rep.id)
        if rep.id == 3:
            raise OSError("download failed")
        return {"symbol": rep.symbol, "period": str(E.report_period(rep)), "status": "verified", "eps": -0.09}
    monkeypatch.setattr(E, "read_report", fake_read)
    out = E.fill_gaps(today=today)
    assert seen == [1, 3] and out["read"][0]["eps"] == -0.09 and out["read"][1]["status"] == "error"
    assert E.gap_reports(S(), today=today) == [3]                              # read once; a failed download is tried again ...
    E.fill_gaps(today=today)
    E.fill_gaps(today=today)
    assert E.gap_reports(S(), today=today) == [2]                              # ... up to 3 times, then the original June one
    with S.begin() as s:                                                       # a new reader version reads them again
        p = s.get(Preference, E.GAP_KEY)
        p.value = {**p.value, "v": E.READER_VERSION - 1}
    assert E.gap_reports(S(), today=today) == [1, 3]


def test_a_quarter_with_tradingview_figures_is_not_read_again(S):
    with S.begin() as s:
        report(s, 1, "31st March 2026", datetime(2026, 5, 30), "verified")
        q(s, MAR, -0.09)
    assert E.gap_reports(S(), today=date(2026, 12, 15)) == []


def test_a_new_stock_reads_its_statements():
    from cse_advisor import setup_queue
    assert "earnings" in setup_queue.STEPS
