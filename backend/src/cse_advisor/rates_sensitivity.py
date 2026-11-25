"""Which stocks move with Sri Lankan interest rates (the RATES table and the chip on a stock's DES tab).

For each stock in anyone's lists or portfolio, plus every bank and finance / leasing company:
- rate beta: the stock's weekly % move per +1 percentage point (100 bp) in the 3-month T-bill yield, by least squares
  over the last few years (settings rates.signals.sensitivity_years), with its standard error; "unclear" when |t| < 2.
  The 3-month bill is used because it is the longest weekly series the app holds (CBSL's weekly figures since 1996,
  then each auction); the bond history only starts in Oct 2026.
- the same for the ASPI, as the yardstick;
- debt / equity (TradingView's latest quarter) and the sector;
- the median 20-session change after past policy-rate hikes and cuts (rates_study.returns_after).
One run a night after the evening analysis (jobs.py). A description of the past, not a forecast; no engine uses it.
"""
from __future__ import annotations

import json
import logging
import math
import statistics
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import DATA_DIR, settings
from .db import EarningsCompany, ListedMeta, MarketClose, MarketDaily, Position, PriceDaily, RateEvent, SessionLocal, WatchlistItem

log = logging.getLogger(__name__)
PATH = DATA_DIR / "studies" / "rates_sensitivity.json"
BANKS = ("Major Banks", "Regional Banks")
FINANCE = ("Finance/Rental/Leasing",)
MIN_WEEKS = 40
MAX_WEEKLY = 0.5             # a weekly move beyond ±50% in raw closes is a split or bonus issue, not a market move


def years() -> float:
    return float(((settings().get("rates") or {}).get("signals") or {}).get("sensitivity_years", 6))


# ---------------------------------------------------------------- the maths (pure)
def weekly(px: pd.Series) -> pd.Series:
    """Friday-to-Friday closes (the last close of each week)."""
    px = px.dropna().sort_index()
    px.index = pd.DatetimeIndex(px.index)
    return px.resample("W-FRI").last()


def rate_changes(rate: pd.Series) -> pd.Series:
    """Weekly change in the yield in percentage points; a week with no figure on either side gives no change (a gap is
    never spread over one week)."""
    w = weekly(rate)
    return w.diff()


def beta(returns: pd.Series, dy: pd.Series) -> dict[str, Any] | None:
    """OLS of weekly returns on weekly yield changes (pp): % move per +1 pp, its standard error, t, n, R²."""
    d = pd.concat([returns.rename("r"), dy.rename("y")], axis=1).dropna()
    d = d[d["r"].abs() <= MAX_WEEKLY]
    n = len(d)
    if n < MIN_WEEKS or d["y"].var() == 0:
        return None
    x, y = d["y"].to_numpy(float), d["r"].to_numpy(float)
    xm, ym = x.mean(), y.mean()
    sxx = float(((x - xm) ** 2).sum())
    if sxx <= 0:
        return None
    b = float(((x - xm) * (y - ym)).sum() / sxx)
    a = ym - b * xm
    resid = y - (a + b * x)
    s2 = float((resid ** 2).sum() / (n - 2))
    se = math.sqrt(s2 / sxx)
    sst = float(((y - ym) ** 2).sum())
    return {"beta": b, "se": se, "t": b / se if se else None, "n": n, "r2": 1 - float((resid ** 2).sum()) / sst if sst else None,
            "moving_weeks": int((np.abs(x) >= 0.05).sum())}


def words(b: dict[str, Any] | None, market: dict[str, Any] | None) -> str:
    if not b:
        return "not enough weekly prices"
    if b["t"] is None or abs(b["t"]) < 2:
        return "no clear link with rates"
    pct = b["beta"] * 100
    side = "fell" if pct < 0 else "rose"
    txt = f"{side} about {abs(pct):.1f}% per 1 pp rise in T-bill yields"
    if market and market.get("beta") is not None:
        rel = (b["beta"] - market["beta"]) * 100
        if abs(rel) >= 1:
            txt += f" ({'more' if rel < 0 else 'less'} hurt than the ASPI)" if pct < 0 else f" (vs the ASPI {market['beta'] * 100:+.1f}%)"
    return txt


# ---------------------------------------------------------------- data
def universe(s: Session) -> dict[str, str]:
    """symbol -> why it is included (yours / bank / finance)."""
    out: dict[str, str] = {}
    for sym in s.scalars(select(WatchlistItem.symbol).distinct()):
        out[sym] = "yours"
    for sym in s.scalars(select(Position.symbol).where(Position.closed.is_(False)).distinct()):
        out[sym] = "yours"
    for m in s.scalars(select(ListedMeta).where(ListedMeta.industry.in_(BANKS + FINANCE))):
        out.setdefault(m.symbol, "bank" if m.industry in BANKS else "finance")
    return out


def prices(s: Session, sym: str, since: date) -> pd.Series | None:
    """Adjusted closes when the app tracks the stock, else the CSE's raw daily closes (splits filtered by MAX_WEEKLY)."""
    if s.scalar(select(PriceDaily.id).where(PriceDaily.symbol == sym).limit(1)) is not None:
        from .quant.series import cse_stock
        b = cse_stock(s, sym)
        if b is not None and len(b.price):
            p = b.price[b.price.index >= pd.Timestamp(since - timedelta(days=14))]
            if len(p) > 50:
                return p
    rows = s.execute(select(MarketClose.date, MarketClose.close).where(MarketClose.symbol == sym, MarketClose.date >= since - timedelta(days=14),
                                                                      MarketClose.close.is_not(None)).order_by(MarketClose.date)).all()
    if len(rows) < 50:
        return None
    return pd.Series({pd.Timestamp(d): float(c) for d, c in rows})


def _decisions(s: Session) -> list[tuple[date, str]]:
    out = []
    for e in s.scalars(select(RateEvent).where(RateEvent.kind == "decision", RateEvent.actual.is_not(None)).order_by(RateEvent.date)):
        if e.previous is not None and abs(e.actual - e.previous) > 1e-9:
            out.append((e.date, "hike" if e.actual > e.previous else "cut"))
    return out


def after_decisions(px: pd.Series, events: list[tuple[date, str]], h: int = 20) -> dict[str, Any]:
    """Median change from the close before each decision to `h` sessions on. Skipped where the price history has a gap
    around the decision (the close before it more than 10 days earlier, or the h sessions spread over 2.5x as many
    calendar days), and any change beyond ±150% (a split or bad close in the raw prices)."""
    px = px.dropna().sort_index()
    idx = pd.DatetimeIndex(px.index)
    got: dict[str, list[float]] = {"hike": [], "cut": []}
    for d, kind in events:
        ts = pd.Timestamp(d)
        i = int(idx.searchsorted(ts))
        if i == 0 or i + h - 1 >= len(px):
            continue
        if (ts - idx[i - 1]).days > 10 or (idx[i + h - 1] - ts).days > h * 2.5:
            continue
        r = float(px.iloc[i + h - 1]) / float(px.iloc[i - 1]) - 1
        if abs(r) <= 1.5:
            got[kind].append(r)
    return {k: {"n": len(v), "median": statistics.median(v) if v else None} for k, v in got.items()}


def run() -> dict[str, Any]:
    from .quant.rates import TBILL
    since = date.today() - timedelta(days=int(365 * years()))
    from . import lk_rates as L
    with SessionLocal() as s:
        rate = pd.Series({pd.Timestamp(d): v for d, v in L.series(s, TBILL, since - timedelta(days=14))})
        if len(rate) < 20:
            return {"error": "the 3-month T-bill history is too short"}
        dy = rate_changes(rate)
        aspi = pd.Series({pd.Timestamp(d): v for d, v in s.execute(select(MarketDaily.date, MarketDaily.aspi)
                                                                      .where(MarketDaily.date >= since - timedelta(days=14), MarketDaily.aspi.is_not(None)))})
        market = beta(weekly(aspi).pct_change(), dy) if len(aspi) else None
        events = [e for e in _decisions(s) if e[0] >= date(2012, 1, 1)]
        why = universe(s)
        meta = {m.symbol: m for m in s.scalars(select(ListedMeta).where(ListedMeta.symbol.in_(list(why))))}
        de = dict(s.execute(select(EarningsCompany.symbol, EarningsCompany.debt_to_equity).where(EarningsCompany.symbol.in_(list(why)))).all())
        rows = []
        for sym, reason in why.items():
            full = prices(s, sym, date(2012, 1, 1))
            if full is None:
                continue
            px = full[full.index >= pd.Timestamp(since - timedelta(days=14))]
            b = beta(weekly(px).pct_change(), dy) if len(px) > 50 else None
            m = meta.get(sym)
            rows.append({"symbol": sym, "why": reason, "name": m.name if m else None, "sector": m.sector if m else None,
                         "industry": m.industry if m else None, "debt_to_equity": de.get(sym),
                         "beta": b["beta"] if b else None, "se": b["se"] if b else None, "t": b["t"] if b else None, "n": b["n"] if b else 0,
                         "r2": b["r2"] if b else None, "clear": bool(b and b["t"] is not None and abs(b["t"]) >= 2),
                         "after": after_decisions(full, events), "words": words(b, market)})
    rows.sort(key=lambda r: (not r["clear"], r["beta"] if r["beta"] is not None else 9))
    out = {"run_at": datetime.utcnow().isoformat(timespec="seconds") + "Z", "since": str(since), "rate": "3-month T-bill yield (weekly)",
           "market": {**market, "words": words(market, None)} if market else None, "rows": rows,
           "decisions": {"hike": sum(k == "hike" for _, k in events), "cut": sum(k == "cut" for _, k in events)}}
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(out, default=str))
    _cache["v"] = out
    return out


_cache: dict[str, Any] = {}


def saved() -> dict[str, Any] | None:
    if "v" in _cache:
        return _cache["v"]
    try:
        _cache["v"] = json.loads(PATH.read_text())
    except (OSError, ValueError):
        _cache["v"] = None
    return _cache["v"]


def for_symbol(sym: str) -> dict[str, Any] | None:
    st = saved()
    row = next((r for r in (st or {}).get("rows") or [] if r["symbol"] == sym), None)
    return None if row is None else {**row, "market": (st or {}).get("market"), "since": (st or {}).get("since"), "rate": (st or {}).get("rate")}
