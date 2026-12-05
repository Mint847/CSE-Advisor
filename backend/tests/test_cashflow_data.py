"""Cash flow storage: TradingView's whole-market figures, statement rows, quarters from year-to-date, and the TTM."""
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import cashflow_data as C
from cse_advisor.analysis.cashflow_parser import extract_cashflow
from cse_advisor.db import AnnualFigure, Base, CashFlow, EarningsCompany, FinancialReport

FIX = Path(__file__).parent / "fixtures" / "cashflow"


def session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, expire_on_commit=False)()


def ts(d: date) -> float:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()


def tv_row(sym="JKH.N0000", q_end=date(2026, 9, 30), fy_end=date(2026, 3, 31)):
    return {"name": sym, "fiscal_period_end_current": ts(q_end), "fiscal_period_end_fy": ts(fy_end), "fiscal_period_fy": 2025,
            "cash_f_operating_activities_fq": 6_491_954_000, "cash_f_investing_activities_fq": -29_274_034_000,
            "cash_f_financing_activities_fq": -6_279_341_000, "capital_expenditures_fq": -4_375_712_000, "free_cash_flow_fq": 2_769_530_000,
            "cash_f_operating_activities_fy": 25_856_623_000, "cash_f_investing_activities_fy": -23_478_235_000,
            "cash_f_financing_activities_fy": -5_874_939_000, "capital_expenditures_fy": -21_267_331_000, "free_cash_flow_fy": 8_249_846_000,
            "cash_f_operating_activities_ttm": 41_834_264_000, "cash_f_investing_activities_ttm": -30_749_497_000,
            "cash_f_financing_activities_ttm": -24_814_433_000, "capital_expenditures_ttm": -22_057_147_000, "free_cash_flow_ttm": 24_030_792_000,
            "free_cash_flow_fq_h": [2_769_530_000, 9_770_867_000, 5_758_040_000], "free_cash_flow_fy_h": [8_249_846_000, -8_428_990_000],
            "net_income_fy_h": [13_639_565_000, 5_326_374_000], "total_revenue_fy_h": [528e9, 317e9], "earnings_per_share_diluted_fy_h": [0.7698, 0.3177],
            "total_debt_fq": 280_952_588_000, "cash_n_short_term_invest_fq": 124_307_394_000, "net_debt_fq": 156_645_194_000,
            "effective_interest_rate_on_debt_fy": 8.54, "beta_5_year": 0.5578}


def test_tradingview_row_gives_quarter_year_ttm_history_and_balance_sheet():
    s = session()
    s.add(EarningsCompany(symbol="JKH.N0000"))
    s.flush()
    C.store_tv_all(s, [tv_row()], {"JKH.N0000": date(2026, 9, 30)})
    s.flush()
    rows = {(r.period_end, r.period_type): r for r in s.scalars(select(CashFlow))}
    q = rows[(date(2026, 9, 30), "Q")]
    assert q.source == "tv" and q.cfo == 6_491_954_000 and q.cfi == -29_274_034_000 and q.fcf == 2_769_530_000
    assert rows[(date(2026, 3, 31), "FY")].cfo == 25_856_623_000
    assert rows[(date(2026, 9, 30), "TTM")].cff == -24_814_433_000
    assert rows[(date(2026, 6, 30), "Q")].fcf == 9_770_867_000 and rows[(date(2026, 6, 30), "Q")].cfo is None     # history: free cash flow only
    years = {a.fy_end: a for a in s.scalars(select(AnnualFigure))}
    assert years[date(2026, 3, 31)].fcf == 8_249_846_000 and years[date(2025, 3, 31)].net_income == 5_326_374_000
    fin = s.get(EarningsCompany, "JKH.N0000").tv_fin
    assert fin["fy_end"] == "2026-03-31" and fin["total_debt"] == 280_952_588_000 and fin["beta_5y"] == 0.5578


def _store(s, name, period):
    t = (FIX / f"{name}.txt").read_text(encoding="utf-8")
    return C.store_statement(s, "JKH.N0000", extract_cashflow(t, t.splitlines()[0]), period, 1)


def test_quarter_is_this_year_to_date_less_the_last_and_matches_tradingview():
    s = session()
    s.add(EarningsCompany(symbol="JKH.N0000"))
    s.flush()
    C.store_tv_all(s, [tv_row()], {"JKH.N0000": date(2026, 9, 30)})
    _store(s, "jkh_jun26", date(2026, 6, 30))
    _store(s, "jkh_sep26", date(2026, 9, 30))
    q2 = s.scalar(select(CashFlow).where(CashFlow.period_end == date(2026, 9, 30), CashFlow.period_type == "Q"))
    assert q2.source == "derived" and q2.months == 3
    assert abs(q2.cfo - (18_826_897_000 - 12_334_943_000)) < 1e3
    assert abs(q2.cfo - 6_491_954_000) < 1e3                     # TradingView's quarter is the Group's single quarter
    assert q2.status == "verified" and "matches TradingView" in q2.check
    assert q2.detail["tv"]["cfo"] == 6_491_954_000               # TradingView's figure kept beside the printed one
    q1 = s.scalar(select(CashFlow).where(CashFlow.period_end == date(2026, 6, 30), CashFlow.period_type == "Q"))
    assert q1.months == 3 and abs(q1.cfo - 12_334_943_000) < 1e3
    ytd = s.scalar(select(CashFlow).where(CashFlow.period_end == date(2026, 9, 30), CashFlow.period_type == "YTD"))
    assert ytd.months == 6 and ytd.entity == "Group"
    prior = s.scalar(select(CashFlow).where(CashFlow.period_end == date(2025, 9, 30), CashFlow.period_type == "YTD"))
    assert prior is not None and abs(prior.cfo - 2_849_256_000) < 1e3        # from the comparative column


def test_full_year_statement_gives_the_year_and_the_one_before():
    s = session()
    s.add(EarningsCompany(symbol="JKH.N0000", tv_fin={"fy_end": "2026-03-31"}))
    s.flush()
    _store(s, "jkh_mar26", date(2026, 3, 31))
    fy = {r.period_end: r for r in s.scalars(select(CashFlow).where(CashFlow.period_type == "FY"))}
    assert abs(fy[date(2026, 3, 31)].cfo - 25_856_6e5) < 2e5 and fy[date(2026, 3, 31)].months == 12
    assert date(2025, 3, 31) in fy                                        # the comparative year


def test_a_big_difference_from_tradingview_is_noted_and_the_printed_figure_kept():
    s = session()
    s.add(EarningsCompany(symbol="JKH.N0000"))
    s.flush()
    row = tv_row()
    row["cash_f_operating_activities_fq"] = 3_000_000_000              # TradingView after a restatement
    C.store_tv_all(s, [row], {"JKH.N0000": date(2026, 9, 30)})
    _store(s, "jkh_jun26", date(2026, 6, 30))
    _store(s, "jkh_sep26", date(2026, 9, 30))
    q2 = s.scalar(select(CashFlow).where(CashFlow.period_end == date(2026, 9, 30), CashFlow.period_type == "Q"))
    assert abs(q2.cfo - 6_491_954_000) < 1e3
    assert q2.status == "verified"                                       # both statements add up
    assert "TradingView shows CFO" in q2.check
    # a later TradingView refresh does not overwrite the printed figures
    C.store_tv_all(s, [tv_row()], {"JKH.N0000": date(2026, 9, 30)})
    assert abs(q2.cfo - 6_491_954_000) < 1e3 and q2.source == "derived"


def test_ttm_from_four_quarters_else_tradingview():
    s = session()
    for i, (p, cfo) in enumerate([(date(2025, 12, 31), 10.0), (date(2026, 3, 31), 20.0), (date(2026, 6, 30), 30.0), (date(2026, 9, 30), 40.0)]):
        s.add(CashFlow(symbol="X", period_end=p, period_type="Q", months=3, cfo=cfo, cfi=-5.0, cff=-1.0, capex=-2.0, fcf=cfo - 2, source="derived", status="verified"))
    s.flush()
    t = C.ttm(s, "X")
    assert t["cfo"] == 100.0 and t["fcf"] == 92.0 and t["basis"] == "last four quarters" and t["verified"]
    s2 = session()
    s2.add(CashFlow(symbol="X", period_end=date(2026, 9, 30), period_type="TTM", cfo=5.0, cfi=-1.0, cff=-1.0, source="tv"))
    s2.flush()
    assert C.ttm(s2, "X")["basis"].startswith("TradingView")


def test_report_picking_newest_quarters_plus_year_ends_and_skips_read_ones():
    s = session()
    s.add(EarningsCompany(symbol="JKH.N0000", tv_fin={"fy_end": "2026-03-31"}))
    titles = ["30th September 2026", "30th June 2026", "31st March 2026", "31st December 2025", "30th September 2025", "30th June 2025",
              "31st March 2025", "31st December 2024", "31st March 2024", "31st March 2023"]
    for i, t in enumerate(titles):
        s.add(FinancialReport(id=100 + i, symbol="JKH.N0000", kind="quarterly", title=f"Interim Financial Statements for the Quarter ended {t}", path=f"x{i}.pdf"))
    s.add(FinancialReport(id=200, symbol="JKH.N0000", kind="quarterly", title="Interim Financial Statements for the Quarter ended 30th September 2026 (Extractable Version)", path="xe.pdf"))
    s.flush()
    got = [r.id for r in C.pick_reports(s, "JKH.N0000")]
    assert got[0] == 200                                                  # the extractable version
    assert got[:6] == [200, 101, 102, 103, 104, 105]                      # the six newest quarter-ends
    assert got[6:] == [106, 108]                                          # plus the year-end quarters not already in: Mar 2025, Mar 2024
    assert 109 not in got                                                 # three year-ends at most (2026, 2025, 2024)
    s.get(FinancialReport, 101).cf_status = "verified"
    assert 101 not in [r.id for r in C.pick_reports(s, "JKH.N0000")]


def test_months_into_the_financial_year():
    assert C.months_into(date(2026, 9, 30), 3) == 6
    assert C.months_into(date(2026, 3, 31), 3) == 12
    assert C.months_into(date(2026, 9, 30), 12) == 9
    assert C.months_into(date(2026, 6, 30), 3) == 3
