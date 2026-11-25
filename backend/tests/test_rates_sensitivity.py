"""Rate-sensitive stocks: the weekly rate beta (recovers a known slope, says "no clear link" on noise), gaps in the
rate series and in prices, the split filter, and a whole run on a small in-memory market."""
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from cse_advisor import rates_sensitivity as R
from cse_advisor.db import ListedMeta, MacroDaily, MarketClose, MarketDaily, RateEvent

FRIDAYS = pd.date_range("2022-01-07", periods=220, freq="W-FRI")


def test_beta_recovers_a_known_slope():
    rng = np.random.default_rng(1)
    dy = pd.Series(rng.normal(0, 0.3, len(FRIDAYS)), index=FRIDAYS)
    r = -0.02 * dy + pd.Series(rng.normal(0, 0.01, len(FRIDAYS)), index=FRIDAYS)
    b = R.beta(r, dy)
    assert b["beta"] == pytest.approx(-0.02, abs=0.003) and b["t"] < -5 and b["n"] == len(FRIDAYS)
    assert R.words(b, {"beta": 0.0}) == "fell about 2.1% per 1 pp rise in T-bill yields (more hurt than the ASPI)"


def test_no_clear_link_on_noise_and_too_few_weeks():
    rng = np.random.default_rng(7)
    dy = pd.Series(rng.normal(0, 0.3, len(FRIDAYS)), index=FRIDAYS)
    r = pd.Series(rng.normal(0, 0.03, len(FRIDAYS)), index=FRIDAYS)
    b = R.beta(r, dy)
    assert abs(b["t"]) < 2 and R.words(b, None) == "no clear link with rates"
    assert R.beta(r[:30], dy[:30]) is None and R.words(None, None) == "not enough weekly prices"


def test_a_gap_in_the_rate_series_is_not_one_weeks_move():
    days = list(pd.bdate_range("2026-01-05", "2026-01-30")) + list(pd.bdate_range("2026-06-01", "2026-06-12"))
    rate = pd.Series([8.0] * 20 + [10.0] * 10, index=days)
    ch = R.rate_changes(rate)
    assert ch.dropna().abs().max() == 0                       # Jan -> Jun (+2 pp) lands in no week


def test_split_weeks_are_dropped():
    rng = np.random.default_rng(3)
    dy = pd.Series(rng.normal(0, 0.3, len(FRIDAYS)), index=FRIDAYS)
    r = -0.02 * dy
    r.iloc[50] = -0.8                                          # a 1:5 split in raw closes
    assert R.beta(r, dy)["n"] == len(FRIDAYS) - 1


def test_after_decisions_skips_gaps_in_prices():
    days = list(pd.bdate_range("2016-01-04", "2016-03-31")) + list(pd.bdate_range("2021-12-01", "2022-03-31"))
    px = pd.Series(np.linspace(100, 120, len(days)), index=days)
    out = R.after_decisions(px, [(date(2016, 1, 20), "cut"), (date(2018, 6, 1), "cut"), (date(2022, 1, 10), "hike")])
    assert out["cut"]["n"] == 1 and out["hike"]["n"] == 1     # 2018 sits in the gap: skipped


def test_run_on_a_small_market(monkeypatch):
    monkeypatch.setattr(R, "years", lambda: 4)
    rng = np.random.default_rng(5)
    today = date.today()
    days = pd.bdate_range(today - timedelta(days=365 * 4 + 30), today)
    weeks = pd.Series(np.cumsum(rng.normal(0, 0.25, len(days) // 5 + 2)), index=pd.date_range(days[0], periods=len(days) // 5 + 2, freq="W-FRI"))
    rate = 9 + weeks
    S = R.SessionLocal
    with S.begin() as s:
        for d, v in rate.items():
            s.add(MacroDaily(code="lk_tbill_3m", date=d.date(), close=float(v)))
        s.add(ListedMeta(symbol="BANK.N0000", name="A Bank", sector="Finance", industry="Major Banks"))
        s.add(ListedMeta(symbol="LEAS.N0000", name="A Leasing Co", sector="Finance", industry="Finance/Rental/Leasing"))
        wk_rate = rate.reindex(days, method="ffill").bfill()
        px_bank, px_leas, aspi = 100.0, 50.0, 10000.0
        prev = float(wk_rate.iloc[0])
        for d in days:
            ch = float(wk_rate.loc[d]) - prev
            prev = float(wk_rate.loc[d])
            noise = rng.normal(0, 0.004)
            px_bank *= 1 + noise
            px_leas *= 1 - 0.03 * ch + rng.normal(0, 0.004)
            aspi *= 1 + rng.normal(0, 0.004)
            s.add(MarketClose(symbol="BANK.N0000", date=d.date(), close=px_bank))
            s.add(MarketClose(symbol="LEAS.N0000", date=d.date(), close=px_leas))
            s.add(MarketDaily(date=d.date(), aspi=aspi))
        s.add(RateEvent(id="decision:x", kind="decision", date=(days[300]).date(), title="Interest Rate Decision", actual=9.5, previous=9.0))
    out = R.run()
    rows = {r["symbol"]: r for r in out["rows"]}
    assert set(rows) == {"BANK.N0000", "LEAS.N0000"} and rows["LEAS.N0000"]["why"] == "finance" and rows["BANK.N0000"]["why"] == "bank"
    assert rows["LEAS.N0000"]["clear"] and rows["LEAS.N0000"]["beta"] == pytest.approx(-0.03, abs=0.01)
    assert out["rows"][0]["symbol"] == "LEAS.N0000"                 # clear links first, most hurt first
    assert rows["LEAS.N0000"]["after"]["hike"]["n"] == 1
    assert R.saved()["rows"] == out["rows"] and R.for_symbol("LEAS.N0000")["market"] == out["market"]
