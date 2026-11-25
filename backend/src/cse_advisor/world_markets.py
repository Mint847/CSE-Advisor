"""Is each world market open right now? (the GLB page's market clock)

Worked out from each exchange's regular hours in its own time zone (daylight saving is handled by the zone), its lunch
break, and, for the US, pre-market (04:00-09:30), after-hours (16:00-20:00), the NYSE / Nasdaq holidays and early closes.
Other exchanges' holidays are not all known: there a holiday shows as "open" (the prices simply won't move), which the page
says. No network call.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

UTC = ZoneInfo("UTC")
COLOMBO = ZoneInfo("Asia/Colombo")

# market -> (label, time zone, regular sessions [(open, close), ...])
MARKETS: dict[str, tuple[str, str, list[tuple[time, time]]]] = {
    "US": ("US (NYSE · Nasdaq)", "America/New_York", [(time(9, 30), time(16, 0))]),
    "KRX": ("Korea (KRX)", "Asia/Seoul", [(time(9, 0), time(15, 30))]),
    "TSE": ("Japan (TSE)", "Asia/Tokyo", [(time(9, 0), time(11, 30)), (time(12, 30), time(15, 30))]),
    "TWSE": ("Taiwan (TWSE)", "Asia/Taipei", [(time(9, 0), time(13, 30))]),
    "HKEX": ("Hong Kong (HKEX)", "Asia/Hong_Kong", [(time(9, 30), time(12, 0)), (time(13, 0), time(16, 0))]),
    "SSE": ("Shanghai / Shenzhen", "Asia/Shanghai", [(time(9, 30), time(11, 30)), (time(13, 0), time(15, 0))]),
    "NSE": ("India (NSE · BSE)", "Asia/Kolkata", [(time(9, 15), time(15, 30))]),
    "SGX": ("Singapore (SGX)", "Asia/Singapore", [(time(9, 0), time(12, 0)), (time(13, 0), time(17, 0))]),
    "ASX": ("Australia (ASX)", "Australia/Sydney", [(time(10, 0), time(16, 0))]),
    "LSE": ("London (LSE)", "Europe/London", [(time(8, 0), time(16, 30))]),
    "XETR": ("Germany (Xetra)", "Europe/Berlin", [(time(9, 0), time(17, 30))]),
    "EURONEXT": ("Euronext", "Europe/Paris", [(time(9, 0), time(17, 30))]),
    "SIX": ("Switzerland (SIX)", "Europe/Zurich", [(time(9, 0), time(17, 30))]),
    "TSX": ("Canada (TSX)", "America/Toronto", [(time(9, 30), time(16, 0))]),
    "CSE": ("Sri Lanka (CSE)", "Asia/Colombo", [(time(9, 30), time(14, 30))]),
}
# the GLB page's timers: the major markets, plus the CSE
MAJOR = ("US", "LSE", "XETR", "TSE", "HKEX", "SSE", "NSE", "KRX", "ASX", "CSE")
EXCHANGE_MARKET = {"NASDAQ": "US", "NYSE": "US", "AMEX": "US", "NYSEARCA": "US", "BSE": "NSE", "SZSE": "SSE"}
US_EXTENDED = (time(4, 0), time(20, 0))
# NYSE / Nasdaq full-day holidays and 13:00 early closes (published calendars, 2026-2027)
HOLIDAYS = {"US": {date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3), date(2026, 5, 25), date(2026, 6, 19),
                   date(2026, 7, 3), date(2026, 9, 7), date(2026, 11, 26), date(2026, 12, 25), date(2027, 1, 1), date(2027, 1, 18),
                   date(2027, 2, 15), date(2027, 3, 26), date(2027, 5, 31), date(2027, 6, 18), date(2027, 7, 5), date(2027, 9, 6),
                   date(2027, 11, 25), date(2027, 12, 24)},
            "KRX": {date(2026, 12, 25), date(2026, 12, 31), date(2027, 1, 1)}}
EARLY_CLOSE = {"US": {date(2026, 11, 27): time(13, 0), date(2026, 12, 24): time(13, 0), date(2027, 11, 26): time(13, 0)}}


def market_of(exchange: str) -> str | None:
    ex = exchange.upper()
    m = EXCHANGE_MARKET.get(ex, ex)
    return m if m in MARKETS else None


def _sessions(market: str, d: date) -> list[tuple[datetime, datetime]]:
    """The regular sessions on local date `d`, as UTC datetimes (none on weekends and known holidays)."""
    _, zone, sess = MARKETS[market]
    if d.weekday() >= 5 or d in HOLIDAYS.get(market, set()):
        return []
    tz = ZoneInfo(zone)
    early = EARLY_CLOSE.get(market, {}).get(d)
    out = []
    for o, c in sess:
        if early and o >= early:
            continue
        c = min(c, early) if early else c
        out.append((datetime.combine(d, o, tz).astimezone(UTC), datetime.combine(d, c, tz).astimezone(UTC)))
    return out


def status(market: str, now: datetime | None = None) -> dict[str, Any]:
    """{status: open | lunch | pre | post | closed | holiday, opens_at / closes_at (UTC ISO, the next change), ...}"""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    label, zone, _ = MARKETS[market]
    tz = ZoneInfo(zone)
    local = now.astimezone(tz)
    today = local.date()
    st, change, what = "closed", None, None
    todays = _sessions(market, today)
    for i, (o, c) in enumerate(todays):
        if o <= now < c:
            st, change, what = "open", c, "closes"
            break
        if i + 1 < len(todays) and c <= now < todays[i + 1][0]:
            st, change, what = "lunch", todays[i + 1][0], "reopens"
            break
    if st == "closed":
        nxt = None
        for k in range(0, 12):                          # the next regular open
            for o, _c in _sessions(market, today + timedelta(days=k)):
                if o > now:
                    nxt = o
                    break
            if nxt:
                break
        change, what = nxt, "opens"
        if market == "US" and todays:
            pre = datetime.combine(today, US_EXTENDED[0], tz).astimezone(UTC)
            post = datetime.combine(today, US_EXTENDED[1], tz).astimezone(UTC)
            if pre <= now < todays[0][0]:
                st = "pre"
            elif todays[-1][1] <= now < post:
                st = "post"
        if not todays and today in HOLIDAYS.get(market, set()):
            st = "holiday"
    early = EARLY_CLOSE.get(market, {}).get(today)
    return {"market": market, "label": label, "status": st, "open": st == "open", "local_time": local.strftime("%a %H:%M"),
            "next_change": change.isoformat().replace("+00:00", "Z") if change else None, "next_what": what,
            "next_colombo": change.astimezone(COLOMBO).strftime("%a %H:%M") if change else None,
            "early_close": early.strftime("%H:%M") if early else None,
            "holidays_known": market in HOLIDAYS}


def cse_closed_today(now: datetime) -> bool:
    """The CSE says it is closed on a weekday during its hours, and it hasn't opened today: a Poya day or other holiday.
    Read from the live quote loop's cached marketStatus (no network call here); False when unknown."""
    try:
        import time as _t
        from . import live
        st = live._status
    except Exception:  # noqa: BLE001
        return False
    if st.get("open") is not False or _t.monotonic() - float(st.get("at") or 0) > 600:
        return False
    local = now.astimezone(COLOMBO)
    o, c = MARKETS["CSE"][2][0]
    return local.weekday() < 5 and o <= local.time() <= c and st.get("open_seen") != local.date()


def _iso(t: datetime | None) -> str | None:
    return t.astimezone(UTC).isoformat().replace("+00:00", "Z") if t else None


def _day_with_sessions(market: str, d: date, ahead: int = 12) -> tuple[date, list[tuple[datetime, datetime]]] | None:
    for k in range(ahead):
        ss = _sessions(market, d + timedelta(days=k))
        if ss:
            return d + timedelta(days=k), ss
    return None


def session(market: str, now: datetime | None = None) -> dict[str, Any]:
    """What a ticking timer needs, as UTC times: the current (or next) trading day's open and close, its lunch breaks,
    the last close, the next open, and for the US the pre-market start and after-hours end. The browser counts down."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    label, zone, _ = MARKETS[market]
    tz = ZoneInfo(zone)
    st = status(market, now)
    today = now.astimezone(tz).date()
    holiday_now = market == "CSE" and cse_closed_today(now)
    if holiday_now:
        st = {**st, "status": "holiday", "open": False}
    # the day the timer is about: today while today's session is still to come or running, else the next trading day
    todays = [] if holiday_now else _sessions(market, today)
    if todays and now < todays[-1][1]:
        day, ss = today, todays
    else:
        nxt = _day_with_sessions(market, today + timedelta(days=1))
        day, ss = nxt if nxt else (today, [])
    prev = None                                          # the most recent close before now
    for k in range(0, 12):
        p = _sessions(market, today - timedelta(days=k))
        closes = [c for _o, c in p if c <= now]
        if closes:
            prev = max(closes)
            break
    opens = [o for o, _c in ss if o > now]
    out = {"market": market, "label": label, "zone": zone, "status": st["status"], "local_time": st["local_time"],
           "day": str(day), "open_at": _iso(ss[0][0]) if ss else None, "close_at": _iso(ss[-1][1]) if ss else None,
           "breaks": [[_iso(ss[i][1]), _iso(ss[i + 1][0])] for i in range(len(ss) - 1)],
           "next_open_at": _iso(opens[0]) if opens else None, "last_close_at": _iso(prev),
           "early_close": st["early_close"], "holidays_known": market in HOLIDAYS or market == "CSE"}
    if market == "US" and ss:
        out["pre_at"] = _iso(datetime.combine(day, US_EXTENDED[0], tz))
        out["post_until"] = _iso(datetime.combine(day, US_EXTENDED[1], tz))
        if st["status"] == "post":                       # after hours run on from today's close
            out["post_until"] = _iso(datetime.combine(today, US_EXTENDED[1], tz))
    return out


def colombo_day_segments(market: str, now: datetime | None = None) -> list[dict[str, Any]]:
    """This market's trading hours that fall within today's Colombo calendar day (00:00-24:00 Colombo), for the
    timeline: [{start, end (UTC ISO), kind: regular | pre | post}]."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    cday = now.astimezone(COLOMBO).date()
    lo = datetime.combine(cday, time(0), COLOMBO).astimezone(UTC)
    hi = lo + timedelta(days=1)
    tz = ZoneInfo(MARKETS[market][1])
    segs = []
    for k in (-1, 0, 1):
        d = cday + timedelta(days=k)
        ss = _sessions(market, d)
        if market == "CSE" and d == cday and cse_closed_today(now):
            ss = []
        parts = [(o, c, "regular") for o, c in ss]
        if market == "US" and ss:
            parts += [(datetime.combine(d, US_EXTENDED[0], tz).astimezone(UTC), ss[0][0], "pre"),
                      (ss[-1][1], datetime.combine(d, US_EXTENDED[1], tz).astimezone(UTC), "post")]
        for o, c, kind in parts:
            o2, c2 = max(o, lo), min(c, hi)
            if o2 < c2:
                segs.append({"start": _iso(o2), "end": _iso(c2), "kind": kind})
    return sorted(segs, key=lambda x: x["start"])


def major_board(now: datetime | None = None) -> list[dict[str, Any]]:
    """The GLB timers: each major market's session and today's segments, soonest change first (open ones first)."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    rows = [{**session(m, now), "segments": colombo_day_segments(m, now)} for m in MAJOR]
    rank = {"open": 0, "lunch": 1, "pre": 2, "post": 3, "closed": 4, "holiday": 5}
    return sorted(rows, key=lambda r: (rank.get(r["status"], 9), r["close_at"] if r["status"] == "open" else (r["next_open_at"] or "9")))


def board(exchanges: list[str], now: datetime | None = None) -> list[dict[str, Any]]:
    """The markets behind these exchanges (each once), US first, then by the next change."""
    seen: list[str] = []
    for ex in exchanges:
        m = market_of(ex)
        if m and m not in seen:
            seen.append(m)
    rows = [status(m, now) for m in seen]
    return sorted(rows, key=lambda r: (r["market"] != "US", not r["open"], r["next_change"] or "9"))
