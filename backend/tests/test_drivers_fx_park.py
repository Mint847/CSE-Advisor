"""DRV, FX and PARK: remittance headlines, the World Bank sheet, month-on-calendar changes, sector baskets and the link,
FX rows (INR/LKR from USD rates), and the where-to-park comparison after tax and inflation."""
import io
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from cse_advisor import drivers as D
from cse_advisor import fxcom, park
from cse_advisor import lk_rates as L
from cse_advisor.db import MacroDaily, MarketDaily, UserPref


@pytest.mark.parametrize("title,published,want", [
    ("Sri Lanka worker remittances up 3.3-pct to US$735.6mn in Oct; likely record high in 2026", "2026-11-10", (date(2026, 10, 31), 735.6)),
    ("Sri Lanka worker remittances up 27-pct to USD 673.4mn in November 2025", "2025-12-14", (date(2025, 11, 30), 673.4)),
    ("Sri Lanka September remittances up 15.2-pct to $555.6mn, $4.8 bn to date", "2024-10-12", (date(2024, 9, 30), 555.6)),
    ("Sri Lanka worker remittances up 43.2-pct to US$900mn in December", "2026-01-10", (date(2025, 12, 31), 900.0)),   # last year's December
    ("Sri Lanka remittances reach $3bn in first five months, up 18.2-pct", "2025-06-07", None),
    ("Sri Lanka official remittances up 57-pct to $5.97 bln in 2023; improved FX policy helps", "2024-01-06", None),
    ("Sri Lanka worker remittances up 25.2-pct in September 2025", "2025-10-10", None),
    ("Sri Lanka official remittances cross $2bn in Jan-April 2024", "2024-05-11", None),
])
def test_remittance_headlines(title, published, want):
    assert D.parse_remittance(title, datetime.fromisoformat(published)) == want


def test_world_bank_sheet():
    rows = [[None] * 4 for _ in range(4)] + [[None, "Crude oil, Brent", "Tea, Colombo", "Rubber, RSS3"], [None, "($/bbl)", "($/kg)", "($/kg)"],
                                              ["2026M09", 70.1, 3.73, 2.75], ["2026M10", 66.2, 3.75, "…"]]
    buf = io.BytesIO()
    with pd.ExcelWriter(buf) as w:
        pd.DataFrame(rows).to_excel(w, sheet_name="Monthly Prices", header=False, index=False)
    got = D.wb_series(buf.getvalue())
    assert got["wb_tea_col"] == [(date(2026, 9, 30), 3.73), (date(2026, 10, 31), 3.75)] and got["wb_rubber"] == [(date(2026, 9, 30), 2.75)]
    assert "wb_coconut" not in got


def test_year_on_year_uses_the_calendar_not_the_row_before():
    pts = [(date(2025, 10, 31), 712.0), (date(2026, 3, 31), 815.0), (date(2026, 10, 31), 735.6)]       # months missing in between
    ch = D.change(D.monthly(pts), "yoy")
    assert list(ch.index.date) == [date(2026, 10, 31)] and ch.iloc[0] == pytest.approx(735.6 / 712 - 1)


def test_basket_and_link():
    days = pd.bdate_range("2014-01-01", "2026-10-31")
    rng = np.random.default_rng(4)
    drv_m = pd.Series(rng.normal(0, 0.05, len(pd.date_range("2014-01-31", "2026-10-31", freq="ME"))), index=pd.date_range("2014-01-31", "2026-10-31", freq="ME"))
    lvl = (1 + drv_m).cumprod()
    # a stock whose monthly return is half the driver's change the same month, plus noise; and a 1:10 split it must ignore
    px_m = (1 + 0.5 * drv_m + rng.normal(0, 0.02, len(drv_m))).cumprod() * 100
    daily = px_m.reindex(days, method="bfill").dropna()
    daily[daily.index >= "2020-06-01"] /= 10
    bk = D.basket_returns({"A.N0000": daily})
    assert bk.abs().max() <= 0.5
    same = D.link(D.change(lvl, "mom"), bk, 0)
    assert same["clear"] and same["r"] > 0.5 and same["n"] > 100
    assert D.link(D.change(lvl, "mom"), bk.iloc[:5], 0)["r"] is None          # under 12 months: no figure


def test_words():
    dr = {**D.DRIVERS[3]}
    assert D.words(dr, {"r": 0.07, "n": 171, "clear": False}, {"r": 0.17, "n": 171, "clear": True}) == (
        "When car registrations grew faster than a year before, motor trade shares tended to do better the next month "
        "(r = +0.17, n = 171 months: clear, but a loose link).")
    assert D.words(dr, {"r": None, "n": 3}, {"r": None, "n": 3}) == "Not enough months of both to compare yet."


# ---------------------------------------------------------------- FX
def test_fx_rows_and_inr_from_usd():
    S = fxcom.SessionLocal
    with S.begin() as s:
        for d, usd_lkr, usd_inr in ((date(2025, 11, 24), 300.0, 84.0), (date(2026, 10, 24), 330.0, 88.0), (date(2026, 11, 24), 332.5, 88.6)):
            s.add(MacroDaily(code="usdlkr", date=d, close=usd_lkr))
            s.add(MacroDaily(code="usdinr", date=d, close=usd_inr))
        s.add(MacroDaily(code="wb_tea_col", date=date(2026, 9, 30), close=3.73))
        s.add(MacroDaily(code="wb_tea_col", date=date(2026, 10, 31), close=3.75))
    with S() as s:
        v = fxcom.view(s, date(2026, 11, 24))
    codes = [r["code"] for r in v["fx"]]
    assert codes[:2] == ["usdlkr", "inrlkr"] and "usdinr" not in codes
    inr = next(r for r in v["fx"] if r["code"] == "inrlkr")
    assert inr["value"] == pytest.approx(332.5 / 88.6) and inr["y1"] == pytest.approx((332.5 / 88.6) / (300 / 84) - 1)
    tea = next(r for r in v["commodities"] if r["code"] == "wb_tea_col")
    assert tea["d1"] is None and tea["value"] == 3.75


def test_fx_top_up_first_time_long_then_short(monkeypatch):
    asked: list[int] = []
    def fake(code, n):
        asked.append(n)
        return [{"ts": datetime(2026, 11, 24), "close": 1.5}]
    out = fxcom.top_up(fetch=fake)
    assert set(out) == set(fxcom.SERIES) and set(asked) == {1300}


# ---------------------------------------------------------------- PARK
def test_end_value_and_real_rate():
    assert park.end_value(1_000_000, 10, 6) == pytest.approx(1_050_000)
    assert park.end_value(1_000_000, 10, 36) == pytest.approx(1_331_000)
    assert park.real_rate(9.95, 8.3) == pytest.approx((1.0995 / 1.083 - 1) * 100)


def test_park_compare_after_tax(monkeypatch):
    S = L.SessionLocal
    with S.begin() as s:
        s.add(MacroDaily(code=L.BILLS[12], date=date(2026, 11, 18), close=9.95))
        s.add(MacroDaily(code=L.CPI, date=date(2026, 10, 31), close=8.3))
        s.add(MarketDaily(date=date(2026, 11, 23), dy=3.1))
        s.add(UserPref(user_id="u", key=park.PREF_KEY, value={"fd": [{"bank": "Bank A", "months": 12, "rate": 10.5}, {"bank": "Bank B", "months": 6, "rate": 9.0}], "fund": 9.2}))
    with S() as s:
        out = park.compare(s, "u", 1_000_000, 12)
    by = {r["kind"]: r for r in out["rows"]}
    assert by["gov"]["label"] == "12-month T-bill" and by["gov"]["net"] == 9.95 and by["gov"]["end"] == 1_099_500
    assert by["fd"]["label"] == "Bank A fixed deposit (12 months)" and by["fd"]["net"] == pytest.approx(9.45)       # 10% tax
    assert by["shares"]["net"] == pytest.approx(2.635) and by["fund"]["net"] == 9.2
    assert [r["kind"] for r in out["rows"]] == ["gov", "fd", "fund", "shares"] and not out["missing_fd"]
    assert by["gov"]["real"] == pytest.approx(round((1.0995 / 1.083 - 1) * 100, 2))
