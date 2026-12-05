"""What the three cash flows say, read for the industry."""
from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor.analysis import cashflow as CF
from cse_advisor.db import AnnualFigure, Base, CashFlow, EarningsCompany, ListedMeta


def test_profiles_from_tradingview_industries_and_the_conglomerate_list():
    assert CF.profile_of("Regional Banks") == "lender"
    assert CF.profile_of("Life/Health Insurance") == "insurer"
    assert CF.profile_of("Hotels/Resorts/Cruise lines") == "capital_heavy"
    assert CF.profile_of("Real Estate Development") == "developer"
    assert CF.profile_of("Tobacco") == "asset_light"
    assert CF.profile_of("Financial Conglomerates") == "holding"          # KZOO, CINV: investment companies, not lenders
    assert CF.profile_of("Food Retail", symbol="JKH.N0000") == "holding"   # TradingView files JKH under one business
    assert CF.profile_of("Hotels/Resorts/Cruise lines", symbol="SPEN.N0000") == "holding"
    assert CF.profile_of(None, "Finance") == "lender"


def test_life_cycle_stage_from_the_signs():
    assert CF.stage(10, -5, -3) == "mature"
    assert CF.stage(10, -5, 3) == "growth"
    assert CF.stage(-10, -5, 3) == "introduction"
    assert CF.stage(-10, 5, -3) == "decline"
    assert CF.stage(10, 5, 3) == "shake_out"
    assert CF.stage(None, 1, 1) is None


def verdicts(p, **k):
    args = dict(cfo=None, cfi=None, cff=None, fcf=None, profit=None, capex=None, divs=None, fcf_5y=None) | k
    return {x["key"]: x for x in CF._flow_verdicts(p, args["cfo"], args["cfi"], args["cff"], args["fcf"], args["profit"], args["capex"],
                                                   args["divs"], args["fcf_5y"])}


def test_the_same_signs_read_differently_by_industry():
    bank = verdicts("lender", cfo=-60e9, cfi=-70e9, cff=110e9)
    assert bank["cfo"]["verdict"] == "not meaningful" and bank["cff"]["verdict"] == "normal for this industry"
    assert "fcf" not in verdicts("lender", cfo=1e9, fcf=1e9)                       # free cash flow means little for a lender
    shop = verdicts("asset_light", cfo=-1e9, profit=2e9)
    assert shop["cfo"]["verdict"] == "negative" and "red flag" in shop["cfo"]["industry"]
    dev = verdicts("developer", cfo=-1e9, profit=2e9)
    assert dev["cfo"]["verdict"] == "normal for this industry"
    hotel = verdicts("capital_heavy", cfo=5e9, cfi=-12e9, capex=-11e9, fcf=-6e9, fcf_5y=4e9)
    assert hotel["cfi"]["verdict"] == "normal for this industry" and hotel["fcf"]["verdict"] == "normal for this industry"
    shop2 = verdicts("asset_light", cfo=5e9, cfi=-12e9, capex=-11e9, fcf=-6e9, fcf_5y=-4e9)
    assert shop2["cfi"]["verdict"] == "watch" and shop2["fcf"]["verdict"] == "negative"


def test_profit_not_turning_into_cash_is_a_watch():
    v = verdicts("asset_light", cfo=1e9, profit=4e9)
    assert v["cfo"]["verdict"] == "watch" and "earnings quality" in v["cfo"]["text"]


def test_selling_assets_to_cover_a_shortfall():
    v = verdicts("asset_light", cfo=-2e9, cfi=3e9)
    assert v["cfi"]["verdict"] == "negative"
    v = verdicts("holding", cfo=-2e9, cfi=3e9)
    assert v["cfi"]["verdict"] == "neutral"                                         # portfolio turnover for an investment company


def session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, expire_on_commit=False)()


def test_reading_for_a_company_with_quarters_and_history_and_its_scorecard_row():
    s = session()
    s.add(ListedMeta(symbol="CTC.N0000", name="CTC", sector="Consumer Non-Durables", industry="Tobacco", market_cap=340e9))
    s.add(EarningsCompany(symbol="CTC.N0000", shares=187.3e6, net_income_ttm=30e9, tv_fin={"fy_end": "2025-12-31"}))
    for p, cfo in ((date(2025, 12, 31), 6e9), (date(2026, 3, 31), 2.1e9), (date(2026, 6, 30), 5.2e9), (date(2026, 9, 30), 10.4e9)):
        s.add(CashFlow(symbol="CTC.N0000", period_end=p, period_type="Q", months=3, cfo=cfo, cfi=-0.05e9, cff=-6e9, capex=-0.05e9, fcf=cfo - 0.05e9,
                       dividends_paid=-6e9, source="derived", status="verified"))
    for i, y in enumerate(range(2021, 2026)):
        s.add(AnnualFigure(symbol="CTC.N0000", fy_end=date(y, 12, 31), revenue=150e9 + i * 10e9, net_income=25e9 + i * 1e9, fcf=24e9 + i * 1e9))
    s.flush()
    r = CF.reading(s, "CTC.N0000", price=1821.0)
    assert r["profile"]["key"] == "asset_light" and r["ttm"]["basis"] == "last four quarters"
    assert r["stage"]["key"] == "mature" and r["overall"]["label"] == "Strong"
    assert r["ratios"]["cfo_to_profit"] == round(23.7e9 / 30e9, 6)
    assert abs(r["ratios"]["fcf_yield_pct"] - (23.5e9 / (1821 * 187.3e6) * 100)) < 1e-4
    assert {f["key"] for f in r["flows"]} == {"cfo", "cfi", "cff", "fcf"}
    assert len(r["quarters"]) == 4 and len(r["years"]) == 5
    row = CF.scorecard_row(r)
    assert row["weight"] == 0 and row["signal"] == "Cash flow" and "not counted" in row["why"]


def test_no_figures_yet():
    s = session()
    r = CF.reading(s, "NEW.N0000")
    assert not r["available"] and r["ttm"] is None and CF.scorecard_row(r) is None
