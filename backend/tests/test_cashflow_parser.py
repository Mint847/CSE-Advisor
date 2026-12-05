"""The cash flow page reader, on real CSE interim statements (text as pypdf reads it, trimmed to the cash flow pages)."""
from pathlib import Path

import pytest

from cse_advisor.analysis.cashflow_parser import extract_cashflow

FIX = Path(__file__).parent / "fixtures" / "cashflow"


def read(name: str) -> dict:
    t = (FIX / f"{name}.txt").read_text(encoding="utf-8")
    return extract_cashflow(t, t.splitlines()[0].lstrip("# "))


def near(a: float, b: float, tol: float = 0.6) -> bool:
    return abs(a - b) <= tol


# (fixture, unit, CFO, CFI, CFF, net change) in Rs mn, the Group column, current year to date
CASES = [
    ("jkh_sep26", "Rs '000", 18_826.897, -22_679.343, -19_840.862, -23_693.308),    # Group page first, Company page later
    ("jkh_jun26", "Rs '000", 12_334.943, 6_586.820, -13_553.650, 5_368.113),
    ("jkh_mar26", "Rs '000", 25_856.6, -23_477.9, -5_875.2, -3_496.6),               # the year: TradingView's FY agrees
    ("hayl_sep26", "Rs '000", 7_320.992, -35_385.892, 630.906, -27_433.994),         # last year's columns printed before the label
    ("ctc_sep26", "Rs millions", 17_693, -122, -20_171, -2_600),                     # "all amounts in Sri Lanka Rupees millions"
    ("ael_sep26", "rupees", 2_750.215958, -3_541.230992, 917.402895, 126.387863),    # full rupees, no unit line
    ("comb_sep26", "Rs '000", 5_039.823, 1_297.496, -8_537.605, -2_200.286),         # Group | Bank
    ("cars_sep26", "Rs '000", 14_572.2, -21_297.7, -2_292.6, -9_018.2),              # "Sri Lankan Rupees Thousands"; Company page first
    ("dipd_sep26", "Rs '000", 929.204, -4_401.812, 2_387.081, -1_085.527),           # "Net increase / (decrease ) in"
    ("spen_sep26", "Rs '000", -1_936.848, 1_039.0, 1_489.0, 591.1),                  # Rs.’000 with a curly apostrophe
]


@pytest.mark.parametrize("name,unit,cfo,cfi,cff,net", CASES)
def test_real_statements_group_column_and_units(name, unit, cfo, cfi, cff, net):
    r = read(name)
    assert r["found"] and r["entity"] == "Group" and r["unit"] == unit
    c = r["current"]
    assert near(c["cfo"] / 1e6, cfo) and near(c["cfi"] / 1e6, cfi) and near(c["cff"] / 1e6, cff) and near(c["net_change"] / 1e6, net)
    assert r["sum_ok"] is True                     # operating + investing + financing = the printed change in cash
    assert r["prior_sum_ok"] is True               # and the comparative column too


def test_prior_year_column_and_capex_and_dividends():
    r = read("jkh_sep26")
    assert near(r["prior"]["cfo"] / 1e6, 2_849.256)
    assert near(r["current"]["dividends_paid"] / 1e6, -1_771.489)                     # the parent's, not non-controlling
    assert r["current"]["capex"] < 0 and r["current"]["capex"] / 1e6 < -6_286          # PPE plus intangibles
    assert "operating activities" in r["evidence"]["cfo"].lower()


def test_financing_total_without_its_label_is_worked_out_from_the_change_in_cash():
    r = read("bil_sep26")                          # BIL prints the financing total on a line with no label
    assert r["found"] and r["sum_ok"] is None
    assert near(r["current"]["cff"] / 1e6, -11_585.363 + 1_361.017 + 4_921.503)
    assert "worked out" in r["note"]


def test_commentary_in_millions_does_not_set_the_units():
    t = (FIX / "ael_sep26.txt").read_text(encoding="utf-8")
    t = t.replace("Cash flows from operating activities", "Revenue grew to Rs. 5 Mn in the period\nCash flows from operating activities", 1)
    r = extract_cashflow(t, "Interim Financial Statements Six Months Ended 30 September 2026")
    assert r["unit"] == "rupees"


def test_no_statement():
    r = extract_cashflow("Statement of profit or loss\nRevenue 1,000 900\nResults from operating activities 100 90\n", "Quarter ended 30th June 2026")
    assert not r["found"] and "no cash flow statement" in r["note"]


def test_operating_line_of_the_income_statement_is_not_a_cash_flow():
    t = "Results from operating activities 3,562,685 1,050,583\nNet cash from investing activities (10) (5)\n"
    assert not extract_cashflow(t)["found"]
