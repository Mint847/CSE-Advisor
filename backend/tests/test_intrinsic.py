"""Intrinsic value: each formula against a hand-computed answer, then the industry-matched blend."""
import math
from datetime import date
from types import SimpleNamespace as NS

import pytest

from cse_advisor.analysis import intrinsic as I


def test_dcf_one_year_by_hand():
    # cf1 = 110, PV = 110/1.12 = 98.2143; terminal = 110 x 1.05 / 0.07 = 1650, PV = 1473.2143
    r = I.dcf_ev(100, 0.10, 0.05, 0.12, years=1, explicit=1)
    assert r["pv_years"] == pytest.approx(98.214286, abs=1e-5)
    assert r["pv_terminal"] == pytest.approx(1473.214286, abs=1e-5)
    assert r["ev"] == pytest.approx(1571.428571, abs=1e-5)


def test_dcf_with_steady_growth_is_gordon():
    # growing at g from the start, the two-stage DCF collapses to base (1+g) / (r-g) whatever the horizon
    for yrs in (5, 10, 20):
        assert I.dcf_ev(100, 0.05, 0.05, 0.12, years=yrs, explicit=min(5, yrs))["ev"] == pytest.approx(1500.0, rel=1e-9)


def test_growth_fades_in_a_straight_line():
    assert I.growth_path(0.15, 0.05, 10, 5) == pytest.approx([0.15] * 5 + [0.13, 0.11, 0.09, 0.07, 0.05])


def test_dcf_refuses_growth_at_or_above_the_discount_rate():
    with pytest.raises(ValueError):
        I.dcf_ev(100, 0.1, 0.12, 0.12)


def test_residual_income_by_hand():
    # ROE 20% held (no fade), Ke 10%, all profit paid out: excess 10 a year on book 100 for 10 years
    annuity = sum(1 / 1.1 ** t for t in range(1, 11))                       # 6.144567
    r = I.residual_income(100, 0.20, 0.10, payout=1.0, years=10, fade_to=0.20)
    assert r["value"] == pytest.approx(100 + 10 * annuity, abs=1e-6)        # 161.4457
    assert I.residual_income(100, 0.10, 0.10, 0.5)["value"] == pytest.approx(100.0)   # ROE = Ke: worth its book value
    assert I.residual_income(100, 0.05, 0.10, 0.5)["value"] < 100            # ROE below Ke: below book


def test_ddm_steady_growth_is_gordon():
    assert I.ddm(1.0, 0.05, 0.05, 0.10) == pytest.approx(21.0)
    assert I.ddm(1.0, 0.10, 0.05, 0.10) > 21.0


def test_earnings_based_dividend_model():
    # paying out already the mature share (1 - 5%/10% = 50%) and growing at 5% throughout: Gordon on 10 x 1.05 x 0.5
    assert I.ddm_earnings(10, 0.5, 0.05, 0.05, 0.10) == pytest.approx(105.0)
    # a bank keeping 80% of its profit today is worth more than its small dividend alone suggests
    assert I.ddm_earnings(10, 0.2, 0.10, 0.05, 0.15) > I.ddm(2.0, 0.10, 0.05, 0.15)


def test_earnings_power_value_by_hand():
    assert I.epv(100, 0.10, 200, 10) == pytest.approx(50.0)                 # (100 x 0.7 / 0.1 - 200) / 10


def test_graham_lines():
    assert I.graham_number(4, 25) == pytest.approx(math.sqrt(2250))
    assert I.graham_number(-1, 25) is None
    assert I.graham_revised(2.0, 5.0, 10.0) == pytest.approx(2 * 18.5 * 0.44)


def test_reverse_dcf_recovers_a_planted_growth_rate():
    price = I.dcf_ev(100, 0.08, 0.05, 0.13)["ev"]
    g = I.solve(lambda gg: I.dcf_ev(100, gg, 0.05, 0.13)["ev"], price, -0.5, 0.8)
    assert g == pytest.approx(0.08, abs=1e-6)
    assert I.solve(lambda gg: gg, 5.0, 0, 1) is None


def _years(fcf, ni, rev, dps=1.0, debt=100.0):
    return [NS(fy_end=date(2021 + i, 3, 31), fcf=f, net_income=n, revenue=r, ebitda=n * 2, total_debt=debt, dps=dps, eps=None)
            for i, (f, n, r) in enumerate(zip(fcf, ni, rev))]


def x_ordinary(**k):
    x = {"symbol": "ABC.N0000", "price": 50.0, "shares": 100.0, "industry": "Food: Major Diversified", "sector": "Consumer Non-Durables",
         "profile": "asset_light", "eps_ttm": 4.0, "net_income_ttm": 400.0, "eps_growth": 0.1, "nav": 30.0, "nav_as_of": "2026-09-30",
         "dividend_12m": 2.0, "years": _years([300, 320, 350, 380, 400], [300, 320, 350, 380, 400], [3000, 3200, 3500, 3800, 4000]),
         "fin": {"total_debt": 100.0, "cash": 50.0, "net_debt": 50.0, "interest_rate": 11.0, "oper_income_ttm": 600.0, "ebitda_ttm": 800.0, "roe_fy": 13.0},
         "cf_ttm": {"fcf": 400.0, "verified": True}, "beta": 1.0, "beta_source": "test", "rf": {"pct": 10.0, "as_of": "2026-11-28", "source": "test"}}
    x.update(k)
    return x


def test_ordinary_company_blends_dcf_epv_and_dividends():
    v = I.value(x_ordinary())
    assert v["available"] and v["main_model"] == "dcf"
    assert set(v["weights"]) == {"dcf", "epv", "ddm"}
    assert sum(v["weights"].values()) == pytest.approx(1.0)
    assert v["bear"] <= v["base"] <= v["bull"]
    assert v["scenario"] == {"g1_pp": 3.0, "ke_pp": 1.5, "tg_pp": 1.0}               # what bear / bull change, for the card's explainer
    assert v["inputs"]["ke_pct"] == pytest.approx(10 + (0.67 + 0.33) * 6.0)        # Rf 10% + Blume beta 1.0 x ERP 6%
    assert v["mos_pct"] == pytest.approx((v["base"] / 50 - 1) * 100, abs=1e-4)
    assert "price assumes" in v["implied"]["text"]
    # the sensitivity grid: a higher cost of equity gives a lower value, faster terminal growth a higher one
    rows = v["sensitivity"]["rows"]
    assert rows[0]["values"][2] > rows[2]["values"][2] > rows[4]["values"][2]
    assert rows[2]["values"][0] < rows[2]["values"][2] < rows[2]["values"][4]
    assert v["grade"] == "A"


def test_negative_free_cash_flow_drops_the_dcf_and_reweights():
    v = I.value(x_ordinary(years=_years([-300, -320, -50, -380, -400], [300, 320, 350, 380, 400], [3000, 3200, 3500, 3800, 4000])))
    assert "dcf" not in v["weights"] and v["models"].get("dcf") is None
    assert v["available"] and sum(v["weights"].values()) == pytest.approx(1.0)


def test_bank_uses_excess_return_not_dcf():
    v = I.value(x_ordinary(profile="lender", industry="Regional Banks"))
    assert v["main_model"] == "ri" and "dcf" not in v["models"]
    assert "book value plus the return earned above the cost of equity" in v["why_model"]
    assert v["implied"]["what"] == "return on equity"


def test_holding_company_leads_on_net_assets():
    v = I.value(x_ordinary(profile="holding", industry="Industrial Conglomerates"))
    assert v["main_model"] == "nav" and v["weights"]["nav"] == pytest.approx(0.6)
    assert any("below their net assets" in n for n in v["notes"])


def test_what_if_overrides_move_the_value():
    a = I.value(x_ordinary())["base"]
    assert I.value(x_ordinary(), {"erp_pct": 8.0})["base"] < a
    assert I.value(x_ordinary(), {"g1_pct": 15.0})["base"] > a


def test_no_shares_no_value():
    v = I.value(x_ordinary(shares=None))
    assert not v["available"] and v["reason"] == "shares in issue unknown"


def test_values_rounded_to_six_decimals_for_four_shown():
    v = I.value(x_ordinary())
    assert v["base"] == round(v["base"], 6)
    assert all(m["value"] is None or m["value"] == round(m["value"], 6) for m in v["models"].values())
