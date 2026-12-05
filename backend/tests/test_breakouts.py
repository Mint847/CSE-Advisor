"""Breakout and break-of-structure alerts: the level book, the live watcher (volume against normal for the time of day),
the close's verdict, failed breakouts, delivery by priority, and the new cup-and-handle / channel detectors."""
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import alerts, telegram_bot
from cse_advisor.analysis import indicators
from cse_advisor.analysis.chart_patterns import detect_chart_patterns
from cse_advisor.analysis.pivots import zigzag
from cse_advisor.breakouts import deliver as D
from cse_advisor.breakouts import eod as E
from cse_advisor.breakouts import levels as L
from cse_advisor.breakouts import live as LV
from cse_advisor.db import AlertEvent, Base, BreakoutEvent, LevelBook, UserAlert


@pytest.fixture()
def S(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    Sess = sessionmaker(bind=eng, expire_on_commit=False)
    for mod in (L, LV, E, D, alerts):
        monkeypatch.setattr(mod, "SessionLocal", Sess)
    sent = []
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None, urgent=False: sent.append((text, urgent)))
    monkeypatch.setattr(D, "_matches", D._matches)
    from cse_advisor import accounts
    monkeypatch.setattr(accounts, "telegram_owner", lambda s: "local")
    monkeypatch.setattr(accounts, "user_symbols", lambda s, uid: {"AAA.N0000"})
    monkeypatch.setattr(LV, "watcher", LV.Watcher())
    Sess.sent = sent
    return Sess


def bars(closes, vol=1000.0, start="2024-01-01"):
    idx = pd.bdate_range(start, periods=len(closes))
    c = np.asarray(closes, float)
    return pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": vol}, index=idx)


# ---------------------------------------------------------------- the level book
def test_swing_levels_bos_with_the_trend_choch_against_it():
    # an uptrend of higher highs: the last swing high is a BoS level, the last swing low a CHoCH level
    up = np.concatenate([np.linspace(100, 120, 20), np.linspace(120, 112, 8), np.linspace(112, 130, 20), np.linspace(130, 124, 8)])
    df = bars(up)
    h, l, c = (df[x].to_numpy(float) for x in ("high", "low", "close"))
    from cse_advisor.analysis.smc import swings
    hi, lo, trend = L.active_swings(c, h, l, swings(h, l, 3))
    assert trend == 1 and hi is not None and lo is not None and hi["price"] > c[-1] > lo["price"]
    lv = {x["dir"]: x for x in L._smc_levels("AAA.N0000", df, "1D", 3, style="fractal")}
    assert lv["up"]["kind"] == "bos" and lv["down"]["kind"] == "choch"


# ---------------------------------------------------------------- TJR-style BoS (colour-flip swings + displacement)
def candles(rows, start="2024-01-01"):
    """rows of (open, high, low, close)."""
    idx = pd.bdate_range(start, periods=len(rows))
    o, h, l, c = (np.array(x, float) for x in zip(*rows))
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": 1000.0}, index=idx)


def test_tjr_swings_sit_where_the_candles_turn_colour():
    from cse_advisor.analysis.smc import candle_dirs, swings_tjr
    df = candles([(10, 11, 9.8, 10.8), (10.8, 12, 10.6, 11.8), (11.8, 12.4, 11.0, 11.2),     # up, up, then down: a swing high
                  (11.2, 11.3, 10.2, 10.4), (10.4, 11.5, 10.3, 11.4)])                        # down, then up: a swing low
    sw = swings_tjr(df["high"].to_numpy(), df["low"].to_numpy(), candle_dirs(df))
    assert [(x["kind"], x["price"], x["known"]) for x in sw] == [("H", 12.4, 2), ("L", 10.2, 4)]


def test_only_a_displacement_close_breaks_a_tjr_swing():
    from cse_advisor.analysis.smc import structure_style
    base = [(10, 11, 9.8, 10.8), (10.8, 12, 10.6, 11.8), (11.8, 12.4, 11.0, 11.2), (11.2, 11.3, 10.2, 10.4), (10.4, 11.5, 10.3, 11.4)]
    weak = base + [(12.2, 13.4, 11.3, 12.5)]          # closes above 12.4 on a small body (0.3 of 2.1): a creep
    strong = weak + [(12.5, 13.6, 12.4, 13.5)]        # then a decisive candle (body 1.0 of 1.2) closes beyond: the BoS
    o, h, l, c = (candles(weak)[x].to_numpy(float) for x in ("open", "high", "low", "close"))
    st = structure_style(o, h, l, c, "tjr")
    assert not [e for e in st["events"] if e["dir"] == "up"] and st["creeps"] and st["hi"]["price"] == 12.4
    assert [e["idx"] for e in structure_style(o, h, l, c, "tjr_close")["events"] if e["dir"] == "up"] == [5]   # any close counts
    o, h, l, c = (candles(strong)[x].to_numpy(float) for x in ("open", "high", "low", "close"))
    up = [e for e in structure_style(o, h, l, c, "tjr")["events"] if e["dir"] == "up"]
    assert [(e["idx"], e["level"]) for e in up] == [(6, 12.4)]


def test_the_book_uses_the_tjr_rule_by_default():
    rng = np.random.default_rng(3)
    c = 100 + np.cumsum(rng.normal(0, 1, 120))
    o = np.concatenate([[100], c[:-1]]) + rng.normal(0, 0.2, 120)
    df = pd.DataFrame({"open": o, "high": np.maximum(o, c) + 0.5, "low": np.minimum(o, c) - 0.5, "close": c, "volume": 1000.0},
                      index=pd.bdate_range("2024-01-01", periods=120))
    assert L.bos_style() == "tjr"
    got = L._smc_levels("AAA.N0000", df, "1D", 3)
    assert got and all(x["style"] == "tjr" for x in got)
    assert {x["dir"] for x in got} <= {"up", "down"}


def test_book_has_levels_on_the_right_side_and_stable_ids():
    rng = np.random.default_rng(1)
    closes = 100 + np.cumsum(rng.normal(0, 1, 400))
    b1 = L.levels_for_frame("AAA.N0000", bars(closes))
    b2 = L.levels_for_frame("AAA.N0000", bars(closes))
    assert b1 and b1["levels"]
    close = b1["close"]
    for x in b1["levels"]:
        assert (x["dir"] == "up" and x["price"] > close - 0.05 * b1["atr"]) or (x["dir"] == "down" and x["price"] < close + 0.05 * b1["atr"])
    assert [x["id"] for x in b1["levels"]] == [x["id"] for x in b2["levels"]]        # the same level keeps its id
    assert any(x["kind"] == "high_52w" for x in b1["levels"]) or any(x["kind"] == "low_52w" for x in b1["levels"])


def test_nearby_levels_merge_into_one_confluence():
    a = L._lv("AAA.N0000", "level", "resistance", "resistance 101", "up", 101.0, "x")
    b = L._lv("AAA.N0000", "pattern", "bull_flag", "Bull flag breakout line", "up", 101.2, "y", target=110)
    m = L.merge([a, b], atr=2.0)
    assert len(m) == 1 and m[0]["kind"] == "bull_flag" and "resistance 101" in m[0]["also"] and len(m[0]["ids"]) == 2


def test_time_of_day_profile_from_intraday_bars():
    rows = []
    for d in range(6):
        day = datetime(2026, 11, 2 + d, 9, 30)
        for k in range(0, 300, 5):
            rows.append((day + timedelta(minutes=k), 300.0 if k < 30 else 100.0))   # a busy first half hour
    p = L.profile_from_bars(rows)
    assert p[0] == 0 and p[-1] == 1.0 and all(b >= a for a, b in zip(p, p[1:]))
    assert L.expected_share(p, 30) > 30 / 300                                     # more than a straight line by 10:00
    assert L.expected_share(None, 150) == pytest.approx(L.expected_share(L._default_profile(), 150))


# ---------------------------------------------------------------- the live watcher
def book(S, source="yours", levels=None, market="cse"):
    lv = levels or [L._lv("AAA.N0000", "pattern", "bull_flag", "Bull flag breakout line", "up", 100.0, "2026-11-01", target=110.0, invalidation=95.0)]
    with S.begin() as s:
        s.merge(LevelBook(symbol="AAA.N0000", market=market, date=date(2026, 11, 27), close=98.0, atr=2.0, avg_vol=100_000.0,
                          source=source, levels=lv, profile=None))


NOW = datetime(2026, 11, 30, 12, 0)          # 150 minutes in: about half a normal day's volume


def q(price, vol, turnover=10_000_000, chg=1.5):
    return {"AAA.N0000": {"close": price, "volume": vol, "turnover": turnover, "change_pct": chg, "time": "2026-11-30"}}


def test_a_break_with_a_volume_spike_is_high_priority_and_fires_once(S):
    book(S)
    share = L.expected_share(None, 150)
    vol = 3 * 100_000 * share                                                    # 3x normal for this time of day
    items = LV.watcher.check(q(100.5, vol), NOW)
    assert len(items) == 1 and items[0]["stage"] == "break" and items[0]["priority"] == "high"
    assert "3.0× normal volume" in items[0]["inbox"] and "Target 110.00" in items[0]["inbox"]
    text, urgent = S.sent[-1]
    assert urgent and "BREAKOUT · AAA" in text and "🚨🟢" in text                 # its own loud message
    assert LV.watcher.check(q(100.8, vol * 1.1), NOW + timedelta(minutes=1)) == []   # not again today
    with S() as s:
        ev = s.scalars(select(AlertEvent)).all()
    assert len(ev) == 1 and ev[0].kind == "breakout" and ev[0].data["priority"] == "high" and alerts.category("breakout") == "breakouts"


def test_a_break_without_volume_is_normal_then_upgraded_when_volume_arrives(S):
    book(S)
    share = L.expected_share(None, 150)
    items = LV.watcher.check(q(100.5, 0.8 * 100_000 * share), NOW)
    assert items[0]["stage"] == "break_novol" and items[0]["priority"] == "normal" and "has not confirmed" in items[0]["inbox"]
    assert not any(u for _, u in S.sent)                                         # no loud Telegram
    later = NOW + timedelta(minutes=30)
    items = LV.watcher.check(q(101.0, 3 * 100_000 * L.expected_share(None, 180)), later)
    assert items and items[0]["stage"] == "break" and items[0]["priority"] == "high"


def test_heads_up_near_the_level_with_volume_building(S):
    book(S)
    share = L.expected_share(None, 150)
    items = LV.watcher.check(q(99.3, 1.8 * 100_000 * share), NOW)
    assert items[0]["stage"] == "setup" and items[0]["priority"] == "normal" and "is 0.70 (0.7%) below" in items[0]["inbox"]
    assert LV.watcher.check(q(99.3, 1.0 * 100_000 * share), NOW) == []          # (and not twice)


def test_thin_stock_is_ignored_and_liquid_market_needs_a_strong_break(S):
    book(S, source="liquid")
    share = L.expected_share(None, 150)
    assert LV.watcher.check(q(100.5, 3 * 100_000 * share, turnover=500_000), NOW) == []     # LKR 0.5 M traded: not counted
    items = LV.watcher.check(q(100.5, 2.2 * 100_000 * share, turnover=3_000_000), NOW)
    assert items[0]["stage"] == "break" and items[0]["priority"] == "normal"               # not yours, not strong enough to be loud


def test_several_levels_broken_by_one_move_give_one_message(S):
    lv = [L._lv("AAA.N0000", "smc", "bos", "daily swing high 100.00", "up", 100.0, "a"),
          L._lv("AAA.N0000", "level", "high_52w", "52-week high 100.40", "up", 100.4, "52w")]
    book(S, levels=lv)
    items = LV.watcher.check(q(101.0, 3 * 100_000 * L.expected_share(None, 150)), NOW)
    assert len(items) == 1 and "BoS UP" in items[0]["telegram"] and "Also: 52-week high" in items[0]["inbox"]


# ---------------------------------------------------------------- the close
def test_close_confirms_a_break_or_calls_a_fakeout(S):
    book(S)
    LV.watcher.check(q(100.5, 3 * 100_000 * L.expected_share(None, 150)), NOW)
    out = E.close_check(date(2026, 11, 30), closes={"AAA.N0000": (99.0, 250_000)})
    assert out["fakeout"] == 1
    assert "FAKE-OUT" in S.sent[-1][0] and S.sent[-1][1]                              # loud: it is your stock


def test_a_break_nobody_saw_is_confirmed_on_the_close(S):
    book(S)
    out = E.close_check(date(2026, 11, 30), closes={"AAA.N0000": (101.0, 250_000)})
    assert out["confirmed"] == 1
    with S() as s:
        ev = s.scalars(select(BreakoutEvent).where(BreakoutEvent.stage == "confirmed")).one()
    assert ev.data["unseen"] and ev.priority == "high" and ev.rvol == pytest.approx(2.5)


def test_a_tjr_level_closed_beyond_on_a_weak_candle_is_a_weak_close(S):
    lv = L._lv("AAA.N0000", "smc", "bos", "daily swing high 100.00 (BoS: continues the uptrend)", "up", 100.0, "2026-11-20", style="tjr")
    book(S, levels=[lv])
    # (close, volume, open, high, low, previous close): body 0.6 of a 3.0 range
    out = E.close_check(date(2026, 11, 30), closes={"AAA.N0000": (101.0, 250_000, 100.4, 102.5, 99.5, 99.0)})
    assert out["weak"] == 1 and out["confirmed"] == 0
    assert not any(u for _, u in S.sent)                                                # never loud
    with S() as s:
        ev = s.scalars(select(BreakoutEvent).where(BreakoutEvent.stage == "weak")).one()
        inbox = s.scalars(select(AlertEvent)).one()
    assert "weak candle" in inbox.text and "not a BoS yet" in inbox.text
    assert ev.priority == "normal" and ev.data["body_share"] == pytest.approx(0.2)


def test_a_tjr_level_closed_beyond_on_a_displacement_candle_is_confirmed(S):
    lv = L._lv("AAA.N0000", "smc", "bos", "daily swing high 100.00 (BoS: continues the uptrend)", "up", 100.0, "2026-11-20", style="tjr")
    book(S, levels=[lv])
    out = E.close_check(date(2026, 11, 30), closes={"AAA.N0000": (101.0, 250_000, 98.6, 101.2, 98.4, 98.5)})
    assert out["confirmed"] == 1 and "displacement candle" in S.sent[-1][0]


def test_a_rule_that_wants_the_close_gets_weak_closes_too():
    rule = UserAlert(user_id="u", symbol="*", kind="breakout", params={"stages": ["break", "confirmed"]})
    assert D._matches(None, rule, {"stage": "weak"}, {}) and not D._matches(None, UserAlert(user_id="u", symbol="*", kind="breakout",
                                                                                                params={"stages": ["break"]}), {"stage": "weak"}, {})


def test_a_confirmed_break_that_closes_back_inside_soon_after_failed(S):
    book(S)
    with S.begin() as s:
        s.get(LevelBook, "AAA.N0000").date = date(2026, 11, 26)            # the book built the evening before the 27th
    assert E.close_check(date(2026, 11, 27), closes={"AAA.N0000": (101.0, 250_000)})["confirmed"] == 1
    out = E.close_check(date(2026, 11, 30), closes={"AAA.N0000": (99.0, 90_000)})
    assert out["failed"] == 1 and "FAILED" in S.sent[-1][0]


# ---------------------------------------------------------------- delivery and rules
def test_default_rules_and_a_rule_for_your_stocks_only(S):
    D.ensure_default_rules()
    with S() as s:
        rules = {r.symbol: r for r in s.scalars(select(UserAlert).where(UserAlert.kind == "breakout"))}
    assert set(rules) == {"@lists", "*"} and "setup" in rules["@lists"].params["stages"] and "setup" not in rules["*"].params["stages"]
    assert alerts.clean_params("breakout", {"stages": "break,confirmed", "telegram": "all"}) == {"stages": ["break", "confirmed"], "telegram": "all"}
    with pytest.raises(ValueError):
        alerts.clean_params("breakout", {"stages": ["moon"]})


# ---------------------------------------------------------------- new detectors
def _cup(n_handle=6, breakout=False):
    left = np.linspace(80, 100, 15)
    down = 100 - 25 * np.sin(np.linspace(0, np.pi, 40))       # a rounded 25% cup
    up_ = np.linspace(100, 99.5, 3)
    handle = np.linspace(99.5, 94, n_handle)
    tail = [94.5, 96, 98] + ([103.5, 105] if breakout else [98.5])
    return np.concatenate([left, down, up_, handle, tail])


def _detect(closes):
    df = indicators.add_all(bars(closes, vol=1000.0))
    return detect_chart_patterns(df, zigzag(df, df["atr"], k=1.5))


def test_cup_and_handle_forming_then_breaking_out():
    p = [x for x in _detect(_cup()) if x.type == "cup_and_handle"]
    assert p and p[0].status == "forming" and p[0].levels["breakout"] >= 99 and p[0].levels["target"] > p[0].levels["breakout"]
    q2 = [x for x in _detect(_cup(breakout=True)) if x.type == "cup_and_handle"]
    assert q2 and q2[0].status in ("confirmed", "failed")


def test_ascending_channel_detected_with_breakdown_level():
    x = np.arange(150)
    closes = 100 + 0.3 * x + 6 * np.sin(x / 6.0)               # rising, swinging between two parallel rails
    p = [z for z in _detect(closes) if z.type == "ascending_channel"]
    assert p, "no channel"
    ch = p[0]
    assert ch.status == "forming" and ch.direction == "bearish" and ch.levels["breakout"] < closes[-1] + 10


def test_a_15_minute_burst_on_a_quiet_day_is_not_a_volume_spike(S):
    book(S)
    b = LV.watcher
    with S() as s:
        bk = s.get(LevelBook, "AAA.N0000")
    quiet = b.assess(bk, 100.5, rvol=0.4, rvol15=6.0, turnover=10_000_000, change_pct=1.0)
    busy = b.assess(bk, 100.5, rvol=1.2, rvol15=6.0, turnover=10_000_000, change_pct=1.0)
    assert quiet[0]["stage"] == "break_novol" and busy[0]["stage"] == "break" and busy[0]["priority"] == "high"


def test_study_sums_a_planted_break_with_volume():
    from cse_advisor.breakouts import study as ST
    idx = pd.bdate_range("2012-01-02", periods=900)
    c = np.concatenate([np.full(400, 100.0), np.linspace(100, 101, 100), np.full(400, 101.0)])
    c[-300:] = np.linspace(101, 140, 300)                          # a new high that keeps going
    v = np.full(900, 1000.0)
    df = pd.DataFrame({"high": c * 1.001, "low": c * 0.999, "close": c, "volume": v}, index=idx)
    aspi = pd.Series(1000.0, index=idx)
    first = next(e for e in ST.events_for("AAA.N0000", df, aspi) if e["kind"] == "high_52w" and e["date"] >= idx[600].date())
    df.loc[pd.Timestamp(first["date"]), "volume"] = 5000.0          # that break came on 5x volume
    ev = ST.events_for("AAA.N0000", df, aspi)
    hi = [e for e in ev if e["kind"] == "high_52w"]
    assert hi and all(e["dir"] == "up" for e in hi) and any(e["vol"] == "2x and over" for e in ev)
    assert all(e["x20"] > 0 for e in hi)                            # it kept going: positive in the break's direction
    assert {e["style"] for e in ev if e["scenario"] == "smc"} <= {"fractal", "tjr_close", "tjr"} and all(e["style"] is None for e in hi)
    from cse_advisor.breakouts import study as ST2
    summ = ST2.summarise(pd.DataFrame(ev), "tjr")
    assert "styles" in summ and "style_verdict" in summ


def test_the_rule_reads_in_words_and_the_rule_list_does_not_break():
    txt = alerts.describe("breakout", {"stages": ["break", "fakeout"], "telegram": "high"})
    assert txt.startswith("a breakout or break of structure") and "fake-outs" in txt and "Telegram for high priority" in txt
    assert alerts.describe("nonexistent_kind", {}) == "nonexistent_kind"
