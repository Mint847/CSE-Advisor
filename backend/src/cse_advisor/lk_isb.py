"""Sri Lanka's US-dollar government bonds (ISBs), from TradingView's Bonds.com prices (display + alerts).

The bonds issued in the December 2024 restructuring (the XS2966... series) trade abroad; their prices are the clearest
daily read of how foreign investors see Sri Lanka's credit. Bonds.com (TradingView prefix BONDSCOM) has daily bars from
December 2024 / January 2025. The bonds are found by TradingView's symbol search (weekly, RegS lines only: the 144A
lines are the same bonds sold to US buyers) and their daily bars are kept in GlobalPrice under "BONDSCOM:<ISIN>".

No yield is worked out: these bonds' coupons step up over time, several repay in instalments and some pay more if GDP
beats the IMF's path, so a yield from today's coupon would be badly wrong. Prices only, in US dollars per 100 of face
value. The equal-weight average of their daily changes is the "ISB index"; a fall of 2 points or more in a day alerts.
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import date, datetime, timedelta
from typing import Any, Callable

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import GlobalPrice, Preference, SessionLocal

log = logging.getLogger(__name__)
EXCHANGE = "BONDSCOM"
LIST_PREF = "lk_isb_bonds"
QUERIES = ("XS2966", "Government of Sri Lanka RegS")
DESC = re.compile(r"Government of Sri Lanka\s+(\d+(?:\.\d+)?)%\s+(\d{1,2}-[A-Z]{3}-\d{4})\s+RegS", re.I)
HISTORY_BARS = 1500
TOP_UP_BARS = 20
GAP_S = 1.5
SHOCK_PTS = 2.0                    # the average price falls this many points in a day: alert (Telegram)
JUMP_PTS = 2.0                     # ... or rises: inbox
STALE_DAYS = 6                     # a bond whose last price is older than this is left out of today's average
# found by the search on 11 Dec 2026; used until the first weekly discovery runs
KNOWN = [
    {"isin": "XS2966242500", "coupon": 4.0, "maturity": "2028-04-15"},
    {"isin": "XS2966241361", "coupon": 3.1, "maturity": "2030-01-15"},
    {"isin": "XS2966241445", "coupon": 3.35, "maturity": "2033-03-15"},
    {"isin": "XS2966242179", "coupon": 3.6, "maturity": "2035-06-15"},
    {"isin": "XS2966241957", "coupon": 3.6, "maturity": "2036-05-15"},
    {"isin": "XS2966242096", "coupon": 3.6, "maturity": "2038-02-15"},
    {"isin": "XS2966242682", "coupon": 1.5, "maturity": "2038-06-15"},
]


def tv(isin: str) -> str:
    return f"{EXCHANGE}:{isin}"


def label(b: dict[str, Any]) -> str:
    m = date.fromisoformat(b["maturity"])
    return f"{b['coupon']:g}% {m:%b %Y}"


# ---------------------------------------------------------------- the list of bonds
def parse_search(js: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for s in (js or {}).get("symbols") or []:
        if (s.get("prefix") or s.get("exchange")) not in (EXCHANGE, "Bonds.com"):
            continue
        m = DESC.search(str(s.get("description") or ""))
        sym = str(s.get("symbol") or "")
        if not m or not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", sym):
            continue
        try:
            mat = datetime.strptime(m.group(2).title(), "%d-%b-%Y").date()
        except ValueError:
            continue
        out.append({"isin": sym, "coupon": float(m.group(1)), "maturity": mat.isoformat()})
    return out


def bonds(s: Session, today: date | None = None) -> list[dict[str, Any]]:
    """The bonds not yet matured, shortest first."""
    today = today or date.today()
    p = s.get(Preference, LIST_PREF)
    rows = KNOWN
    if p and p.value:
        try:
            rows = json.loads(p.value) or KNOWN
        except ValueError:
            pass
    return sorted((b for b in rows if date.fromisoformat(b["maturity"]) > today), key=lambda b: (b["maturity"], b["coupon"]))


def discover(get: Callable[[str, int], dict[str, Any]] | None = None) -> dict[str, Any]:
    """Weekly: TradingView's symbol search for the government's RegS dollar bonds on Bonds.com. New issues appear by
    themselves; nothing is dropped if the search comes back empty."""
    from .lk_curve import _search
    get = get or _search
    found: dict[str, dict[str, Any]] = {}
    for q in QUERIES:
        start = 0
        for _ in range(8):
            js = get(q, start)
            for b in parse_search(js):
                found[b["isin"]] = b
            n = len(js.get("symbols") or [])
            if not n or not js.get("symbols_remaining"):
                break
            start += n
    if not found:
        return {"bonds": 0, "new": 0}
    with SessionLocal.begin() as s:
        have = {b["isin"] for b in bonds(s, date.min)}
        s.merge(Preference(key=LIST_PREF, value=json.dumps(sorted(found.values(), key=lambda b: b["maturity"]))))
    return {"bonds": len(found), "new": len(set(found) - have)}


# ---------------------------------------------------------------- prices
def fetch(isin: str, n: int) -> pd.DataFrame:
    """Daily bars. Read raw (tv_client): its stamps are 00:00 UTC = 05:30 Colombo, so the date is the trading day.
    (globalstocks.bars shifts these back a day, to Sunday-Thursday.)"""
    from .tv_client import fetch_bars
    rows = fetch_bars(isin, "1D", n, exchange=EXCHANGE)
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([{"ts": pd.Timestamp(r["ts"].date()), "open": r["open"], "high": r["high"], "low": r["low"], "close": r["close"],
                        "volume": r.get("volume") or 0} for r in rows if r.get("close")])
    return df.drop_duplicates("ts", keep="last").set_index("ts").sort_index()


def update(fetcher: Callable[[str, int], pd.DataFrame] | None = None, sleep: Callable[[float], None] = time.sleep,
           alert: bool = True) -> dict[str, Any]:
    """Each evening: every bond's latest bars (all of them the first time), one short write each; then the alert."""
    from .globalstocks import store_bars
    from .lk_curve import retry_locked
    fetcher = fetcher or fetch
    with SessionLocal() as s:
        todo = [(b["isin"], s.query(GlobalPrice).filter(GlobalPrice.symbol == tv(b["isin"])).count()) for b in bonds(s)]
    out: dict[str, Any] = {"updated": 0, "failed": []}
    for i, (isin, n_have) in enumerate(todo):
        if i:
            sleep(GAP_S)
        try:
            df = fetcher(isin, HISTORY_BARS if n_have < 30 else TOP_UP_BARS)
        except Exception as exc:  # noqa: BLE001
            log.warning("isb %s: %s", isin, exc)
            df = pd.DataFrame()
        if df is None or df.empty:
            out["failed"].append(isin)
            continue

        def go(isin: str = isin, df: pd.DataFrame = df) -> int:
            with SessionLocal.begin() as s:
                return store_bars(s, tv(isin), df)
        retry_locked(go)
        out["updated"] += 1
    if alert:
        out["alert"] = check_alert()
    return out


def catch_up() -> dict[str, Any] | None:
    """At start-up: load the history if it isn't there yet."""
    try:
        with SessionLocal() as s:
            first = bonds(s)[0]["isin"] if bonds(s) else None
            have = s.query(GlobalPrice).filter(GlobalPrice.symbol == tv(first)).count() if first else 0
        return update(alert=False) if first and have < 30 else None
    except Exception as exc:  # noqa: BLE001 - a start-up helper must never stop the app
        log.warning("isb catch-up: %s", exc)
        return None


def _closes(s: Session, isin: str, since: date | None = None) -> dict[date, float]:
    q = select(GlobalPrice.date, GlobalPrice.close).where(GlobalPrice.symbol == tv(isin))
    if since:
        q = q.where(GlobalPrice.date >= since)
    return {d: float(c) for d, c in s.execute(q.order_by(GlobalPrice.date))}


def index(series: dict[str, dict[date, float]]) -> list[tuple[date, float, float, int]]:
    """The equal-weight average daily change of the bonds priced on both days -> [(date, index level (start = 100),
    average change in points, bonds counted)]. A bond joins on its second day of prices."""
    days = sorted({d for ser in series.values() for d in ser})
    out: list[tuple[date, float, float, int]] = []
    level = 100.0
    last: dict[str, tuple[date, float]] = {}
    for d in days:
        pts, rets = [], []
        for isin, ser in series.items():
            if d not in ser:
                continue
            prev = last.get(isin)
            if prev and (d - prev[0]).days <= STALE_DAYS and prev[1] > 0:
                pts.append(ser[d] - prev[1])
                rets.append(ser[d] / prev[1] - 1)
            last[isin] = (d, ser[d])
        if rets:
            level *= 1 + sum(rets) / len(rets)
            out.append((d, round(level, 3), round(sum(pts) / len(pts), 3), len(pts)))
        elif not out:
            out.append((d, level, 0.0, 0))
    return out


def view(s: Session, today: date | None = None) -> dict[str, Any]:
    """The table (price, day / 1-month / since-issue change, a 60-day spark) and the ISB index."""
    today = today or date.today()
    rows, series = [], {}
    for b in bonds(s, today):
        ser = _closes(s, b["isin"])
        if not ser:
            rows.append({**b, "label": label(b), "price": None})
            continue
        series[b["isin"]] = ser
        ds = sorted(ser)
        last_d = ds[-1]
        px = ser[last_d]
        prev = ser[ds[-2]] if len(ds) > 1 else None
        m1 = next((ser[d] for d in reversed(ds) if d <= last_d - timedelta(days=30)), None)
        y1 = [ser[d] for d in ds if d >= last_d - timedelta(days=365)]
        rows.append({**b, "label": label(b), "tv": tv(b["isin"]), "price": round(px, 3), "date": last_d.isoformat(),
                     "day": round(px - prev, 3) if prev is not None else None, "m1": round(px - m1, 3) if m1 is not None else None,
                     "first": round(ser[ds[0]], 3), "first_date": ds[0].isoformat(), "hi52": round(max(y1), 3), "lo52": round(min(y1), 3),
                     "stale": (today - last_d).days > STALE_DAYS, "spark": [round(ser[d], 3) for d in ds[-60:]]})
    idx = index(series)
    last = idx[-1] if idx else None
    m1 = next((x for x in reversed(idx) if last and x[0] <= last[0] - timedelta(days=30)), None)
    return {"bonds": rows, "asof": last[0].isoformat() if last else None,
            "index": {"level": last[1], "day_pts": last[2], "n": last[3],
                      "m1_pct": round((last[1] / m1[1] - 1) * 100, 2) if m1 else None,
                      "points": [{"date": d.isoformat(), "level": lv} for d, lv, _, _ in idx]} if last else None,
            "shock_pts": SHOCK_PTS,
            "note": "Bonds.com prices via TradingView, US$ per 100 of face value, RegS lines. No yield is shown: the coupons step "
                    "up over time, several bonds repay in instalments and some pay more if GDP beats the IMF's path, so a yield "
                    "from today's coupon would mislead. The ISB index chains the bonds' equal-weight average daily change "
                    "(start = 100)."}


def check_alert(today: date | None = None) -> dict[str, Any]:
    """The latest day's average change: a fall of SHOCK_PTS or more -> Telegram (big); a rise of JUMP_PTS -> inbox."""
    from . import rates_alerts
    today = today or date.today()
    with SessionLocal() as s:
        v = view(s, today)
    ix = v.get("index")
    if not ix or not v.get("asof") or (today - date.fromisoformat(v["asof"])).days > 4 or ix["n"] < 3:
        return {"events": 0, "telegram": 0}
    pts = ix["day_pts"]
    if pts > -SHOCK_PTS and pts < JUMP_PTS:
        return {"events": 0, "telegram": 0}
    fall = pts <= -SHOCK_PTS
    worst = sorted((b for b in v["bonds"] if b.get("day") is not None), key=lambda b: b["day"])
    one = worst[0] if fall else worst[-1]
    text = (f"Sri Lanka's dollar bonds {'fell' if fall else 'rose'} {abs(pts):.1f} points on average on {date.fromisoformat(v['asof']):%d %b}"
            f" ({ix['n']} bonds; {one['label']} {one['day']:+.2f} to {one['price']:.2f}). "
            + ("A fall this size is a sign foreign investors are selling Sri Lanka risk." if fall else "A rise this size usually follows good news."))
    item = {"kind": "rates", "symbol": None, "inbox": text, "key": f"rates:isb:{v['asof']}", "tg_level": "big" if fall else "routine",
            "rank": 70 if fall else 35, "data": {"type": "isb", "day_pts": pts, "date": v["asof"]},
            "telegram": f"{'📉' if fall else '📈'} <b>Sri Lanka dollar bonds</b> {text}"}
    return rates_alerts.send([item])
