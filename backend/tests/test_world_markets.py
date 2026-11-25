"""The GLB market clock: open / closed / lunch / pre / post / holiday at fixed moments, daylight saving, Colombo times."""
from datetime import datetime
from zoneinfo import ZoneInfo

from cse_advisor import world_markets as M

UTC = ZoneInfo("UTC")


def at(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


def test_us_regular_session_and_close_in_colombo():
    s = M.status("US", at(2026, 11, 20, 15, 0))                    # Fri 10:00 New York (winter, UTC-5)
    assert s["status"] == "open" and s["next_what"] == "closes" and s["next_change"] == "2026-11-20T21:00:00Z"
    assert s["next_colombo"] == "Sat 02:30"                          # 16:00 New York = 02:30 next morning in Colombo


def test_us_pre_post_and_weekend():
    assert M.status("US", at(2026, 11, 20, 12, 0))["status"] == "pre"      # 07:00 New York
    assert M.status("US", at(2026, 11, 20, 22, 0))["status"] == "post"     # 17:00 New York
    w = M.status("US", at(2026, 11, 21, 15, 0))                            # Saturday
    assert w["status"] == "closed" and w["next_what"] == "opens" and w["next_change"] == "2026-11-23T14:30:00Z"


def test_us_thanksgiving_and_early_close():
    t = M.status("US", at(2026, 11, 26, 15, 0))
    assert t["status"] == "holiday" and t["next_change"] == "2026-11-27T14:30:00Z"
    f = M.status("US", at(2026, 11, 27, 15, 0))
    assert f["status"] == "open" and f["early_close"] == "13:00" and f["next_change"] == "2026-11-27T18:00:00Z"


def test_us_summer_time():
    assert M.status("US", at(2027, 7, 1, 13, 45))["status"] == "open"     # 09:45 New York in summer (UTC-4)
    assert M.status("US", at(2027, 7, 1, 13, 15))["status"] == "pre"


def test_tokyo_lunch_and_korea():
    assert M.status("TSE", at(2026, 11, 20, 3, 0))["status"] == "lunch"    # 12:00 Tokyo
    assert M.status("TSE", at(2026, 11, 20, 1, 0))["status"] == "open"
    k = M.status("KRX", at(2026, 11, 20, 7, 0))                            # 16:00 Seoul: closed
    assert k["status"] == "closed" and k["next_change"] == "2026-11-23T00:00:00Z"


def test_board_groups_exchanges():
    b = M.board(["NASDAQ", "NYSE", "KRX", "KRX", "WEIRD"], at(2026, 11, 20, 15, 0))
    assert [r["market"] for r in b] == ["US", "KRX"]


# ---------------------------------------------------------------- the GLB timers
def test_session_while_open_and_after_the_close():
    s = M.session("US", at(2026, 11, 20, 15, 0))                    # Fri 10:00 New York
    assert s["status"] == "open" and s["open_at"] == "2026-11-20T14:30:00Z" and s["close_at"] == "2026-11-20T21:00:00Z"
    assert s["pre_at"] == "2026-11-20T09:00:00Z" and s["post_until"] == "2026-11-21T01:00:00Z"
    c = M.session("US", at(2026, 11, 21, 3, 0))                     # Saturday morning
    assert c["status"] == "closed" and c["last_close_at"] == "2026-11-20T21:00:00Z" and c["next_open_at"] == "2026-11-23T14:30:00Z"


def test_session_thanksgiving_early_close_and_lunch():
    t = M.session("US", at(2026, 11, 26, 15, 0))
    assert t["status"] == "holiday" and t["day"] == "2026-11-27" and t["close_at"] == "2026-11-27T18:00:00Z" and t["early_close"] is None
    tk = M.session("TSE", at(2026, 11, 20, 3, 0))                   # 12:00 Tokyo
    assert tk["status"] == "lunch" and tk["breaks"] == [["2026-11-20T02:30:00Z", "2026-11-20T03:30:00Z"]]


def test_session_daylight_saving_march():
    before = M.session("US", at(2027, 3, 12, 15, 0))                # winter: opens 14:30 UTC
    after = M.session("US", at(2027, 3, 15, 15, 0))                 # summer time from 14 Mar: 13:30 UTC
    assert before["open_at"] == "2027-03-12T14:30:00Z" and after["open_at"] == "2027-03-15T13:30:00Z"


def test_cse_hours_and_a_poya_day(monkeypatch):
    import time as _t
    from cse_advisor import live
    s = M.session("CSE", at(2026, 11, 24, 5, 0))                    # Tue 10:30 Colombo
    assert s["status"] == "open" and s["open_at"] == "2026-11-24T04:00:00Z" and s["close_at"] == "2026-11-24T09:00:00Z"
    monkeypatch.setattr(live, "_status", {"at": _t.monotonic(), "open": False, "open_seen": None})   # the CSE says closed
    h = M.session("CSE", at(2026, 11, 24, 5, 0))
    assert h["status"] == "holiday" and h["day"] == "2026-11-25"


def test_major_board_and_timeline():
    b = M.major_board(at(2026, 11, 20, 15, 0))
    assert {r["market"] for r in b} == set(M.MAJOR) and b[0]["status"] == "open"
    us = next(r for r in b if r["market"] == "US")
    # Fri 20 Nov in Colombo: Thursday's US session until 02:30 and its after hours, then Friday's pre-market from 14:30 and
    # the session from 20:00, clipped at midnight Colombo
    assert [s["kind"] for s in us["segments"]] == ["regular", "post", "pre", "regular"]
    assert us["segments"][0]["start"] == "2026-11-19T18:30:00Z" and us["segments"][-1]["end"] == "2026-11-20T18:30:00Z"
