"""Phase E (11 Dec 2026): ECO, the Sri Lanka economy page: the headline tiles, the measured links box and the morning
brief's economy line. Everything is read from what other modules store; no network."""
from datetime import date, datetime, timedelta

import pytest

from cse_advisor import brief, eco, econ_api, factor_links, macro, rates_study, telegram_bot
from cse_advisor.auth import User
from cse_advisor.db import CreditRating, GlobalPrice, MacroDaily, MarketDaily, RateEvent

ME = User(uid="local", admin=True)
TODAY = date(2026, 12, 11)


@pytest.fixture()
def S(monkeypatch):
    monkeypatch.setattr(telegram_bot, "enabled", lambda: False)
    monkeypatch.setattr(macro, "links", lambda: {})
    monkeypatch.setattr(rates_study, "saved", lambda: None)
    monkeypatch.setattr(factor_links, "saved", lambda: None)
    return econ_api.SessionLocal


def _series(s, code, rows):
    for d, v in rows:
        s.add(MacroDaily(code=code, date=d, close=v))


def test_tiles_read_the_stored_figures(S):
    with S.begin() as s:
        _series(s, "lk_opr", [(date(2026, 9, 30) + timedelta(days=i), 8.75) for i in range(10)] + [(date(2026, 11, 20), 9.0), (date(2026, 11, 21), 9.0)])
        _series(s, "lk_cpi_yy", [(date(2026, 10, 30), 8.3), (date(2026, 11, 30), 9.4)])
        _series(s, "lk_core_cpi", [(date(2026, 9, 30), 5.4)])
        _series(s, "lk_fer", [(date(2026, 8, 31), 6.929e9), (date(2026, 9, 30), 6.867e9)])
        _series(s, "lk_liq", [(date(2026, 12, 3), 472.0), (date(2026, 12, 7), 450.0)])
        for i, c in enumerate((330.0, 331.0, 332.92)):
            s.add(GlobalPrice(symbol="FX_IDC:USDLKR", date=TODAY - timedelta(days=2 - i), open=c, high=c, low=c, close=c, volume=0))
        s.add(RateEvent(id="fuel:2026-11-29:petrol92", kind="fuel", date=date(2026, 11, 29), title="Petrol 92: Octane 92 reduced by Rs. 30", actual=-30))
        s.add(CreditRating(agency="Fitch", date=date(2025, 12, 1), rating="CCC+", scale="fc", outlook="positive", action="upgrade", title="x"))
        s.add(RateEvent(id="imf:imf_board:2026-12-03", kind="imf_board", date=date(2026, 12, 3), title="IMF approves $340mn for Sri Lanka", actual=340))
    with S() as s:
        t = {x["id"]: x for x in eco.tiles(s, TODAY)}
    assert t["opr"]["text"] == "9.00%" and t["opr"]["change_text"] == "+0.25%" and t["opr"]["date"] == "2026-11-20"   # the last move, not the last day
    assert t["cpi"]["text"] == "9.4%" and t["cpi"]["tone"] == "bad" and "core 5.4%" in t["cpi"]["note"]
    assert t["reserves"]["text"] == "6.87 US$ bn" and t["reserves"]["tone"] == "bad"
    assert t["usdlkr"]["to"] == "/sec/USDLKR" and t["usdlkr"]["tone"] == "bad"                                     # a weaker rupee
    assert t["petrol"]["text"] == "−Rs 30" and t["petrol"]["tone"] == "good" and "last revision 29 Nov" in t["petrol"]["note"]
    assert t["rating"]["text"] == "Fitch CCC+" and "outlook positive" in t["rating"]["note"]
    assert t["imf"]["text"] == "approved" and "US$340mn" in t["imf"]["note"] and t["imf"]["to"] == "/rates#imf"
    assert t["liquidity"]["text"] == "Rs 450 bn"
    assert t["gdp"]["text"] == "–" and t["isb"]["text"] == "–"                                                     # not loaded: a dash, no crash
    assert len(t) == 12


def test_the_links_box_quotes_the_saved_studies_with_n(monkeypatch):
    monkeypatch.setattr(macro, "links", lambda: {"period": "2013-2026", "series": {
        "usdlkr": {"verdict": "one_half", "verdict_together": "held", "verdict_text": "moves with the ASPI: yes, both halves"}},
        "events": {"us_down_2": {"n": 203, "next_mean": -0.86, "next_down_pct": 65.0, "base_mean": 0.04, "base_down_pct": 48.0,
                                 "mean_2013_19": -0.31, "n_2013_19": 67, "mean_2020_26": -1.14, "n_2020_26": 136},
                   "brent_week_up_8": {"n": 34, "same_week": -0.36, "next_week": -0.61}, "avg_week": 0.18}})
    monkeypatch.setattr(rates_study, "saved", lambda: {"by_kind": {"cut": {"^ASPI": {"20": {"n": 18, "median": 0.0237, "up": 0.72, "few": False}}}}})
    monkeypatch.setattr(factor_links, "saved", lambda: {"factors": {"fx": {"label": "USD/LKR"}}, "links": {"fx": {"clear": 9, "tested": 270, "chance": 3.4}}})
    l = eco.links()
    u = l["series"][0]
    assert u["to"] == "/sec/USDLKR" and u["together_words"] == "held in both halves" and u["ahead_words"] == "only in one half of the years"
    us = next(x for x in l["events"] if x["key"] == "us_down_2")
    assert us["n"] == 203 and "-0.86%" in us["text"] and "2020-26 -1.14% (n 136)" in us["text"]
    assert "an average week +0.18%" in next(x for x in l["events"] if x["key"] == "brent_week_up_8")["text"]
    assert l["rates"][0]["n"] == 18 and "+2.4% (median)" in l["rates"][0]["text"]
    assert l["factors"][0]["text"] == "a clear link in 9 of 270 stocks (about 3.4 expected by chance)"
    assert "None of these is a buy or sell signal" in l["note"]


def test_the_links_box_is_empty_not_broken_before_the_studies_run(S):
    l = eco.links()
    assert l["series"] == [] and l["events"] == [] and l["rates"] == [] and l["factors"] == []


def test_the_brief_gets_yesterdays_economy_in_one_line(S):
    yday = TODAY - timedelta(days=1)
    with S.begin() as s:
        s.add(RateEvent(id=f"cpi:{yday}", kind="cpi", date=yday, title="CCPI", actual=9.4, previous=8.3, forecast=9.0))
        s.add(RateEvent(id=f"imf:imf_board:{yday}", kind="imf_board", date=yday, title="IMF approves $340mn", actual=340))
        s.add(RateEvent(id=f"fuel:{yday}:petrol92", kind="fuel", date=yday, title="Petrol 92: cut", actual=-30))
        s.add(RateEvent(id=f"power:{yday}", kind="power", date=yday, title="No tariff change", actual=0))
        s.add(RateEvent(id=f"cpi:{TODAY - timedelta(days=9)}", kind="cpi", date=TODAY - timedelta(days=9), title="old", actual=8.0, previous=8.0))
    with S() as s:
        line = eco.brief_line(s, TODAY)
    assert line.startswith("Economy: ") and "expected 9" in line and "IMF board approval US$340mn" in line
    assert "Petrol 92 −Rs 30" in line and "electricity tariff unchanged" in line and "8.0" not in line
    with S() as s:
        assert eco.brief_line(s, TODAY + timedelta(days=5)) is None


def test_the_brief_text_carries_the_line():
    d = {"day": "2026-12-11", "economy": {"text": "Economy: GDP growth 4.2%."}, "today": {"rates": [{"kind": "imf_sched", "date": "2026-12-11"}]}}
    txt = brief.short_text(d)
    assert "Economy: GDP growth 4.2%." in txt and "Today: IMF board meeting on Sri Lanka (2026-12-11)" in txt


def test_the_eco_route(S):
    with S.begin() as s:
        s.add(MarketDaily(date=TODAY, aspi=20900.0, per=10.8))
    d = econ_api.eco_page(ME)
    assert len(d["tiles"]) == 12 and "links" in d and isinstance(d["ratings"], list)
