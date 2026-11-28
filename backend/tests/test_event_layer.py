"""The event layer (28 Nov 2026): the session rule and the move against the ASPI, bar placement per timeframe, a stock's own
events (results with their grade, dividends, director deals) and their memo, measured links (factor_links), routing of
rate decisions and world shocks, the law / budget / regulation rules on real headlines, corrections, Claude's reading
merged in, and the `impact` alerts. In-memory databases only."""
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import alerts, event_lens as EL, event_routes as ER, factor_links as F, impact_alerts, policy as P, telegram_bot, world_alerts
from cse_advisor.db import (Base, CorpEvent, EarningsQuarter, ListedMeta, MacroDaily, MarketClose, MarketDaily, PolicyEvent, RateEvent,
                            Security, WatchlistItem)


@pytest.fixture()
def S(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    Ses = sessionmaker(bind=eng, expire_on_commit=False)
    for mod in (P, impact_alerts, world_alerts, alerts, F):
        monkeypatch.setattr(mod, "SessionLocal", Ses)
    from cse_advisor import accounts
    monkeypatch.setattr(accounts, "telegram_owner", lambda s: "local")
    sent: list[str] = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    EL.forget()
    return Ses, sent


def sessions(n: int, end: date = date(2026, 11, 27)) -> pd.DatetimeIndex:
    return pd.bdate_range(end=end, periods=n)


# ---------------------------------------------------------------- the session rule, the move, the bar
def test_after_the_close_counts_from_the_next_session():
    days = sessions(10)
    d = days[5].to_pydatetime()
    assert EL.first_session(days, d.replace(hour=11)) == 5
    assert EL.first_session(days, d.replace(hour=14, minute=30)) == 6
    assert EL.first_session(days, d.replace(hour=16), timed=False) == 5     # a date alone: that day


def test_the_move_against_the_aspi():
    days = sessions(30)
    closes = pd.Series(100.0, index=days)
    closes.iloc[10:] = 110.0                                     # +10% on the event day, then flat
    aspi = pd.Series(1000.0, index=days)
    aspi.iloc[10:] = 1020.0                                      # the market +2% the same day
    r = EL.realized(closes, aspi, datetime.combine(days[10].date(), time(10, 0)))
    assert (r["session"], r["r0"], r["x0"], r["x5"], r["x20"], r["done"]) == (str(days[10].date()), 10.0, 8.0, 8.0, 8.0, 20)
    late = EL.realized(closes, aspi, datetime.combine(days[-3].date(), time(10, 0)))
    assert late["done"] == 1 and late["so_far"]["sessions"] == 3


def test_where_the_pin_goes_on_each_timeframe():
    at = datetime(2026, 11, 20, 11, 7)
    assert EL.bar_time(at, "2026-11-20", "1D", True) == "2026-11-20"
    assert EL.bar_time(at, "2026-11-20", "1h", True) == "2026-11-20 11:07"
    assert EL.bar_time(datetime(2026, 11, 20, 16, 0), "2026-11-21", "1h", True) == "2026-11-21 09:30"     # after the close
    assert EL.bar_time(datetime(2026, 11, 20, 9, 30), "2026-11-20", "5m", False) == "2026-11-20 09:30"   # a date alone


# ---------------------------------------------------------------- a stock's own events
def _prices(s, sym: str, n: int = 400, end: date = date(2026, 11, 27), drift: float = 0.0) -> pd.DatetimeIndex:
    days = sessions(n, end)
    rng = np.random.default_rng(7)
    px = 100 * np.cumprod(1 + drift + rng.normal(0, 0.01, n))
    for d, c in zip(days, px):
        s.add(MarketClose(symbol=sym, date=d.date(), close=float(c), volume=1000.0))
    return days


def _aspi(s, days):
    for i, d in enumerate(days):
        if s.get(MarketDaily, d.date()) is None:
            s.add(MarketDaily(date=d.date(), aspi=10000 + i))


def test_results_dividends_and_director_deals_on_the_chart(S):
    Ses, _ = S
    sym = "ABC.N0000"
    with Ses.begin() as s:
        days = _prices(s, sym)
        _aspi(s, days)
        s.add(Security(symbol=sym, cse_id=1, name="ABC PLC"))
        for i, (pe, eps) in enumerate([(date(2025, 6, 30), 1.0), (date(2025, 9, 30), 1.1), (date(2025, 12, 31), 1.2), (date(2026, 3, 31), 1.3),
                                       (date(2026, 6, 30), 2.0), (date(2026, 9, 30), 2.2)]):
            s.add(EarningsQuarter(symbol=sym, period_end=pe, eps=eps, source="tv", status="verified",
                                  released_at=datetime.combine(pe + timedelta(days=44), time(15, 0))))
        s.add(CorpEvent(announcement_id=1, symbol=sym, category="CASH DIVIDEND", kind="cash_dividend", announced=date(2026, 10, 1),
                        xd=date(2026, 10, 10), payment=date(2026, 12, 20), dps=5.0))
        s.add(CorpEvent(announcement_id=2, symbol=sym, category="DEALINGS BY DIRECTORS", kind="dealing", announced=date(2026, 9, 15),
                        event={"director": "Mr A", "trades": [{"side": "buy", "qty": 100000, "price": 120, "value": 12e6, "date": "2026-09-14"}]}))
    with Ses() as s:
        out = EL.marks(s, sym, "1D", today=date(2026, 11, 27))
    ev = out["events"]
    res = [m for m in ev if m["kind"] == "results"]
    assert len(res) == 6 and res[-1]["grade"] == "STRONG BEAT" and res[-1]["tone"] > 0 and res[-1]["letter"] == "E"
    assert res[-1]["session"] == "2026-11-16"                    # posted 15:00 on Fri 13 Nov: counts from Monday
    assert res[-1]["expected"]["basis"] in ("pooled", "none", "this_stock")
    kinds = {m["kind"] for m in ev}
    assert {"dividend", "xd", "insider", "payment"} <= kinds
    pay = next(m for m in ev if m["kind"] == "payment")
    assert pay["future"] and pay["family"] == "future" and pay["realized"] is None
    ins = next(m for m in ev if m["kind"] == "insider")
    assert "buy" in ins["title"] and ins["importance"] == 4 and ins["realized"]["x5"] is not None


def test_the_memo_follows_new_data(S):
    Ses, _ = S
    sym = "ABC.N0000"
    with Ses.begin() as s:
        _aspi(s, _prices(s, sym))
    with Ses() as s:
        assert EL.marks(s, sym, today=date(2026, 11, 27))["events"] == []
    with Ses.begin() as s:
        s.add(CorpEvent(announcement_id=9, symbol=sym, category="CASH DIVIDEND", kind="cash_dividend", announced=date(2026, 11, 2),
                        xd=date(2026, 11, 12), dps=1.0))
    with Ses() as s:
        assert {m["kind"] for m in EL.marks(s, sym, today=date(2026, 11, 27))["events"]} >= {"dividend", "xd"}


# ---------------------------------------------------------------- measured links
def test_a_planted_link_is_found_and_noise_is_not():
    rng = np.random.default_rng(1)
    idx = pd.date_range("2020-01-03", periods=300, freq="W-FRI")
    factor = pd.Series(rng.normal(0, 0.02, 300), index=idx)
    linked = 0.6 * factor + pd.Series(rng.normal(0, 0.01, 300), index=idx)
    noise = pd.Series(rng.normal(0, 0.02, 300), index=idx)
    b = F.beta(linked, factor)
    assert abs(b["beta"] - 0.6) < 0.1 and b["t"] > F.CLEAR_T
    assert abs(F.beta(noise, factor)["t"]) < F.CLEAR_T
    assert "rose about 0.6" in F.factor_words("oil", b)


def test_shocks_are_found_in_the_series(S):
    Ses, _ = S
    with Ses.begin() as s:
        days = pd.bdate_range("2026-10-01", periods=30)
        for i, d in enumerate(days):
            s.add(MacroDaily(code="ndx", date=d.date(), close=100.0 if i != 20 else 96.0))
            s.add(MacroDaily(code="spx", date=d.date(), close=100.0))
    with Ses() as s:
        ev = F.shock_events(s, date(2026, 9, 1))
    assert [d for d, _ in ev["us_down"]] == [days[20].date()] and ev["us_down"][0][1] == pytest.approx(-0.04)


def test_a_rate_hike_reaches_a_rate_sensitive_stock_but_not_an_unlinked_one(S, monkeypatch):
    Ses, _ = S
    links = {"BANK.N0000": {"factors": {"rates": {"beta": -0.03, "t": -3.1, "n": 300, "clear": True, "words": "fell about 3.00% per 1 pp rise"}},
                            "shocks": {}, "after": {"hike": {"n": 9, "median": -0.03}}},
             "HOTEL.N0000": {"factors": {"rates": {"beta": 0.001, "t": 0.2, "n": 300, "clear": False}}, "shocks": {}, "after": {}}}
    monkeypatch.setattr(F, "for_symbol", lambda sym: links.get(sym))
    monkeypatch.setattr(F, "saved", lambda: {"rows": links})
    with Ses.begin() as s:
        s.add(ListedMeta(symbol="BANK.N0000", industry="Regional Banks"))
        s.add(ListedMeta(symbol="HOTEL.N0000", industry="Hotels/Resorts/Cruise lines"))
        s.add(RateEvent(id="decision:2026-11-20", kind="decision", date=date(2026, 11, 20), title="Interest Rate Decision", actual=9.0, previous=8.75,
                        forecast=8.75, source="calendar"))
    since = datetime(2026, 1, 1)
    with Ses() as s:
        bank = ER._rates(s, "BANK.N0000", "Regional Banks", since, date(2026, 11, 27))
        hotel = ER._rates(s, "HOTEL.N0000", "Hotels/Resorts/Cruise lines", since, date(2026, 11, 27))
    b = bank[0]
    assert b["link"]["basis"] == "measured" and b["expected"]["dir"] == "down" and b["scope"] == "sector" and "a surprise" in b["title"]
    assert "-3.0%" in b["expected"]["text"]
    h = hotel[0]
    assert h["link"]["basis"] == "market" and h["scope"] == "market" and h["expected"]["dir"] == "unknown"


# ---------------------------------------------------------------- laws, budget, regulation (real headlines)
@pytest.mark.parametrize("title,want", [
    ("Sri Lanka central bank raises reserve ratio to 3-pct to absorb Rs150bn liquidity", {("banks", "down")}),
    ("CBSL tightens checks on $ 50,000 import advances after repeated abuse", {("banks", "down")}),
    ("CESS cut on 795 import lines from April 2027", {("importers and distributors", "up")}),
    ("Print gets lifeline as Budget 2027 exempts books from VAT, scraps PAL on newsprint", {("printers", "up")}),
    ("No concessions for vehicle imports in 2027 Budget – VIASL", {("vehicle importers and motor trade", "down")}),
    ("Sri Lanka abolishes Tourism Development Levy from next year", {("hotels", "up")}),
    ("Sri Lanka regulator approves electricity tariff hike", {("power producers", "up")}),
    ("No electricity tariff hike as NSO backs down", {("power producers", "down")}),
    ("Sri Lanka to remove VAT exemptions, except health, education, some foods", {("every company (a tax on what they sell)", "down")}),
    ("Sri Lanka central bank caps gold loan LTV, tightens vehicle credit limits",
     {("banks", "down"), ("finance and leasing companies", "down"), ("vehicle importers and motor trade", "down")}),
    ("Budget 2027: Sri Lanka Raises Tax-Free Threshold to Rs. 1.95 Mn & Widens Income Tax Bands", {("every company", "up")}),
    ("Sri Lanka extends 50% surcharge on vehicles import tax until Dec 31", {("vehicle importers and motor trade", "down")}),
])
def test_policy_rules_on_real_headlines(title, want):
    r = P.read(title, "Daily FT", "local")
    assert r is not None and {(t["label"], t["dir"]) for t in r["targets"]} == want


@pytest.mark.parametrize("title", [
    "Sampath Bank PAT gains 15% to Rs 24.6 b",
    "Sri Lanka stocks close down 0.22-pct, dragged by banks",
    "Sampath Bank and Mastercard collaborate to introduce two exclusive credit card variants",
    "Central Bank does not target specific growth, focuses on inflation: Governor",
    "Sri Lanka market rates rose after May hike: Central bank",
    "US announces new tariffs on 14 trading partners including China",
    "Sri Lanka urged to exclude traders from VAT and abolish double taxation",
    "Harsha slams Budget 2027 for being ‘too traditional’",
    "Central Bank of Sri Lanka increases the Overnight Policy Rate (OPR) by 25 basis points",
    "Sri Lanka lawmakers raise cronyism fears over rushed tyre import controls",
])
def test_not_policy_measures(title):
    assert P.read(title, "Daily FT", "local") is None


def test_stages():
    assert P.read("Sri Lanka tourism bodies back levy repeal in 2027 plans", "EconomyNext", "local")["stage"] == "proposed"
    assert P.read("CESS cut on 795 import lines from April 2027", "Daily FT", "local")["stage"] == "announced"
    assert P.read("Sri Lanka regulator approves electricity tariff hike", "Daily FT", "local")["stage"] == "enacted"


def test_one_story_from_several_outlets_is_one_event_and_lands_on_the_right_charts(S):
    Ses, _ = S
    at = datetime(2026, 11, 13, 10, 0)
    with Ses.begin() as s:
        new = P.store(s, [{"title": "No concessions for vehicle imports in 2027 Budget – VIASL", "url": "u1", "published": at, "source": "Daily FT", "kind": "local"},
                          {"title": "No concessions on vehicle imports in the 2027 Budget", "url": "u2", "published": at + timedelta(hours=2),
                           "source": "Daily Mirror", "kind": "local"}], now=at + timedelta(hours=3))
        assert len(new) == 1 and set(new[0].sources) == {"Daily FT", "Daily Mirror"}
    with Ses() as s:
        dimo = P.marks_for(s, "DIMO.N0000", "Specialty Stores", datetime(2026, 1, 1))
        hotel = P.marks_for(s, "AHPL.N0000", "Hotels/Resorts/Cruise lines", datetime(2026, 1, 1))
    assert len(dimo) == 1 and dimo[0]["scope"] == "company" and dimo[0]["expected"]["dir"] == "down" and dimo[0]["letter"] == "L"
    assert hotel == []


def test_claude_reading_is_merged_and_your_correction_wins(S, monkeypatch):
    Ses, _ = S
    from cse_advisor import llm, news_llm
    monkeypatch.setattr(news_llm, "cfg", lambda: {"enabled": True, "model": "claude-haiku-5-5"})
    monkeypatch.setattr(llm, "check", lambda: None)
    monkeypatch.setattr(llm, "record_in", lambda *a, **k: 0.0)
    with Ses.begin() as s:
        s.add(ListedMeta(symbol="DIST.N0000", name="Dist PLC", industry="Wholesale Distributors"))
        s.add(ListedMeta(symbol="SUGAR.N0000", name="Sugar PLC", industry="Food: Major Diversified"))
        ev = P.store(s, [{"title": "Sri Lanka cuts import taxes on 3 essential foods, raises levy on sugar", "url": "u", "published": datetime(2026, 11, 12, 12),
                          "source": "EconomyNext", "kind": "local"}], now=datetime(2026, 11, 12, 13))[0]
        pid = ev.id
    assert {t["dir"] for t in ev.targets} == {"unknown"}            # mixed: the rules can't split it

    class Resp:
        usage = None
        parsed_output = P.PolicyBatch(items=[P.PolicyRead(id=pid, is_policy=True, stage="enacted", materiality=4, affected=[
            P.Affected(symbol="SUGAR.N0000", direction="down", confidence="high", reason="a higher sugar levy"),
            P.Affected(industry="Wholesale Distributors", direction="up", confidence="medium", reason="cheaper food imports"),
            P.Affected(industry="Not An Industry", direction="up", confidence="low", reason="dropped")])])

    class Client:
        class messages:
            @staticmethod
            def parse(**k):
                return Resp()
    assert P.llm_read([pid], client=Client())["read"] == 1
    with Ses() as s:
        e = s.get(PolicyEvent, pid)
        by = {(t.get("industry") or t.get("symbol")): (t["dir"], t["by"]) for t in e.targets}
    assert by["SUGAR.N0000"] == ("down", "llm") and by["Wholesale Distributors"] == ("up", "llm") and "Not An Industry" not in by
    with Ses() as s:
        m = P.marks_for(s, "SUGAR.N0000", "Food: Major Diversified", datetime(2026, 1, 1))[0]
    assert m["link"]["basis"] == "llm" and m["expected"]["dir"] == "down"
    with Ses.begin() as s:                                       # the owner says otherwise: theirs wins
        e = s.get(PolicyEvent, pid)
        e.targets = [{"symbol": "SUGAR.N0000", "dir": "up", "why": "they import, not grow, sugar", "by": "you"}] + list(e.targets)
    with Ses() as s:
        m = P.marks_for(s, "SUGAR.N0000", "Food: Major Diversified", datetime(2026, 1, 1))[0]
    assert m["link"]["basis"] == "you" and m["expected"]["dir"] == "up"


# ---------------------------------------------------------------- impact alerts
def test_a_policy_event_alerts_only_the_owners_affected_stocks(S):
    Ses, sent = S
    with Ses.begin() as s:
        for sym, ind in (("DIMO.N0000", "Specialty Stores"), ("AHPL.N0000", "Hotels/Resorts/Cruise lines")):
            s.add(Security(symbol=sym, cse_id=abs(hash(sym)) % 100000, name=sym))
            s.add(ListedMeta(symbol=sym, industry=ind))
            s.add(WatchlistItem(user_id="local", symbol=sym))
        ids = [e.id for e in P.store(s, [{"title": "No concessions for vehicle imports in 2027 Budget – VIASL", "url": "https://x/1",
                                          "published": datetime(2026, 11, 13, 10), "source": "Daily FT", "kind": "local"}], now=datetime(2026, 11, 13, 11))]
    out = impact_alerts.policy(ids)
    assert out["telegram"] == 1 and "DIMO: likely negative" in sent[-1] and "AHPL" not in sent[-1]
    assert impact_alerts.policy(ids)["events"] == 0                  # once


def test_a_world_shock_names_your_stocks_that_usually_move(S, monkeypatch):
    Ses, sent = S
    links = {"JKH.N0000": {"shocks": {"us_down": {"n": 40, "median": -0.008, "mean": -0.009, "t": -3.0, "clear": True}}},
             "AHPL.N0000": {"shocks": {"us_down": {"n": 40, "median": 0.0, "mean": 0.0, "t": 0.1, "clear": False}}}}
    monkeypatch.setattr(F, "for_symbol", lambda sym: links.get(sym))
    with Ses.begin() as s:
        for sym in links:
            s.add(Security(symbol=sym, cse_id=abs(hash(sym)) % 100000, name=sym))
            s.add(WatchlistItem(user_id="local", symbol=sym))
        days = pd.bdate_range(end="2026-11-26", periods=6)
        for i, d in enumerate(days):
            s.add(MacroDaily(code="ndx", date=d.date(), close=100.0 if i < 5 else 97.0))
            s.add(MacroDaily(code="spx", date=d.date(), close=100.0))
    out = impact_alerts.shocks(today=date(2026, 11, 27))
    assert out["telegram"] == 1 and "JKH -0.8%" in sent[-1] and "AHPL" not in sent[-1] and "fell 3.0%" in sent[-1]
