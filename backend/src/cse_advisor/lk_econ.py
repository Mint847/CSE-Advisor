"""Sri Lanka's economic figures beyond rates (Phase C, 11 Dec 2026): GDP and its sectors, industrial production, business
confidence, core and food inflation, unemployment, the current account, external debt, the budget, reserve money, the
CBSL lending rate, the cash reserve ratio, the old interbank rate and the tax rates.

Source: TradingView's ECONOMICS series (the same feed as the bank lending rate and M2 in lk_rates.MONTHLY), one bar per
period, stored in `macro_daily` under the codes below. A period the app had not seen before is a *release*: it is written
to `rate_events` (kind = the series' kind, date = the day the app first saw it, title = the period) so the surprise maths
(releases.py), the calendar and the alerts treat it like an inflation figure. The first fill of a series stores its history
without making releases (that would be years of "new" figures at once).

Also here: the TradingView calendar back to 2022 (decisions, CCPI, NCPI, GDP, CRR with their real release times), and
excess-liquidity / call-money figures read from EconomyNext's article text, which mentions them irregularly.

Display and alerts only. Nothing here feeds an engine score or a BUY.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import MacroDaily, Preference, RateEvent, SessionLocal

log = logging.getLogger(__name__)

# TradingView ECONOMICS symbol -> code (macro_daily, <= 12 chars), release kind (rate_events, <= 12 chars; None = store only),
# label, unit, frequency, and what the release shows: the value itself, or its change on a year before (levels in rupees).
SERIES: dict[str, dict[str, Any]] = {
    "LKGDPYY": {"code": "lk_gdp_yy", "kind": None, "label": "GDP growth", "unit": "% y/y", "freq": "Q"},   # the calendar's "gdp" release
    "LKGDPA": {"code": "lk_gdp_agri", "kind": "gdp_agri", "label": "GDP from agriculture", "unit": "% y/y", "freq": "Q", "show": "yoy"},
    "LKGDPMAN": {"code": "lk_gdp_manu", "kind": "gdp_manu", "label": "GDP from manufacturing", "unit": "% y/y", "freq": "Q", "show": "yoy"},
    "LKGDPC": {"code": "lk_gdp_cons", "kind": "gdp_cons", "label": "GDP from construction", "unit": "% y/y", "freq": "Q", "show": "yoy"},
    # services GDP (LKGDPS) is listed by TradingView but its feed fails (11 Dec 2026): left out
    "LKIPYY": {"code": "lk_ip_yy", "kind": "ip", "label": "Industrial production", "unit": "% y/y", "freq": "M"},
    "LKMPRYY": {"code": "lk_mfg_yy", "kind": "mfg", "label": "Manufacturing production", "unit": "% y/y", "freq": "M"},
    "LKBCOI": {"code": "lk_bci", "kind": "bci", "label": "Business confidence (CBSL)", "unit": "index", "freq": "Q"},
    "LKCIR": {"code": "lk_core_cpi", "kind": "core_cpi", "label": "Core inflation", "unit": "% y/y", "freq": "M"},
    "LKFI": {"code": "lk_food_cpi", "kind": "food_cpi", "label": "Food inflation", "unit": "% y/y", "freq": "M"},
    "LKUR": {"code": "lk_unemp", "kind": "unemp", "label": "Unemployment rate", "unit": "%", "freq": "Q"},
    "LKCA": {"code": "lk_ca", "kind": "ca", "label": "Current account", "unit": "USD mn", "freq": "Q", "scale": 1e-6},
    "LKED": {"code": "lk_ext_debt", "kind": "ext_debt", "label": "External debt", "unit": "USD bn", "freq": "Q", "scale": 1e-9},
    "LKGBP": {"code": "lk_budget", "kind": "budget", "label": "Budget balance", "unit": "% of GDP", "freq": "A"},
    "LKM0": {"code": "lk_m0", "kind": None, "label": "Reserve money (M0)", "unit": "% y/y", "freq": "M", "show": "yoy"},
    "LKLR": {"code": "lk_slfr", "kind": None, "label": "CBSL standing lending rate", "unit": "%", "freq": "M"},
    "LKCRR": {"code": "lk_crr", "kind": None, "label": "Statutory reserve ratio", "unit": "%", "freq": "D"},   # the calendar's "crr"
    "LKINBR": {"code": "lk_interbank", "kind": None, "label": "Interbank rate (to Feb 2024)", "unit": "%", "freq": "D"},
    "LKCTR": {"code": "lk_tax_corp", "kind": "tax_corp", "label": "Corporate income tax rate", "unit": "%", "freq": "A"},
    "LKSTR": {"code": "lk_tax_vat", "kind": "tax_vat", "label": "VAT rate", "unit": "%", "freq": "A"},
    "LKPITR": {"code": "lk_tax_inc", "kind": "tax_inc", "label": "Top personal income tax rate", "unit": "%", "freq": "A"},
}
KIND_INFO: dict[str, dict[str, Any]] = {r["kind"]: {**r, "symbol": sym} for sym, r in SERIES.items() if r["kind"]}
GAP_S = 1.5                                  # between TradingView requests
HISTORY = 400                                # bars asked for (daily series: about a year and a half; the rest: everything)
CAL_BACKFILL_KEY = "econ_calendar_backfilled"
LIQ_BACKFILL_KEY = "econ_liquidity_backfilled"


# ---------------------------------------------------------------- the series
def _day(ts: Any) -> date:
    return ts.date() if hasattr(ts, "date") else date.fromisoformat(str(ts)[:10])


def fetch(sym: str, n: int = HISTORY) -> list[dict[str, Any]]:
    from .tv_client import fetch_bars
    return fetch_bars(sym, "1D", n, exchange="ECONOMICS")


def period_label(d: date, freq: str) -> str:
    if freq == "Q":
        return f"Q{(d.month - 1) // 3 + 1} {d.year}"
    if freq == "A":
        return str(d.year)
    if freq == "M":
        return d.strftime("%b %Y")
    return d.isoformat()


def shown(points: list[tuple[date, float]], i: int, meta: dict[str, Any]) -> float | None:
    """The figure a release shows for point i: the value (scaled), or its change on the same period a year before."""
    if meta.get("show") == "yoy":
        back = 4 if meta["freq"] == "Q" else 12 if meta["freq"] == "M" else 1
        if i - back < 0 or not points[i - back][1]:
            return None
        return round((points[i][1] / points[i - back][1] - 1) * 100, 2)
    return round(points[i][1] * meta.get("scale", 1.0), 4)


def store(s: Session, sym: str, bars: list[dict[str, Any]], seen: datetime | None = None) -> list[dict[str, Any]]:
    """Store one series. Returns the releases found: periods new to the app on a series it already had (none on the
    first fill)."""
    meta = SERIES[sym]
    code = meta["code"]
    have = {d for (d,) in s.execute(select(MacroDaily.date).where(MacroDaily.code == code))}
    first_fill = not have
    for b in bars:
        if b.get("close") is None:
            continue
        d = _day(b["ts"])
        row = s.scalar(select(MacroDaily).where(MacroDaily.code == code, MacroDaily.date == d))
        if row is None:
            s.add(MacroDaily(code=code, date=d, close=float(b["close"])))
        else:
            row.close = float(b["close"])
    s.flush()
    if first_fill or not meta.get("kind"):
        return []
    points = [(d, float(v)) for d, v in s.execute(select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == code).order_by(MacroDaily.date))]
    seen = seen or datetime.utcnow()
    out = []
    for i, (d, _) in enumerate(points):
        if d in have:
            continue
        actual = shown(points, i, meta)
        if actual is None:
            continue
        prev = next((x for x in (shown(points, j, meta) for j in range(i - 1, -1, -1)) if x is not None), None)
        if meta["freq"] == "A" and prev is not None and abs(actual - prev) < 1e-9:
            continue                                         # a tax rate carried into a new year unchanged is no news
        rid = f"econ:{code}:{d.isoformat()}"
        if s.get(RateEvent, rid) is not None:
            continue
        today = (seen + timedelta(hours=5, minutes=30)).date()
        title = f"{meta['label']} {period_label(d, meta['freq'])}"
        s.add(RateEvent(id=rid, kind=meta["kind"], date=today, at=seen, title=title[:120], actual=actual, previous=prev,
                        forecast=None, source="tradingview"))
        out.append({"id": rid, "kind": meta["kind"], "date": today, "period": d, "title": title, "actual": actual, "previous": prev})
    return out


def update(fetcher: Any = None, sleep: Any = time.sleep, only: list[str] | None = None) -> dict[str, Any]:
    """Fetch every series (network first, then one short write each) and alert the new releases."""
    fetcher = fetcher or fetch
    from .lk_curve import retry_locked
    released: list[dict[str, Any]] = []
    failed: list[str] = []
    for k, sym in enumerate(only or list(SERIES)):
        if k:
            sleep(GAP_S)
        try:
            bars = fetcher(sym)
        except Exception as exc:  # noqa: BLE001 - unofficial feed: one retry, then the next series
            try:
                sleep(GAP_S * 2)
                bars = fetcher(sym)
            except Exception:
                log.info("econ %s: %s", sym, exc)
                failed.append(sym)
                continue
        if not bars:
            failed.append(sym)
            continue

        def go(sym=sym, bars=bars) -> list[dict[str, Any]]:
            with SessionLocal.begin() as s:
                return store(s, sym, bars)
        released += retry_locked(go)
    out: dict[str, Any] = {"series": len(only or SERIES) - len(failed), "failed": failed, "released": len(released)}
    if released:
        from . import releases
        out["alerts"] = releases.alert(released)
    return out


# ---------------------------------------------------------------- the calendar since 2022
def backfill_calendar(force: bool = False, js: dict[str, Any] | None = None) -> dict[str, Any]:
    """Decisions, CCPI, NCPI, GDP and CRR since 2022 with their real release times (TradingView keeps nothing older).
    Stored once; the 6-hourly calendar poll keeps it current. Old releases are never announced (rates_alerts.releases
    skips anything older than 3 days)."""
    from . import lk_rates as L
    with SessionLocal() as s:
        if not force and s.get(Preference, CAL_BACKFILL_KEY) is not None:
            return {"skipped": True}
    if js is None:
        js = L.fetch_calendar(date(2022, 1, 1), date.today() + timedelta(days=120))
    evs = L.calendar_events(js)
    with SessionLocal.begin() as s:
        L.store_calendar(s, evs)
        s.merge(Preference(key=CAL_BACKFILL_KEY, value=datetime.utcnow().isoformat(timespec="seconds")))
    return {"events": len(evs)}


# ---------------------------------------------------------------- liquidity in EconomyNext's text
_NUM = r"(\d{2,4}(?:\.\d{1,2})?)\s*(?:billion rupees|bn rupees|billion|bn)\b"
LIQ = re.compile(r"\bexcess\s+(?:market\s+|rupee\s+|overnight\s+)?liquidity\b(?:\s+in\s+the\s+(?:banking\s+system|market|money\s+market))?"
                 r"[^.;]{0,40}?\b(?:swelled|climbed|rose|grew|fell|dropped|declined|increased|eased|was|stood|stands|remained|remain|"
                 r"is|hit|reached|at)\b[^.;\d]{0,30}?(?:to|at|of)?\s*(?:around|about|nearly|almost|roughly|over|some)?\s*(?:Rs\.?\s*)?" + _NUM, re.I)
LIQ_PUSH = re.compile(r"\bpush(?:ed|ing)\s+(?:excess\s+)?(?:market\s+)?liquidity(?:\s+in\s+the\s+banking\s+system)?\s+to\s+(?:around|about|nearly)?\s*"
                      r"(?:Rs\.?\s*)?" + _NUM, re.I)
CALL = re.compile(r"\b(?:average\s+weighted\s+)?call\s+money\s+rate\b[^.;]{0,30}?\b(?:was|stood\s+at|at|closed\s+at|of)\s+"
                  r"(\d{1,2}(?:\.\d{1,2})?)\s*(?:percent|per\s+cent|pct|%)", re.I)
FUTURE = re.compile(r"\b(?:expected|projected|forecast|will|would|could|may|might|target(?:ed)?)\b", re.I)


def parse_liquidity(text: str) -> dict[str, float]:
    """{'liq': Rs bn, 'call': %} when the text states the level (not an amount absorbed, not a forecast)."""
    out: dict[str, float] = {}
    for rx in (LIQ, LIQ_PUSH):
        for m in rx.finditer(text or ""):
            if FUTURE.search(m.group(0)):
                continue
            v = float(m.group(1))
            if 10 <= v <= 3000:
                out["liq"] = v
                break
        if "liq" in out:
            break
    m = CALL.search(text or "")
    if m and not FUTURE.search(m.group(0)):
        v = float(m.group(1))
        if 0 < v < 40:
            out["call"] = v
    return out


def store_liquidity(s: Session, items: list[dict[str, Any]]) -> int:
    """Liquidity / call-money figures from feed items ({title, body, published}). The latest mention of a day wins."""
    from . import lk_rates as L
    n = 0
    for it in items:
        got = parse_liquidity(f"{it.get('title') or ''}. {it.get('body') or ''}")
        d = L.colombo_date(it.get("published")) if isinstance(it.get("published"), datetime) else None
        if not got or d is None:
            continue
        if "liq" in got:
            L._put(s, "lk_liq", d, got["liq"])
            n += 1
        if "call" in got:
            L._put(s, "lk_callrate", d, got["call"])
            n += 1
    return n


def backfill_liquidity(pages: int = 6, get: Any = None, sleep: float = 2.0) -> dict[str, Any]:
    """Once: EconomyNext's search for "excess liquidity", a few pages back."""
    from . import lk_rates as L
    with SessionLocal() as s:
        if s.get(Preference, LIQ_BACKFILL_KEY) is not None:
            return {"skipped": True}
    get = get or (lambda p: L.fetch_feed(page=p, query="excess liquidity"))
    n = 0
    for p in range(1, pages + 1):
        try:
            items = L.feed_items(get(p if p > 1 else None))
        except Exception as exc:  # noqa: BLE001
            log.info("liquidity backfill page %s: %s", p, exc)
            break
        if not items:
            break
        with SessionLocal.begin() as s:
            n += store_liquidity(s, items)
        time.sleep(sleep)
    with SessionLocal.begin() as s:
        s.merge(Preference(key=LIQ_BACKFILL_KEY, value=datetime.utcnow().isoformat(timespec="seconds")))
    return {"figures": n}


# ---------------------------------------------------------------- reading
def points(s: Session, code: str, since: date | None = None) -> list[tuple[date, float]]:
    q = select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == code)
    if since:
        q = q.where(MacroDaily.date >= since)
    return [(d, float(v)) for d, v in s.execute(q.order_by(MacroDaily.date))]


def latest(s: Session, sym: str) -> dict[str, Any] | None:
    """A series' last figure as shown (value or y/y), its period and the one before."""
    meta = SERIES[sym]
    pts = points(s, meta["code"])
    vals = [(d, shown(pts, i, meta)) for i, (d, _) in enumerate(pts)]
    vals = [(d, v) for d, v in vals if v is not None]
    if not vals:
        return None
    d, v = vals[-1]
    return {"symbol": sym, "code": meta["code"], "label": meta["label"], "unit": meta["unit"], "period": period_label(d, meta["freq"]),
            "date": d.isoformat(), "value": v, "previous": vals[-2][1] if len(vals) > 1 else None,
            "spark": [round(x, 3) for _, x in vals[-24:]]}


def stored_count(s: Session) -> int:
    codes = [m["code"] for m in SERIES.values()]
    return s.scalar(select(func.count()).select_from(MacroDaily).where(MacroDaily.code.in_(codes))) or 0


def catch_up() -> None:
    """At start-up: the calendar since 2022 and the liquidity mentions once, then the series if they were never fetched."""
    for job in (backfill_calendar, backfill_liquidity):
        try:
            job()
        except Exception as exc:  # noqa: BLE001
            log.warning("econ %s: %s", job.__name__, exc)
    try:
        with SessionLocal() as s:
            empty = stored_count(s) == 0
        if empty:
            update()
    except Exception as exc:  # noqa: BLE001
        log.warning("econ catch-up: %s", exc)
