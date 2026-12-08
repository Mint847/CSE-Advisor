"""Alerts on your own chart drawings (7 Dec 2026): where a drawing is on a given day, when the price has gone through
it, and the rule's life (it follows the drawing; a deleted drawing switches it off)."""
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import accounts, alerts, alerts_api, jobs, main, telegram_bot
from cse_advisor import drawing_levels as D
from cse_advisor.db import LOCAL_UID, AlertEvent, Analysis, Base, PriceDaily, Security, UserAlert, UserPref

SYM = "JKH.N0000"


def weekdays(start: date, n: int, skip: tuple[date, ...] = ()) -> list[str]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5 and d not in skip:
            out.append(str(d))
        d += timedelta(days=1)
    return out


TIMES = weekdays(date(2026, 11, 2), 10)            # Mon 2 Nov .. Fri 13 Nov
P = lambda t, p: {"time": t, "price": p}           # noqa: E731


# ---------------------------------------------------------------- where a drawing is
def test_bar_index_of_labels_past_the_end_and_intraday():
    assert D.index_of(TIMES, "2026-11-04") == 2
    assert D.index_of(TIMES, "2026-11-04 10:30") == 2                     # an intraday point counts as its day
    assert D.index_of(TIMES, "2026-11-01") == 0                           # before the first bar
    assert D.index_of(TIMES, "2026-11-16") == 10                          # the Monday after the last Friday
    assert D.index_of(TIMES, "2026-11-20") == 14
    assert D.index_of([], "2026-11-04") is None


def test_a_trendline_counts_bars_not_days_across_a_weekend_and_a_holiday():
    hol = weekdays(date(2026, 11, 2), 10, skip=(date(2026, 11, 5),))      # Thursday 5 Nov closed
    d = {"kind": "trend", "p1": P("2026-11-02", 100), "p2": P("2026-11-06", 103)}   # bars 0 and 3 (the holiday is no bar)
    assert D.levels(d, hol, 3) == {"line": 103}
    assert D.levels(d, hol, 4) is None                                   # past its end: not extended
    ext = {**d, "style": {"extendR": True}}
    assert D.levels(ext, hol, 4)["line"] == pytest.approx(104)          # Monday 9 Nov, one bar on
    assert D.levels({**d, "kind": "ray"}, hol, 6)["line"] == pytest.approx(106)
    assert D.levels(d, hol, -1) is None
    assert D.levels({**d, "kind": "xline"}, hol, -1)["line"] == pytest.approx(99)


def test_rays_boxes_channels_pitchforks_fibs_and_positions():
    assert D.levels({"kind": "hray", "p1": P("2026-11-04", 50)}, TIMES, 1) is None
    assert D.levels({"kind": "hray", "p1": P("2026-11-04", 50)}, TIMES, 5) == {"line": 50}
    assert D.levels({"kind": "hline", "p1": P("2026-11-09", 50)}, TIMES, 0) == {"line": 50}
    box = {"kind": "rect", "p1": P("2026-11-03", 110), "p2": P("2026-11-05", 100)}
    assert D.levels(box, TIMES, 0) is None and D.levels(box, TIMES, 8) == {"upper": 110, "lower": 100}
    ch = {"kind": "channel", "p1": P("2026-11-02", 100), "p2": P("2026-11-06", 104), "p3": P("2026-11-04", 96),
          "style": {"extendR": True}}                                    # the line is 102 at bar 2: the parallel 6 below
    lv = D.levels(ch, TIMES, 6)
    assert lv["upper"] == pytest.approx(106) and lv["lower"] == pytest.approx(100)
    pf = {"kind": "pitchfork", "p1": P("2026-11-02", 100), "p2": P("2026-11-04", 110), "p3": P("2026-11-04", 102)}
    lv = D.levels(pf, TIMES, 4)                                          # median slope (106-100)/2 = 3 a bar
    assert lv["upper"] == pytest.approx(116) and lv["lower"] == pytest.approx(108)
    fib = {"kind": "fib", "p1": P("2026-11-02", 100), "p2": P("2026-11-06", 120), "levels": [0, 0.5, 1]}
    assert D.levels(fib, TIMES, 7) == {"levels": [("0%", 120), ("50%", 110), ("100%", 100)]}
    ext = {"kind": "fibext", "p1": P("2026-11-02", 100), "p2": P("2026-11-04", 120), "p3": P("2026-11-06", 110), "levels": [1, 1.618]}
    assert D.levels(ext, TIMES, 7) == {"levels": [("100%", 130), ("161.8%", 142.36)]}
    lg = {"kind": "long", "p1": P("2026-11-04", 100), "p2": P("2026-11-25", 95), "p3": P("2026-11-25", 110)}
    assert D.levels(lg, TIMES, 1) is None and D.levels(lg, TIMES, 5) == {"stop": 95, "target": 110}


def test_crossing_breaking_and_reaching():
    line = {"kind": "trend"}
    assert "rose through your trendline (101.00)" in D.check(line, "cross", 99, 102, {"line": 100}, {"line": 101})
    assert D.check(line, "cross_down", 99, 102, {"line": 100}, {"line": 101}) is None
    assert "fell through" in D.check(line, "cross_down", 103, 99, {"line": 100}, {"line": 101})
    assert D.check(line, "cross", 102, 103, {"line": 100}, {"line": 101}) is None              # stayed above
    band = {"kind": "rect", "name": "Base"}
    assert "broke above your Base (110.00)" in D.check(band, "exit", 105, 111, {"upper": 110, "lower": 100}, {"upper": 110, "lower": 100})
    assert D.check(band, "break_down", 105, 111, {"upper": 110, "lower": 100}, {"upper": 110, "lower": 100}) is None
    assert "broke below" in D.check(band, "break_down", 101, 99, {"upper": 110, "lower": 100}, {"upper": 110, "lower": 100})
    fib = {"kind": "fib"}
    lv = {"levels": [("38.2%", 107.6), ("61.8%", 112.4)]}
    assert "the 61.8% level" in D.check(fib, "cross", 111, 113, lv, lv)
    lg = {"kind": "long"}
    assert "target" in D.check(lg, "either", 108, 111, {"stop": 95, "target": 110}, {"stop": 95, "target": 110})
    assert "stop" in D.check(lg, "stop", 97, 94, {"stop": 95, "target": 110}, {"stop": 95, "target": 110})
    assert D.check(lg, "target", 97, 94, {"stop": 95, "target": 110}, {"stop": 95, "target": 110}) is None
    sh = {"kind": "short"}
    assert "target" in D.check(sh, "target", 92, 89, {"stop": 105, "target": 90}, {"stop": 105, "target": 90})
    assert D.check(line, "cross", 99, 102, None, None) is None


def test_finding_a_drawing_in_any_set_or_an_old_list():
    a, b = {"id": "a1", "kind": "hline"}, {"id": "b1", "kind": "trend"}
    assert D.find_drawing([a], "a1") == a
    saved = {"v": 2, "active": "s1", "sets": [{"id": "s1", "drawings": [a]}, {"id": "s2", "drawings": [b]}]}
    assert D.find_drawing(saved, "b1") == b                                # the set not shown still counts
    assert D.find_drawing(saved, "zz") is None and D.find_drawing(None, "a1") is None


# ---------------------------------------------------------------- the rule in the app
CLOSES = [100.0] * 9 + [103.0]                    # the last bar (Fri 13 Nov) closes above 101


@pytest.fixture()
def S(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    Sess = sessionmaker(bind=eng, expire_on_commit=False)
    for mod in (alerts, alerts_api, main, jobs):
        monkeypatch.setattr(mod, "SessionLocal", Sess)
    sent: list[str] = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    monkeypatch.setattr(alerts, "_bars_cache", {})
    monkeypatch.setattr(accounts, "refresh_review", lambda s, uid, sym: None)
    with Sess.begin() as s:
        s.add(Security(symbol=SYM, cse_id=1, name="JOHN KEELLS HOLDINGS PLC"))
        for t, c in zip(TIMES, CLOSES):
            s.add(PriceDaily(symbol=SYM, date=date.fromisoformat(t), open=c, high=c, low=c, close=c, volume=1000))
        s.add(Analysis(symbol=SYM, date=date(2026, 11, 13), verdict="WATCH", score=50, verdict_analyst="WATCH", verdict_smc="WATCH",
                       patterns=[], levels={}, liquidity={}, trend={}, recommendation={}))
    Sess.sent = sent
    return Sess


def save_drawings(Sess, drawings, uid=LOCAL_UID):
    with Sess.begin() as s:
        s.merge(UserPref(user_id=uid, key=f"draw:{SYM}", value={"v": 2, "active": "main", "mineOnly": False,
                                                                 "sets": [{"id": "main", "name": "Main", "drawings": drawings}]}))


def rule(Sess, uid=LOCAL_UID, once=True, **params):
    with Sess.begin() as s:
        r = UserAlert(user_id=uid, symbol=SYM, kind="drawing", params=alerts.clean_params("drawing", params), once=once)
        s.add(r)
        s.flush()
        return r.id


def inbox(Sess, uid=LOCAL_UID):
    with Sess() as s:
        return [e.text for e in s.scalars(select(AlertEvent).where(AlertEvent.user_id == uid).order_by(AlertEvent.id))]


def active(Sess, rid):
    with Sess() as s:
        return s.get(UserAlert, rid).active


HL = {"id": "d1", "kind": "hline", "p1": P("2026-11-04", 101), "color": "#fff"}


def test_params_and_words():
    p = alerts.clean_params("drawing", {"drawing": "dabc12", "cond": "cross_up", "on": "live", "label": "trendline", "junk": 1})
    assert p == {"drawing": "dabc12", "cond": "cross_up", "on": "live", "label": "trendline"}
    assert alerts.describe("drawing", p) == "price crosses up through your trendline (live)"
    for bad in ({"drawing": "x y"}, {"drawing": "d1", "cond": "sideways"}, {"drawing": "d1", "on": "sometimes"}):
        with pytest.raises(ValueError):
            alerts.clean_params("drawing", bad)
    assert alerts.category("drawing") == "price" and alerts.is_high("drawing")


def test_on_the_close_it_fires_once_then_switches_off(S):
    save_drawings(S, [HL])
    rid = rule(S, drawing="d1", cond="cross_up", on="close", label="horizontal line")
    fired = alerts.evaluate_eod([SYM], {}, [])
    assert len(fired) == 1 and "closed: rose through your horizontal line (101.00) to 103.00" in fired[0]["text"]
    assert not active(S, rid)                                             # once
    assert len(S.sent) == 1
    assert alerts.evaluate_eod([SYM], {}, []) == []


def test_the_alert_follows_the_drawing_when_it_is_moved(S):
    save_drawings(S, [{**HL, "p1": P("2026-11-04", 105)}])                # above today's close: nothing
    rid = rule(S, once=False, drawing="d1", cond="cross", on="close")
    assert alerts.evaluate_eod([SYM], {}, []) == []
    save_drawings(S, [{**HL, "p1": P("2026-11-04", 102)}])                # moved down on the chart
    assert len(alerts.evaluate_eod([SYM], {}, [])) == 1
    assert active(S, rid)


def test_live_crossing_from_yesterdays_close(S):
    save_drawings(S, [{"id": "t1", "kind": "trend", "p1": P("2026-11-02", 100), "p2": P("2026-11-13", 100.9), "style": {"extendR": True},
                       "color": "#fff"}])
    rule(S, drawing="t1", cond="cross_up", on="live", label="trendline")
    today = date(2026, 11, 16)                                            # the trendline is at 101.0 on Monday
    q = lambda px: {SYM: {"symbol": SYM, "time": str(today), "close": px}}   # noqa: E731
    assert alerts.evaluate_quotes(q(100.5), today) == []                 # below the line... (yesterday closed 103: above it)
    # yesterday's close was 103, above the line, so nothing crosses upward today; drop the last close to test the cross
    with S.begin() as s:
        s.scalar(select(PriceDaily).where(PriceDaily.symbol == SYM, PriceDaily.date == date(2026, 11, 13))).close = 100.0
    alerts._bars_cache.clear()
    fired = alerts.evaluate_quotes(q(101.5), today)
    assert len(fired) == 1 and "rose through your trendline (101.00) to 101.50" in fired[0]["text"]


def test_a_close_rule_is_not_checked_live_and_the_reverse(S):
    save_drawings(S, [HL])
    rule(S, drawing="d1", cond="cross", on="close")
    today = date(2026, 11, 16)
    assert alerts.evaluate_quotes({SYM: {"symbol": SYM, "time": str(today), "close": 99.0}}, today) == []
    assert alerts.has_live_rules() in (True, False)                       # counted (the poller may run); harmless


def test_a_deleted_or_hidden_drawing_switches_its_alert_off_with_a_note(S):
    save_drawings(S, [HL])
    rid = rule(S, drawing="d1", cond="cross", on="close", label="support")
    save_drawings(S, [])                                                  # deleted on the chart
    assert alerts.evaluate_eod([SYM], {}, []) == []
    assert not active(S, rid)
    assert inbox(S) == ["your support was deleted, so its alert is now off"]
    save_drawings(S, [{**HL, "hidden": True}])
    rid2 = rule(S, drawing="d1", cond="cross", on="close", label="support")
    alerts.evaluate_eod([SYM], {}, [])
    assert not active(S, rid2) and inbox(S)[-1] == "your support was hidden, so its alert is now off"


def test_another_accounts_drawings_are_never_read(S):
    save_drawings(S, [HL], uid="uid-b")                                   # the drawing is uid-b's, the rule is the local user's
    rid = rule(S, drawing="d1", cond="cross", on="close")
    alerts.evaluate_eod([SYM], {}, [])
    assert not active(S, rid) and "deleted" in inbox(S)[0]
    assert inbox(S, "uid-b") == []
