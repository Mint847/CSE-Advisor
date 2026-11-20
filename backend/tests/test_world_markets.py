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
