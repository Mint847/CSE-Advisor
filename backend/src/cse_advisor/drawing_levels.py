"""Where your chart drawings are on a given day, for alerts on drawings (alerts.py, kind "drawing"; 7 Dec 2026).

A drawing is saved by the chart (UserPref `draw:<symbol>`, see frontend chart/drawGeom.ts) as points of
{time: bar label, price}; a line's price on another day comes from its two points by bar count, the way the chart
draws it (trading days in the data; weekdays past the last bar, like TimeMapper). The alert reads the drawing every
time it is checked, so moving the drawing on the chart moves the alert with it.

Pure functions apart from `find_drawing`; tested in tests/test_drawing_alerts.py."""
from __future__ import annotations

import bisect
from datetime import date, timedelta
from typing import Any

LINE = ("hline", "hray", "trend", "ray", "xline", "arrow")
BAND = ("rect", "channel", "pitchfork")
FIB = ("fib", "fibext")
POSITION = ("long", "short")
FIB_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1]
FIBEXT_LEVELS = [0, 0.382, 0.618, 1, 1.272, 1.618, 2.618]
CONDS: dict[str, tuple[str, ...]] = {
    **{k: ("cross", "cross_up", "cross_down") for k in LINE + FIB},
    **{k: ("exit", "break_up", "break_down") for k in BAND},
    **{k: ("either", "target", "stop") for k in POSITION},
}
NAMES = {"hline": "horizontal line", "hray": "horizontal ray", "trend": "trendline", "ray": "ray", "xline": "extended line",
         "arrow": "arrow", "rect": "box", "channel": "channel", "pitchfork": "pitchfork", "fib": "Fib retracement",
         "fibext": "Fib extension", "long": "long position", "short": "short position"}


def _day(t: Any) -> str:
    return str(t)[:10]


def weekdays_between(a: str, b: str) -> int:
    """Weekdays after day a up to and including day b (0 when b is not after a)."""
    d, end = date.fromisoformat(a), date.fromisoformat(b)
    n = 0
    while d < end:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def index_of(times: list[str], t: str) -> float | None:
    """Bar index of a label on a daily series: its own bar, else the bar on or before it, 0 before the first bar, and the
    weekdays past the last bar for a later day. (An intraday label counts as its day.)"""
    if not times:
        return None
    d = _day(t)
    i = bisect.bisect_right(times, d) - 1
    if i < 0:
        return 0
    if i == len(times) - 1 and d > times[-1]:
        return len(times) - 1 + weekdays_between(times[-1], d)
    return i


def _at(x1: float, y1: float, x2: float, y2: float, i: float) -> float | None:
    return None if x2 == x1 else y1 + (y2 - y1) * (i - x1) / (x2 - x1)


def _within(x1: float, x2: float, i: float, ext_first: bool, ext_second: bool) -> bool:
    """Is bar i on the line from its first point (x1) to its second (x2), counting the sides that extend?"""
    if x1 <= x2:
        return (ext_first or i >= x1) and (ext_second or i <= x2)
    return (ext_second or i >= x2) and (ext_first or i <= x1)


def levels(d: dict[str, Any], times: list[str], i: float) -> dict[str, Any] | None:
    """The drawing's price(s) on bar i, or None when it isn't there that day (a trendline before its start, a ray to
    the left of its first point...). Returns {"line": v} | {"upper": u, "lower": l} | {"levels": [(name, v)]} |
    {"stop": s, "target": t}."""
    k = d.get("kind")
    p1, p2, p3 = d.get("p1"), d.get("p2"), d.get("p3")
    if not p1:
        return None
    st = d.get("style") or {}
    x1 = index_of(times, p1["time"])
    if x1 is None:
        return None
    y1 = float(p1["price"])
    if k == "hline":
        return {"line": y1}
    if k == "hray":
        return {"line": y1} if i >= x1 else None
    if not p2:
        return None
    x2, y2 = index_of(times, p2["time"]), float(p2["price"])
    if x2 is None:
        return None
    ext_l = k == "xline" or bool(st.get("extendL"))
    ext_r = k in ("ray", "xline") or bool(st.get("extendR"))
    if k in ("trend", "ray", "xline", "arrow"):
        v = _at(x1, y1, x2, y2, i) if _within(x1, x2, i, ext_l, ext_r) else None
        return {"line": v} if v is not None else None
    if k == "rect":
        return {"upper": max(y1, y2), "lower": min(y1, y2)} if i >= min(x1, x2) else None
    if k in FIB:
        lv = d.get("levels") or (FIBEXT_LEVELS if k == "fibext" else FIB_LEVELS)
        if k == "fibext":
            if not p3:
                return None
            base = float(p3["price"])
            out = [(lvl, base + (y2 - y1) * lvl) for lvl in lv]
        else:
            out = [(lvl, y2 + (y1 - y2) * lvl) for lvl in lv]
        start = min(x1, x2)
        return {"levels": [(f"{lvl * 100:g}%", round(v, 4)) for lvl, v in out]} if i >= start else None
    if k in POSITION:
        if not p3:
            return None
        return {"stop": y2, "target": float(p3["price"])} if i >= x1 else None
    if not p3:
        return None
    x3, y3 = index_of(times, p3["time"]), float(p3["price"])
    if x3 is None:
        return None
    if k == "channel":
        if not _within(x1, x2, i, ext_l, ext_r):
            return None
        m, m3 = _at(x1, y1, x2, y2, i), _at(x1, y1, x2, y2, x3)
        if m is None or m3 is None:
            return None
        par = m + (y3 - m3)
        return {"upper": max(m, par), "lower": min(m, par)}
    if k == "pitchfork":
        mx, my = (x2 + x3) / 2, (y2 + y3) / 2
        if mx == x1 or i < x1:
            return None
        slope = (my - y1) / (mx - x1)
        tb, tc = y2 + slope * (i - x2), y3 + slope * (i - x3)
        return {"upper": max(tb, tc), "lower": min(tb, tc)}
    return None


def _f(v: float) -> str:
    return f"{v:,.2f}"


def check(d: dict[str, Any], cond: str, prev_px: float, now_px: float, lv_prev: dict[str, Any] | None,
          lv_now: dict[str, Any] | None) -> str | None:
    """Did the price go through the drawing between the previous close and now? Returns the words for the alert."""
    if lv_now is None:
        return None
    what = d.get("name") or NAMES.get(d.get("kind", ""), "drawing")
    k = d.get("kind")
    if "line" in lv_now:
        lp = (lv_prev or {}).get("line", lv_now["line"])
        ln = lv_now["line"]
        up = prev_px < lp and now_px >= ln
        dn = prev_px > lp and now_px <= ln
        if (up and cond in ("cross", "cross_up")) or (dn and cond in ("cross", "cross_down")):
            return f"{'rose' if up else 'fell'} through your {what} ({_f(ln)}) to {_f(now_px)}"
        return None
    if "levels" in lv_now:
        prev_lv = dict((lv_prev or {}).get("levels") or [])
        for name, ln in lv_now["levels"]:
            lp = prev_lv.get(name, ln)
            up = prev_px < lp and now_px >= ln
            dn = prev_px > lp and now_px <= ln
            if (up and cond in ("cross", "cross_up")) or (dn and cond in ("cross", "cross_down")):
                return f"{'rose' if up else 'fell'} through the {name} level of your {what} ({_f(ln)}) to {_f(now_px)}"
        return None
    if "upper" in lv_now:
        up_p = (lv_prev or {}).get("upper", lv_now["upper"])
        lo_p = (lv_prev or {}).get("lower", lv_now["lower"])
        brk_up = prev_px <= up_p and now_px > lv_now["upper"]
        brk_dn = prev_px >= lo_p and now_px < lv_now["lower"]
        if brk_up and cond in ("exit", "break_up"):
            return f"broke above your {what} ({_f(lv_now['upper'])}) to {_f(now_px)}"
        if brk_dn and cond in ("exit", "break_down"):
            return f"broke below your {what} ({_f(lv_now['lower'])}) to {_f(now_px)}"
        return None
    if "stop" in lv_now:
        long = k == "long"
        tgt, stp = lv_now["target"], lv_now["stop"]
        hit_t = (prev_px < tgt <= now_px) if long else (prev_px > tgt >= now_px)
        hit_s = (prev_px > stp >= now_px) if long else (prev_px < stp <= now_px)
        if hit_t and cond in ("either", "target"):
            return f"reached the target of your {what} ({_f(tgt)}): {_f(now_px)}"
        if hit_s and cond in ("either", "stop"):
            return f"reached the stop of your {what} ({_f(stp)}): {_f(now_px)}"
    return None


def find_drawing(value: Any, drawing_id: str) -> dict[str, Any] | None:
    """The drawing with this id in a saved `draw:<symbol>` value, in any set (an old plain list too)."""
    if isinstance(value, list):
        pools = [value]
    elif isinstance(value, dict):
        pools = [x.get("drawings") or [] for x in value.get("sets") or [] if isinstance(x, dict)]
    else:
        return None
    for pool in pools:
        for d in pool:
            if isinstance(d, dict) and d.get("id") == drawing_id:
                return d
    return None
