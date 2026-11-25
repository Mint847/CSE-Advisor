"""The RATES outlook: bill pricing (with its hysteresis and the settling rule), inflation and the real rate, the stance,
shares vs T-bills with taxes, auction demand, the monthly figures, and the signal alerts firing once each."""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from cse_advisor import lk_rates as L
from cse_advisor import rates_alerts, rates_outlook as O
from cse_advisor.db import AlertEvent, MacroDaily, MarketDaily, RateEvent

C = {**O.cfg(), "pricing_bp": 40, "pricing_exit_bp": 30, "settle_days": 45, "tbill_tax_pct": 0.0, "dividend_tax_pct": 15.0,
     "auction_weak_pct": 75, "gap_flip_pp": 0.5}
TODAY = date(2026, 11, 23)


def year_of(spread_bp: float, last: float) -> list[tuple[date, float]]:
    """52 weekly spreads at `spread_bp`, then the latest at `last`."""
    d0 = TODAY - timedelta(days=7 * 53)
    return [(d0 + timedelta(days=7 * i), spread_bp) for i in range(52)] + [(TODAY - timedelta(days=2), last)]


# ---------------------------------------------------------------- bill pricing
def test_spreads_use_the_rate_in_force_on_the_auction_day():
    sp = O.spreads([(date(2026, 11, 18), 9.95), (date(2026, 11, 25), 10.1)], [(date(2026, 9, 30), 8.75), (date(2026, 11, 20), 9.0)])
    assert sp == [(date(2026, 11, 18), 120.0), (date(2026, 11, 25), 110.0)]


def test_pricing_hike_cut_none_and_hysteresis():
    assert O.pricing_from(year_of(100, 150), TODAY, C)["verdict"] == "hike"
    assert O.pricing_from(year_of(100, 50), TODAY, C)["verdict"] == "cut"
    p = O.pricing_from(year_of(100, 120), TODAY, C)
    assert p["verdict"] == "none" and p["usual_bp"] == 100 and p["excess_bp"] == 20
    assert O.pricing_from(year_of(100, 135), TODAY, C, prev="hike")["verdict"] == "hike"     # holds the call above 30 bp
    assert O.pricing_from(year_of(100, 125), TODAY, C, prev="hike")["verdict"] == "none"
    assert O.pricing_from(year_of(100, 135), TODAY, C, prev="none")["verdict"] == "none"
    assert O.pricing_from(year_of(100, 150)[-5:], TODAY, C)["verdict"] == "unknown"           # too few auctions


def test_a_call_against_a_fresh_change_reads_as_settling():
    p = O.pricing_from(year_of(100, 50), TODAY, C, last_change=(TODAY - timedelta(days=10), 50))
    assert p["verdict"] == "none" and p["settling"]
    assert O.pricing_from(year_of(100, 50), TODAY, C, last_change=(TODAY - timedelta(days=10), -50))["verdict"] == "cut"
    assert O.pricing_from(year_of(100, 50), TODAY, C, last_change=(TODAY - timedelta(days=120), 50))["verdict"] == "cut"


# ---------------------------------------------------------------- inflation, stance
def _seed(s, cpi=(5.5, 7.3, 8.0, 8.3), opr=9.0):
    for i, v in enumerate(cpi):
        s.add(MacroDaily(code=L.CPI, date=date(2026, 7 + i, 28), close=v))
    s.add(MacroDaily(code=L.OPR, date=date(2026, 11, 20), close=opr))


def test_inflation_zone_trend_and_real_rate():
    S = L.SessionLocal
    with S.begin() as s:
        _seed(s)
    with S() as s:
        i = O.inflation(s, TODAY)
    assert i["value"] == 8.3 and i["zone"] == "above" and i["trend"] == "rising" and i["real_rate"] == pytest.approx(0.7)
    assert "above the 3–7% band" in i["text"] and "tight in real terms" in i["text"]


def test_stance_from_its_parts():
    infl = {"zone": "above", "trend": "rising", "value": 8.3, "target": 5.0, "band": 2.0}
    hike = {"date": TODAY - timedelta(days=3), "change_bp": 25}
    st = O.stance_from(hike, "hike", 30, infl, TODAY, C)
    assert st["label"] == "Tightening" and st["score"] == 4 and len(st["parts"]) == 4
    st = O.stance_from(hike, "none", -27, infl, TODAY, C)
    assert st["label"] == "On hold" and st["lean"] == "leaning tighter"
    cut = {"date": TODAY - timedelta(days=40), "change_bp": -50}
    low = {"zone": "below", "trend": "falling", "value": 1.5, "target": 5.0, "band": 2.0}
    assert O.stance_from(cut, "cut", -40, low, TODAY, C)["label"] == "Easing"
    old = O.stance_from({"date": TODAY - timedelta(days=400), "change_bp": 100}, None, None, None, TODAY, C)
    assert old["label"] == "On hold" and old["parts"][0]["sign"] == 0 and "too long ago" in old["parts"][0]["text"]


# ---------------------------------------------------------------- shares vs T-bills
def test_yield_gap_with_taxes():
    g = O.gap_from(10.9, 3.1, 9.95, C)
    assert g["earnings_yield"] == pytest.approx(9.17) and g["bill_net"] == 9.95 and g["gap_pp"] == pytest.approx(-0.78)
    assert g["dividend_yield_net"] == pytest.approx(2.635, abs=0.01) and g["dy_gap_pp"] == pytest.approx(-7.31, abs=0.01)
    taxed = O.gap_from(10.9, 3.1, 9.95, {**C, "tbill_tax_pct": 10})
    assert taxed["bill_net"] == pytest.approx(8.96, abs=0.01) and taxed["gap_pp"] > 0
    assert O.gap_from(None, 3.1, 9.95, C) is None and O.gap_from(10.9, None, None, C) is None


# ---------------------------------------------------------------- auctions, monthly
def test_auction_demand_from_the_reports():
    from pathlib import Path
    BILLS = L.feed_items((Path(__file__).parent / "fixtures" / "rates" / "search_bills.xml").read_text(encoding="utf-8"))
    S = L.SessionLocal
    with S.begin() as s:
        for it in BILLS:
            if L.kind_of(it["title"]) == "bills" and (p := L.parse_bills(it)):
                L.store_bills(s, p, it["url"])
    with S() as s:
        rows = O.auction_rows(s)
        a = O.auctions(s, date(2026, 11, 20))
    nov18 = next(r for r in rows if r["date"] == "2026-11-18")
    assert nov18["offered"] == 90 and nov18["sold"] == 80.19 and nov18["ratio"] == pytest.approx(0.891, abs=0.001)
    assert nov18["tenors"]["3"] == {"yield": 9.35, "change_bp": 0.0, "offered": 45.0, "sold": 63.56}
    nov4 = next(r for r in rows if r["date"] == "2026-11-04")
    assert nov4["ratio"] < 0.75                                                             # 65.9 of 90: weak
    assert a["text"].startswith("Last auction 2026-11-18: 80.2 bn sold of 90 bn offered (89%)")
    assert a["after"]["weak"]["n"] == 1 and a["after"]["weak"]["median_bp"] == 0


def test_after_weak_auctions():
    rows = [{"ratio": r, "tenors": {"12": {"yield": y}}} for r, y in ((0.6, 10.0), (0.9, 10.2), (1.1, 10.2), (0.7, 10.1), (0.95, 10.3))]
    a = O.after_weak(rows, 0.75)
    assert a["weak"] == {"n": 2, "median_bp": 20.0, "up": 1.0} and a["normal"]["n"] == 2


def test_year_on_year_growth():
    pts = [(date(2025, 9, 30), 100.0), (date(2025, 10, 31), 110.0), (date(2026, 9, 30), 120.0), (date(2026, 10, 31), 121.0)]
    assert O._yoy(pts) == [(date(2026, 9, 30), 20.0), (date(2026, 10, 31), 10.0)]


# ---------------------------------------------------------------- the signal alerts
def test_signal_items_once_each_with_hysteresis():
    pr = {"verdict": "none", "m12": {"spread_bp": 120, "usual_bp": 120, "date": "2026-11-18"}}
    infl = {"real_rate": 0.7, "value": 8.3, "opr": 9.0, "date": "2026-10-28"}
    gap = {"gap_pp": -0.78, "earnings_yield": 9.17, "bill_net": 9.95, "pe": 10.9}
    auc = [{"date": "2026-11-04", "ratio": 0.73, "sold": 65.9, "offered": 90.0}]
    items, st = rates_alerts.signal_items({}, pr, infl, gap, auc, C, TODAY)
    assert items == [] and st["pricing"] == "none" and st["real"] == "+" and st["gap"] == "-" and st["weak_seen"] == ["2026-11-04"]
    # the bills now price a hike; inflation above the policy rate; a new weak auction; the gap still inside ±0.5
    pr2 = {"verdict": "hike", "m12": {"spread_bp": 170, "usual_bp": 120, "date": "2026-11-25"}}
    infl2 = {**infl, "real_rate": -0.3, "value": 9.3}
    auc2 = auc + [{"date": "2026-11-25", "ratio": 0.6, "sold": 54.0, "offered": 90.0}]
    items, st2 = rates_alerts.signal_items(st, pr2, infl2, {**gap, "gap_pp": 0.3}, auc2, C, TODAY)
    kinds = sorted(i["data"]["signal"] for i in items)
    assert kinds == ["pricing", "real_rate", "weak_auction"] and st2["gap"] == "-"
    assert all(i["tg_level"] == "big" for i in items)
    assert "pricing a hike" in next(i for i in items if i["data"]["signal"] == "pricing")["inbox"]
    assert "turned negative" in next(i for i in items if i["data"]["signal"] == "real_rate")["inbox"]
    again, _ = rates_alerts.signal_items(st2, pr2, infl2, {**gap, "gap_pp": 0.3}, auc2, C, TODAY)
    assert again == []
    flip, st3 = rates_alerts.signal_items(st2, pr2, infl2, {**gap, "gap_pp": 0.6}, auc2, C, TODAY)
    assert [i["data"]["signal"] for i in flip] == ["yield_gap"] and st3["gap"] == "+" and "Shares now earn more" in flip[0]["inbox"]


def test_signals_end_to_end_first_run_quiet(monkeypatch):
    from cse_advisor import accounts, alerts, telegram_bot, world_alerts
    S = L.SessionLocal
    monkeypatch.setattr(alerts, "SessionLocal", S)
    monkeypatch.setattr(accounts, "telegram_owner", lambda s: "local")
    sent: list[str] = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    with S.begin() as s:
        _seed(s)
        s.add(MarketDaily(date=date(2026, 11, 23), per=10.9, dy=3.1))
        s.add(MacroDaily(code=L.BILLS[12], date=date(2026, 11, 18), close=9.95))
    assert rates_alerts.signals(today=TODAY) == {"events": 0, "telegram": 0}
    with S.begin() as s:
        s.add(MacroDaily(code=L.CPI, date=date(2026, 11, 28), close=9.4))                 # CCPI jumps above the policy rate
    out = rates_alerts.signals(today=TODAY)
    assert out["events"] == 1 and out["telegram"] == 1 and "real policy rate turned negative" in sent[-1]
    assert rates_alerts.signals(today=TODAY)["events"] == 0
    with S() as s:
        assert s.scalar(select(AlertEvent.kind).where(AlertEvent.kind == "rates")) == "rates"


def test_preview_goes_into_the_heads_up(monkeypatch):
    from cse_advisor import accounts, alerts, telegram_bot
    S = L.SessionLocal
    monkeypatch.setattr(alerts, "SessionLocal", S)
    monkeypatch.setattr(accounts, "telegram_owner", lambda s: "local")
    sent: list[str] = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    with S.begin() as s:
        _seed(s)
        s.add(RateEvent(id="decision:2027-01-28", kind="decision", date=date(2027, 1, 28), title="Interest Rate Decision", forecast=9.0, previous=9.0))
    L.heads_up(date(2027, 1, 27))
    assert "Going in: bills: not enough auctions yet; CCPI 8.3% vs the 5% target; stance:" in sent[-1]
