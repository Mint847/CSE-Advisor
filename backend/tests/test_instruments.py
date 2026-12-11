"""Indices, currencies and commodities as securities (instruments.py, 10 Dec 2026): the registry and its names, daily bars
from stored TradingView bars or a stored line, the /api/sec routes, alerts on an instrument (price crosses, day moves and
drawings, checked on the daily close), compare, and the chart pins. No network: conftest stubs the fetches."""
from datetime import date, datetime, timedelta

import pandas as pd
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import alerts, alerts_api, instruments as I, instruments_api as IA, market_api, telegram_bot
from cse_advisor.auth import User
from cse_advisor.db import LOCAL_UID, AlertEvent, Base, GlobalPrice, MacroDaily, MarketDaily, RateEvent, UserAlert, UserPref

ME = User(uid=LOCAL_UID, admin=False)          # the local account: its alerts also go to Telegram


def weekdays(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = weekdays(date(2026, 11, 2), 10)


@pytest.fixture()
def S(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    Sess = sessionmaker(bind=eng, expire_on_commit=False)
    for mod in (alerts, alerts_api, I, IA, market_api):
        monkeypatch.setattr(mod, "SessionLocal", Sess)
    sent: list[str] = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    monkeypatch.setattr(alerts, "_bars_cache", {})
    Sess.sent = sent
    return Sess


def store(Sess, tv: str, closes: list[float], days: list[date] = DAYS):
    with Sess.begin() as s:
        for d, c in zip(days, closes):
            s.add(GlobalPrice(symbol=tv, date=d, open=c - 1, high=c + 1, low=c - 2, close=c, volume=0))


def macro(Sess, code: str, rows: list[tuple[date, float]]):
    with Sess.begin() as s:
        for d, v in rows:
            s.add(MacroDaily(code=code, date=d, close=v))


# ---------------------------------------------------------------- the registry
def test_codes_aliases_and_symbols():
    assert I.code_of("aspi") == "ASPI" and I.code_of("^USDLKR") == "USDLKR"
    assert I.code_of("OIL") == "BRENT" and I.code_of("ASI") == "ASPI" and I.code_of("PALM") == "CPO"
    assert I.code_of("JKH") is None and I.code_of("") is None and I.code_of(None) is None
    assert I.symbol_of("ASPI") == "^ASPI"
    assert all(I.code_of(a) == c for a, c in I.ALIASES.items())          # every alias points at a followed code
    for c, r in I.REGISTRY.items():
        assert r["cls"] in I.YELLOW.values()
        assert bool(r.get("tv")) + bool(r.get("macro")) + bool(r.get("derived")) == 1, c   # exactly one source
        assert len(I.symbol_of(c)) <= 20                                   # UserAlert.symbol is String(20)
        assert r["touches"]
    d = I.describe("TEA")
    assert d["cls"] == "Comdty" and d["line_only"] and d["monthly"]
    assert not I.describe("ASPI")["line_only"]


def test_daily_bars_from_stored_ohlc_a_monthly_line_and_a_derived_pair(S):
    store(S, "FX_IDC:USDLKR", [300 + i for i in range(10)])
    with S() as s:
        df = I.daily(s, "USDLKR")
    assert len(df) == 10 and df["close"].iloc[-1] == 309 and df["high"].iloc[0] == 301
    macro(S, "wb_tea_col", [(date(2026, 8, 1), 4.1), (date(2026, 9, 1), 4.3)])
    with S() as s:
        tea = I.daily(s, "TEA")
    assert list(tea["close"]) == [4.1, 4.3] and (tea["open"] == tea["close"]).all()
    macro(S, "usdlkr", [(DAYS[0], 300.0), (DAYS[1], 303.0)])
    macro(S, "usdinr", [(DAYS[0], 88.0), (DAYS[2], 89.0)])                  # only the shared day counts
    with S() as s:
        inr = I.closes(s, "INRLKR")
    assert inr == [(str(DAYS[0]), pytest.approx(300 / 88))]


def test_the_aspi_falls_back_to_the_closes_the_app_records(S):
    with S.begin() as s:
        for i, d in enumerate(DAYS[:3]):
            s.add(MarketDaily(date=d, aspi=20000 + i * 10))
    with S() as s:
        assert [c for _, c in I.closes(s, "ASPI")] == [20000, 20010, 20020]
    store(S, "CSELK:ASI", [21000, 21100])                                   # once TradingView's bars are stored, those
    with S() as s:
        assert [c for _, c in I.closes(s, "ASPI")] == [21000, 21100]


def test_stats_over_the_usual_windows():
    idx = pd.date_range("2025-01-01", "2026-12-10", freq="B")
    c = [100.0 + i * 0.1 for i in range(len(idx))]
    df = pd.DataFrame({"close": c, "high": c, "low": c}, index=idx)
    st = I.stats(df)
    assert st["last"] == pytest.approx(df["close"].iloc[-1]) and st["bars"] == len(df)
    assert st["w1"] > 0 and st["y1"] > st["m3"] > st["m1"] > 0
    assert st["hi52"] == pytest.approx(st["last"]) and st["lo52"] < st["last"]
    assert I.stats(pd.DataFrame()) == {}


# ---------------------------------------------------------------- the routes
def test_the_routes_list_describe_and_chart(S):
    store(S, "TVC:UKOIL", [70 + i for i in range(10)])
    rows = IA.sec_list(ME)["rows"]
    brent = next(r for r in rows if r["code"] == "BRENT")
    assert brent["close"] == 79 and brent["change_pct"] == pytest.approx((79 / 78 - 1) * 100)
    one = IA.sec_one("oil", ME)
    assert one["code"] == "BRENT" and one["quote"]["close"] == 79 and one["quote"]["source"] == "last close"
    assert one["stats"]["bars"] == 10 and one["market"] is None
    c = IA.sec_candles("BRENT", "1D", ME)
    assert len(c["bars"]) == 10 and c["bars"][-1]["close"] == 79
    w = IA.sec_candles("BRENT", "1W", ME)
    assert len(w["bars"]) == 2                                              # two weeks of bars
    with pytest.raises(HTTPException) as e:
        IA.sec_candles("TEA", "15m", ME)                                    # a monthly line has no intraday bars
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        IA.sec_one("JKH", ME)
    assert e.value.status_code == 404
    assert IA.sec_candles("GOLD", "1D", ME)["bars"] == []                   # nothing stored, nothing fetched in a test


def test_the_aspi_page_has_the_session_figures(S):
    with S.begin() as s:
        s.add(MarketDaily(date=DAYS[-1], aspi=21000, turnover=2.5e9, trades=40000, advancers=120, decliners=80, per=11.2))
    m = IA.sec_one("ASPI", ME)["market"]
    assert m["advancers"] == 120 and m["per"] == 11.2


# ---------------------------------------------------------------- alerts
def add(Sess, kind, params, symbol="^USDLKR"):
    return alerts_api.add_alert(alerts_api.AlertIn(symbol=symbol, kind=kind, params=params, once=True), ME)


def texts(Sess):
    with Sess() as s:
        return [e.text for e in s.scalars(select(AlertEvent).order_by(AlertEvent.id))]


def test_the_api_takes_price_and_drawing_alerts_only_and_normalises_the_symbol(S):
    r = add(S, "price_above", {"level": 305}, symbol="^usd")                  # an alias, lower case
    with S() as s:
        assert s.get(UserAlert, r["id"]).symbol == "^USDLKR"
    for kind, params in (("volume_spike", {"x": 3}), ("pattern", {})):
        with pytest.raises(HTTPException) as e:
            add(S, kind, params)
        assert e.value.status_code == 400
    with pytest.raises(HTTPException):
        add(S, "price_above", {"level": 1}, symbol="^NOPE")

    alerts._live_cache.update(at=0.0, n=0)
    assert not alerts.has_live_rules()                                      # never in the live checks (evening only)


def test_a_level_fires_on_the_close_that_crosses_it_once(S):
    store(S, "FX_IDC:USDLKR", [300, 301, 302, 303, 304, 306])
    add(S, "price_above", {"level": 305})
    add(S, "price_below", {"level": 290})                                   # never crossed
    fired = alerts.evaluate_instruments()
    assert len(fired) == 1 and "closed at 306.00, above your 305.00" in fired[0]["text"]
    assert alerts.evaluate_instruments() == []                              # once (and the same close never twice)
    assert len(S.sent) == 1 and "USDLKR" in S.sent[0] and "^" not in S.sent[0].split()[0]


def test_already_above_is_not_a_cross(S):
    store(S, "FX_IDC:USDLKR", [310, 311])
    add(S, "price_above", {"level": 305})
    assert alerts.evaluate_instruments() == []


def test_a_day_move(S):
    store(S, "TVC:UKOIL", [80, 84.5], days=DAYS[:2])
    add(S, "day_up", {"pct": 5}, symbol="^BRENT")
    add(S, "day_down", {"pct": 5}, symbol="^BRENT")
    fired = alerts.evaluate_instruments()
    assert len(fired) == 1 and "closed up +5.6%" in fired[0]["text"]


def test_a_drawing_on_an_instrument_chart(S):
    store(S, "FX_IDC:USDLKR", [300, 301, 302, 303, 304, 306])
    with S.begin() as s:
        s.add(UserPref(user_id=ME.uid, key="draw:^USDLKR", value={"v": 2, "active": "main", "mineOnly": False, "sets": [
            {"id": "main", "name": "Main", "drawings": [{"id": "d1", "kind": "hline", "p1": {"time": str(DAYS[0]), "price": 305}, "color": "#fff"}]}]}))
    add(S, "drawing", {"drawing": "d1", "cond": "cross_up", "on": "close", "label": "horizontal line"})
    fired = alerts.evaluate_instruments()
    assert len(fired) == 1 and "rose through your horizontal line (305.00)" in fired[0]["text"]


# ---------------------------------------------------------------- compare and pins
def test_compare_reads_any_instrument(S):
    store(S, "TVC:GOLD", [2000, 2010, 2020])
    with S() as s:
        got = market_api._compare_points(s, "^GOLD")
    assert got is not None and got[0] == "Gold" and [p["value"] for p in got[1]] == [2000, 2010, 2020]
    opts = market_api.compare_options(ME)["instruments"]
    assert {"id": "^USDLKR", "label": "USDLKR", "name": I.REGISTRY["USDLKR"]["name"], "cls": "Curncy"} in opts


def test_sri_lanka_pins_show_on_the_chart_and_are_measured_on_it(S):
    store(S, "FX_IDC:USDLKR", [300 + i for i in range(10)])
    with S.begin() as s:
        s.add(RateEvent(id="dec1", kind="decision", date=DAYS[3], title="Policy rate", actual=7.75, previous=8.0, source="calendar"))
    ev = IA.sec_events("USDLKR", "1D", ME)["events"]
    assert len(ev) == 1 and ev[0]["family"] == "rates" and "cut the policy rate 25 bp to 7.75%" in ev[0]["title"]
    assert ev[0]["link"]["basis"] == "direct"                               # shown by default (not a grey market-wide pin)
    assert ev[0]["time"] == str(DAYS[3])
    assert IA.sec_events("NDX", "1D", ME)["events"] == []                   # a world index carries no Sri Lanka pins


def test_a_first_visit_fetches_the_history_once_even_when_the_page_and_chart_ask_together(S, monkeypatch):
    import threading
    import time as _t
    calls = []
    idx = pd.date_range("2026-01-01", periods=70, freq="B")
    bars = pd.DataFrame({"open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 0.0}, index=idx)

    def slow(code, n, retry_after=0):
        calls.append(code)
        _t.sleep(0.3)
        return bars
    monkeypatch.setattr(I, "fetch", slow)
    ts = [threading.Thread(target=I.ensure, args=("EURLKR",)) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert calls == ["EURLKR"]
    with S() as s:
        assert len(I.daily(s, "EURLKR")) == 70
    assert I.ensure("TEA") == 0                                              # a monthly line is never fetched here
