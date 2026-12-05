"""Cash flow periods, restatements, trend and bank figures (2 Dec 2026).

The reference case is PABC: the card showed the last 12 months (Oct 2025 - Sep 2026: operating -6.52 bn) while the user
compared it with the 9-month statement (-2.54 bn). Its Sep 2026 statement restates 9M Sep 2025 operating cash flow as
5,957,778k (first printed 5,969,575k)."""
from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import cashflow_data as C
from cse_advisor.analysis import cashflow as CF
from cse_advisor.analysis.bank_parser import extract_bank_position
from cse_advisor.analysis.cashflow_parser import extract_cashflow
from cse_advisor.db import BankFigure, Base, CashFlow, EarningsCompany, FinancialReport

FIX = Path(__file__).parent / "fixtures" / "cashflow"
K = 1000.0


def session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng, expire_on_commit=False)()
    s.add(EarningsCompany(symbol="PABC.N0000", tv_fin={"fy_end": "2025-12-31"}))
    for rid, d, up in ((49086, date(2025, 9, 30), datetime(2025, 11, 12)), (50539, date(2025, 12, 31), datetime(2026, 2, 17)),
                       (52466, date(2026, 6, 30), datetime(2026, 8, 13)), (53293, date(2026, 9, 30), datetime(2026, 10, 30))):
        s.add(FinancialReport(id=rid, symbol="PABC.N0000", kind="quarterly", title=f"Interim statements to {d}", period_date=datetime(d.year, d.month, d.day),
                              uploaded=up, path=f"cmt/{rid}.pdf"))
    s.flush()
    return s


def res(cur, prior=None, ok=True):
    """A parsed statement: (cfo, cfi, cff) in Rs '000."""
    f = lambda t: {"cfo": t[0] * K, "cfi": t[1] * K, "cff": t[2] * K, "net_change": sum(t) * K}   # noqa: E731
    return {"found": True, "entity": "Group", "current": f(cur), "prior": f(prior) if prior else {}, "sum_ok": ok, "prior_sum_ok": ok}


def pabc(s, restated=True):
    """PABC's statements as printed (Rs '000)."""
    C.store_statement(s, "PABC.N0000", res((5_969_575, -390_113, -3_298_311)), date(2025, 9, 30), 49086)
    C.store_statement(s, "PABC.N0000", res((1_993_595, -682_488, 1_599_947)), date(2025, 12, 31), 50539)
    C.store_statement(s, "PABC.N0000", res((-2_982_230, -76_851, 10_437_422)), date(2026, 6, 30), 52466)
    prior = (5_957_778 if restated else 5_969_575, -390_113, -3_298_311)
    C.store_statement(s, "PABC.N0000", res((-2_543_896, -240_494, 9_384_741), prior), date(2026, 9, 30), 53293)
    s.flush()


# ---------------------------------------------------------------- the four periods
def test_last_12_months_is_ytd_plus_last_year_less_the_same_months_restated():
    s = session()
    pabc(s)
    p = C.periods(s, "PABC.N0000")
    t = p["ttm"]
    assert t["label"] == "Last 12 months: Oct 2025 – Sep 2026" and t["from"] == "2025-10-01" and t["to"] == "2026-09-30"
    assert t["cfo"] == pytest.approx((-2_543_896 + 1_993_595 - 5_957_778) * K)          # -6.508 bn, with the restated 9M 2025
    assert t["cff"] == pytest.approx((9_384_741 + 1_599_947 + 3_298_311) * K)
    assert [x["sign"] for x in t["parts"]] == ["+", "+", "−"] and t["parts"][2]["restated"]
    assert "as restated" in t["how"] and t["restated"] and "5.97 bn" in t["restated"][0]
    y = p["ytd"]                                                                          # exactly the PDF
    assert (y["cfo"], y["cfi"], y["cff"]) == (-2_543_896 * K, -240_494 * K, 9_384_741 * K) and y["months"] == 9
    assert y["label"] == "As printed: 9 months to Sep 2026" and y["report"] == "the Sep 2026 statement" and y["posted"] == "2026-10-30"
    q = p["quarter"]                                                                      # Jul-Sep 2026 = 9M - 6M
    assert q["cfo"] == pytest.approx((-2_543_896 + 2_982_230) * K) and q["from"] == "2026-07-01"
    assert p["fy"]["cfo"] == 1_993_595 * K and p["fy"]["label"] == "Last full year: Jan 2025 – Dec 2025"
    assert C.ttm(s, "PABC.N0000")["cfo"] == t["cfo"]                                    # the valuation code's view is the same figure


def test_at_a_year_end_the_last_12_months_is_that_year():
    s = session()
    C.store_statement(s, "PABC.N0000", res((1_993_595, -682_488, 1_599_947)), date(2025, 12, 31), 50539)
    s.flush()
    t = C.periods(s, "PABC.N0000")["ttm"]
    assert t["cfo"] == 1_993_595 * K and t["months"] == 12 and t["from"] == "2025-01-01"


def test_without_last_years_statements_it_falls_back_to_tradingview():
    s = session()
    C.store_statement(s, "PABC.N0000", res((-2_543_896, -240_494, 9_384_741)), date(2026, 9, 30), 53293)
    C._put_tv(s, "PABC.N0000", date(2026, 9, 30), "TTM", {"cfo": -7_219_075_000, "cfi": -532_869_000, "cff": 14_961_264_000}, 12)
    s.flush()
    t = C.periods(s, "PABC.N0000")["ttm"]
    assert t["cfo"] == -7_219_075_000 and "TradingView" in t["how"]


# ---------------------------------------------------------------- restatements
def test_a_newer_statement_restates_and_an_older_one_never_overwrites():
    s = session()
    pabc(s)
    r = s.scalar(select(CashFlow).where(CashFlow.period_end == date(2025, 9, 30), CashFlow.period_type == "YTD"))
    assert r.cfo == 5_957_778 * K and r.detail["restated"]["was"]["cfo"] == 5_969_575 * K and "restated" in r.check
    C.store_statement(s, "PABC.N0000", res((5_969_575, -390_113, -3_298_311)), date(2025, 9, 30), 49086)   # the old one read again
    s.flush()
    assert r.cfo == 5_957_778 * K


def test_reprinted_identical_figures_are_not_a_restatement():
    s = session()
    pabc(s, restated=False)
    r = s.scalar(select(CashFlow).where(CashFlow.period_end == date(2025, 9, 30), CashFlow.period_type == "YTD"))
    assert r.report_id == 49086 and not (r.detail or {}).get("restated")


# ---------------------------------------------------------------- trend and checks
def _q(s, end, cfo):
    s.add(CashFlow(symbol="X", period_end=end, period_type="Q", months=3, cfo=cfo, cfi=0.0, cff=0.0, source="derived", status="verified", detail={}))


def test_rolling_12_months_breaks_across_a_missing_quarter_and_same_quarter_last_year():
    s = session()
    for i, d in enumerate([date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30), date(2025, 12, 31), date(2026, 3, 31), date(2026, 9, 30)]):
        _q(s, d, 100.0 + i)                                                           # Jun 2026 missing
    s.flush()
    tr = CF.quarterly_trend(C.history(s, "X"))
    by = {x["period_end"]: x for x in tr}
    assert by["2025-12-31"]["cfo_12m"] == 100 + 101 + 102 + 103
    assert by["2026-03-31"]["cfo_12m"] == 101 + 102 + 103 + 104
    assert by["2026-09-30"]["cfo_12m"] is None                                        # the gap breaks the line
    assert by["2026-03-31"]["cfo_last_year"] == 100 and by["2026-03-31"]["cfo_change"] == 4


def test_statement_against_tradingview_bands():
    s = session()
    pabc(s)
    C._put_tv(s, "PABC.N0000", date(2026, 9, 30), "TTM", {"cfo": -7_219_075_000, "cfi": -532_869_000, "cff": 14_961_264_000}, 12)
    s.flush()
    h = C.history(s, "PABC.N0000")
    got = {x["key"]: x for x in CF.vs_tradingview(h, C.periods(s, "PABC.N0000", h)) if x["period"].startswith("Last 12")}
    assert got["cfo"]["band"] == "differs" and 9 < got["cfo"]["diff_pct"] < 11
    assert got["cfi"]["band"] == "matches"


# ---------------------------------------------------------------- banks
@pytest.mark.parametrize("name,fy,loans,deposits,prior_loans", [
    ("pabc", date(2025, 12, 31), 243_448_873e3, 274_887_780e3, 208_052_059e3),                # one entity, Rs '000
    ("samp", date(2025, 12, 31), 1_486_598_858e3, 1_873_699_450e3, 1_195_918_062e3),          # Bank then Group: the Group's
    ("hnb", date(2025, 12, 31), 1_826_830_134e3, 2_277_067_596e3, 1_505_587_603e3),           # labels split over two lines
    ("cfin", date(2026, 3, 31), (22_576_302 + 96_354_067) * 1e3, 51_152_964e3, (21_447_200 + 83_377_069) * 1e3),   # loans + leases
    ("lofc", date(2026, 3, 31), 446_366_252_165, 321_792_627_497, 415_532_352_695),           # full rupees
])
def test_loans_and_deposits_from_the_balance_sheet(name, fy, loans, deposits, prior_loans):
    t = (FIX / f"{name}_bank_sep26.txt").read_text(encoding="utf-8")
    r = extract_bank_position(t, date(2026, 9, 30), fy)
    assert r["found"]
    assert r["current"]["loans"] == pytest.approx(loans) and r["current"]["deposits"] == pytest.approx(deposits)
    assert r["prior"]["loans"] == pytest.approx(prior_loans)


def test_borrowing_raised_and_cash_at_the_end_from_the_cash_flow_statement():
    t = (FIX / "pabc_bank_sep26.txt").read_text(encoding="utf-8")
    r = extract_cashflow(t, t.splitlines()[0])
    assert r["current"]["borrowing_raised"] == pytest.approx(12_015_828e3) and r["current"]["cash_end"] == pytest.approx(13_053_313e3)
    t = (FIX / "lofc_bank_sep26.txt").read_text(encoding="utf-8")
    assert extract_cashflow(t, t.splitlines()[0])["current"]["cfo"] < 1e12               # full rupees, not thousands


def test_bank_reading_growth_and_words():
    s = session()
    pabc(s)
    for d, l, dep in ((date(2025, 9, 30), 194.15e9, 217.26e9), (date(2025, 12, 31), 208.05e9, 231.04e9), (date(2026, 6, 30), 238.55e9, 271.24e9),
                      (date(2026, 9, 30), 243.45e9, 274.89e9)):
        s.add(BankFigure(symbol="PABC.N0000", period_end=d, loans=l, deposits=dep, source="pdf"))
    s.flush()
    b = CF.bank_reading(s, "PABC.N0000", C.periods(s, "PABC.N0000"))
    assert b["growth"]["12m"]["loans_pct"] == pytest.approx(25.39, abs=0.01) and b["growth"]["ytd"]["since"] == "2025-12-31"
    assert b["loans_to_deposits"] == pytest.approx(243.45 / 274.89)
    assert b["words"][0].startswith("Loans grew +25.4% and deposits +26.5% over the last 12 months")
