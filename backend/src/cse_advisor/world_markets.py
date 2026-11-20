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
}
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


def board(exchanges: list[str], now: datetime | None = None) -> list[dict[str, Any]]:
    """The markets behind these exchanges (each once), US first, then by the next change."""
    seen: list[str] = []
    for ex in exchanges:
        m = market_of(ex)
        if m and m not in seen:
            seen.append(m)
    rows = [status(m, now) for m in seen]
    return sorted(rows, key=lambda r: (r["market"] != "US", not r["open"], r["next_change"] or "9"))
