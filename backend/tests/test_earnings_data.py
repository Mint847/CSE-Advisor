"""Whole-market quarterly earnings (stage R0): the history-anchored EPS reader on real statement lines, TradingView history
with corrections, the market-wide statement list and reading a new statement."""
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import earnings_data as E
from cse_advisor.analysis.eps_reader import q_back, read_quarter_eps
from cse_advisor.analysis.report_parser import period_from_title
from cse_advisor.db import Base, EarningsCompany, EarningsQuarter, FinancialReport, ListedMeta, MarketClose

FILL = "\n".join(f"Note {i}: these interim statements were prepared under SLFRS and are subject to audit." for i in range(40))


def doc(*lines: str) -> str:
    return FILL + "\n" + "\n".join(lines) + "\n" + FILL


def hist(latest: date, values: list[float]) -> dict[date, float]:
    """TradingView's order: newest first."""
    return {q_back(latest, i): v for i, v in enumerate(values)}


# TradingView's quarterly EPS history (11 Nov 2026), newest first
ASHO = [257.9286, 325.2386, 197.1883, 188.7897, 134.5627, 170.573, 134.2764, 90.9072, 27.0806]          # latest 2026-06-30
SMOT = [126.5102, 117.3517, 136.3718, 89.4302, 97.5696, 21.6498, 7.4442, 6.4287, 6.6143, 28.5318, 20.5482]  # latest 2026-09-30
SEP26, JUN26, MAR26 = date(2026, 9, 30), date(2026, 6, 30), date(2026, 3, 31)


# ---------------------------------------------------------------- the reader
def test_quarter_ends_step_back_by_three_months():
    assert q_back(SEP26, 0) == SEP26 and q_back(SEP26, 1) == JUN26 and q_back(SEP26, 4) == date(2025, 9, 30)
    assert q_back(date(2026, 3, 31), 1) == date(2025, 12, 31) and q_back(date(2024, 3, 31), 1) == date(2023, 12, 31)


def test_asho_sep_quarter_is_read_before_tradingview_has_it():
    """ASHO's statement went up 10 Nov 15:24; TradingView still lacked it a day later. The 3-month column (281.02 vs
    188.79 a year earlier) and the 6-month column (538.95 - 257.93) agree."""
    text = doc("845.78                   Basic and Diluted Earnings per Share 538.95                   323.35                   281.02                 188.79",
               "Earnings per Share (Rs.) 538.95 323.35")
    r = read_quarter_eps(text, SEP26, hist(JUN26, ASHO))
    assert r["status"] == "verified" and r["eps"] == 281.02 and r["agree"] >= 2
    assert r["prior"] == pytest.approx(188.7897)


def test_smot_group_column_is_chosen_over_company():
    """SMOT's Mar-26 statement prints Group (136.37 | 7.44 | 345.02 | 49.03) then Company (121.31 | 11.20 ...). The old
    header-guessing parser took 121.31; the analyst's card (and TradingView) show 136.37."""
    text = doc("Basic earnings/ (loss) per share 136.37                 7.44                     345.02                  49.03                   "
               "121.31                 11.20                   293.51                47.93")
    h = {k: v for k, v in hist(SEP26, SMOT).items() if k < MAR26}
    r = read_quarter_eps(text, MAR26, h)
    assert r["status"] == "verified" and r["eps"] == 136.37


@pytest.mark.parametrize("line,latest,values,want", [
    # Company quarter / Company 6M / Group quarter / Group 6M: a cross-block pair (1.23 | 1.38) matches by chance
    ("Basic Earnings Per Share (Rs.) 0.46 0.42 1.57 1.23 1.38 1.37 3.00 2.41", SEP26,
     [1.6228, 2.1719, 1.7079, 1.3732, 1.0393, 1.3106, 1.2959, 1.1379], 1.38),
    # quarter, 6M, prior quarter, prior 6M, %: the pair is two apart, and the 6-month figure confirms it
    ("Basic earnings per share (Rs.) 1.44 3.05 1.76 2.84 7.6 0.88 1.84 1.01 1.75 5.2", SEP26,
     [1.6114, 2.3937, 2.0893, 1.7628, 1.0768, 2.3413], 1.44),
    # the statement's own 3-month column wins over a 6-month figure that implies a restated earlier quarter
    ("Earnings / (loss) per Share (Rs.) 5.91 2.33 66.14 4.22", SEP26, [34.473, 22.3491, 2.4788, 2.333, 1.8871, 11.1616], 5.91),
])
def test_real_layouts(line, latest, values, want):
    h = {q_back(latest, i + 1): v for i, v in enumerate(values)}
    r = read_quarter_eps(doc(line), latest, h)
    assert r["status"] == "verified" and r["eps"] == want


def test_figures_on_the_next_line_and_percent_columns():
    text = doc("Earnings per share Rs.", "   Basic 2.11                 13.02           -83.8% 32.84             21.32             54.1% 92.07",
               "   Diluted -                  -               -         -                 -                 -         -")
    r = read_quarter_eps(text, SEP26, {date(2025, 9, 30): 13.02, date(2025, 6, 30): 8.3})
    assert r["status"] == "verified" and r["eps"] == 2.11


def test_garbled_scan_gives_no_figure_rather_than_a_wrong_one():
    text = doc("0,597 Easic earnings per share for the period (Rs.)(0.007)t0.0o1) (0.004)")
    r = read_quarter_eps(text, SEP26, hist(JUN26, [-0.0776, 0.3301, 0.2331, 0.3864, -0.0277, 0.3344]))
    assert r["eps"] is None and r["status"] == "no_eps"


def test_unreadable_and_no_history():
    assert read_quarter_eps("scanned", SEP26, {})["status"] == "unreadable"
    r = read_quarter_eps(doc("Basic earnings per share (Rs.) 3.64 2.27 60.80 5.81"), SEP26, {})
    assert r["status"] == "unverified" and r["eps"] == 3.64                    # shown, never graded


def test_tiny_eps_is_never_called_verified():
    r = read_quarter_eps(doc("Basic and diluted (loss)/earnings per share 0.01 (0.01) 0.01 0.01"), SEP26, {date(2025, 9, 30): -0.01})
    assert r["status"] == "unverified"


def test_period_titles_with_numeric_dates():
    assert period_from_title("Interim Fincial Statements for the Quarter Ended 30.09.2025")[0] == date(2025, 9, 30)
    assert period_from_title("Interim Financial Statements for the Quarter ended 30th September 2026")[0] == SEP26


# ---------------------------------------------------------------- the data layer
@pytest.fixture()
def S():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, expire_on_commit=False)


def tv_row(name, values, latest, **more):
    return {"name": name, "description": name.split(".")[0] + " PLC", "close": 100.0, "earnings_per_share_diluted_fq_h": values,
            "net_income_fq_h": [v * 1e6 for v in values], "total_revenue_fq_h": [v * 1e7 for v in values],
            "fiscal_period_end_current": int(datetime(latest.year, latest.month, latest.day, tzinfo=timezone.utc).timestamp()),
            "total_shares_outstanding_fundamental": 1e6, **more}


def test_tradingview_history_is_stored_and_corrects_a_misread_statement(S):
    with S.begin() as s:
        s.add(EarningsQuarter(symbol="SMOT.N0000", period_end=date(2025, 12, 31), eps=101.23, source="pdf", status="unverified"))   # pre-erratum
        s.add(EarningsQuarter(symbol="SMOT.N0000", period_end=SEP26, eps=126.51, source="pdf", status="verified"))
        s.add(EarningsQuarter(symbol="SMOT.N0000", period_end=JUN26, eps=999.0, source="manual"))
        out = E.refresh_tv(s, [tv_row("SMOT.N0000", SMOT, SEP26), tv_row("NEW.N0000", [], SEP26)])
    assert out["companies"] == 1 and out["revised"] == [{"symbol": "SMOT.N0000", "period": "2025-12-31", "was": 101.23, "now": 89.4302}]
    with S() as s:
        q = {x.period_end: x for x in E.quarters(s, "SMOT.N0000")}
        assert len(q) == len(SMOT)
        assert q[date(2025, 12, 31)].eps == 89.4302 and q[date(2025, 12, 31)].source == "tv" and "101.23" in q[date(2025, 12, 31)].check
        assert q[SEP26].source == "pdf" and q[SEP26].detail["tv_eps"] == 126.5102           # agreed: the statement's figure stays
        assert q[JUN26].eps == 999.0                                                         # typed-in figures are never touched
        assert s.get(EarningsCompany, "NEW.N0000") is not None and s.get(EarningsCompany, "SMOT.N0000").tv_latest == SEP26
        assert E.tv_age_hours(s) < 0.1


FA = [{"id": 53486, "path": "cmt/upload_report_file/695_x.pdf", "manualDate": 1790706600000, "uploadedDate": "10 Nov 2026 03:24:13 PM",
       "fileText": "Interim Financial Statements for the Quarter ended 30th September 2026", "symbol": "ASHO",
       "authorizedDate": "10 Nov 2026 03:31:02 PM"},
      {"id": 53558, "path": "cmt/upload_report_file/431_y.pdf", "uploadedDate": "11 Nov 2026 03:58:33 PM", "fileText": "Trust Deed", "symbol": "SAMP"},
      {"id": 53001, "path": "cmt/upload_report_file/1_z.pdf", "uploadedDate": "01 Nov 2026 10:00:00 AM", "fileText": "Annual Report 2025/26", "symbol": "JKH"}]


def test_market_wide_list_stores_every_company_once(S):
    with S.begin() as s:
        s.add(ListedMeta(symbol="ASHO.N0000", name="Lanka Ashok Leyland"))
        s.add(ListedMeta(symbol="JKH.N0000", name="John Keells Holdings"))
        new = E.sync_market_reports(s, FA)
        assert [(r.id, r.symbol) for r in new] == [(53486, "ASHO.N0000")]                     # trust deed skipped, annual stored only
        assert s.get(FinancialReport, 53001).kind == "annual" and s.get(FinancialReport, 53558) is None
        assert s.get(FinancialReport, 53486).uploaded == datetime(2026, 11, 10, 15, 31, 2)    # authorised (public) time
        assert E.sync_market_reports(s, FA) == []                                            # once only
    assert E.full_symbol("COMB", {"COMB.X0000", "COMB.N0000"}) == "COMB.N0000" and E.full_symbol("ZZZ", set()) == "ZZZ.N0000"


def test_a_new_statement_is_read_into_the_quarter_table(S):
    with S.begin() as s:
        E.refresh_tv(s, [tv_row("ASHO.N0000", ASHO, JUN26)])
        E.sync_market_reports(s, FA[:1])
        rep = s.get(FinancialReport, 53486)
        got = E.read_report(s, rep, text=doc("845.78 Basic and Diluted Earnings per Share 538.95 323.35 281.02 188.79"))
    assert got["status"] == "verified" and got["eps"] == 281.02 and got["period"] == "2026-09-30" and got["url"].endswith("695_x.pdf")
    with S() as s:
        q = s.scalar(select(EarningsQuarter).where(EarningsQuarter.symbol == "ASHO.N0000", EarningsQuarter.period_end == SEP26))
        assert q.source == "pdf" and q.status == "verified" and q.report_id == 53486 and q.released_at == datetime(2026, 11, 10, 15, 31, 2)
        assert s.get(FinancialReport, 53486).eps_status == "verified"
        # the next TradingView refresh agrees: the statement's figure stays, now cross-checked
        E.refresh_tv(s, [tv_row("ASHO.N0000", [281.0201] + ASHO, SEP26)])
        assert q.source == "pdf" and q.detail["tv_eps"] == 281.0201


def test_unreadable_statement_is_remembered_and_release_dates_are_linked(S):
    with S.begin() as s:
        E.refresh_tv(s, [tv_row("ASHO.N0000", ASHO, JUN26)])
        E.sync_market_reports(s, FA[:1])
        got = E.read_report(s, s.get(FinancialReport, 53486), text="")
        assert got["status"] == "unreadable" and got["eps"] is None and s.get(FinancialReport, 53486).eps_status == "unreadable"
        s.add(FinancialReport(id=52686, symbol="ASHO.N0000", kind="quarterly", title="Interim Financial Statements for the Quarter ended 30th June 2026",
                              path="p", uploaded=datetime(2026, 8, 12, 16, 0)))
        s.flush()
        assert E.link_release_dates(s) == 1
        q = s.scalar(select(EarningsQuarter).where(EarningsQuarter.symbol == "ASHO.N0000", EarningsQuarter.period_end == JUN26))
        assert q.released_at == datetime(2026, 8, 12, 16, 0) and q.report_id == 52686


def test_closes_for_every_listed_stock(S):
    rows = [{"symbol": "ASHO.N0000", "price": 3159.0, "closingPrice": 3159.0, "lastTradedTime": 1794390000000, "sharevolume": 10247, "turnover": 3.2e7},
            {"symbol": "SMOT.N0000", "price": 1624.75, "lastTradedTime": 1794390000000, "sharevolume": 500},
            {"symbol": "DEAD.N0000", "price": None, "lastTradedTime": 1794390000000}]
    with S.begin() as s:
        assert E.record_closes(s, rows) == 2
        assert E.record_closes(s, rows) == 2                         # same day again: updated, not duplicated
        assert len(s.scalars(select(MarketClose)).all()) == 2
