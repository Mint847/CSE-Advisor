"""Measured links between every listed CSE stock and the market-wide factors (28 Nov 2026, event layer phase E2).

For each stock with enough weekly closes over the last few years (settings rates.signals.sensitivity_years, 6 by default):
- a weekly beta to each factor (one factor at a time, least squares, with t and n; `clear` when |t| >= 2):
  rates (the 3-month T-bill yield, % move per +1 pp), fx (USD/LKR, % move per +1% in the dollar), oil (Brent),
  ndx (Nasdaq-100), nifty (India's Nifty 50), each % move per +1% in the factor;
- its own next-session move against the ASPI after each kind of world shock (a US fall of 2% or more in a day, a Brent
  week of ±8%, a USD/LKR week of ±1.5%): median, mean, t and n; `clear` when n >= 8 and |t| >= 2;
- the median 20-session change after past policy-rate hikes and cuts (rates_sensitivity.after_decisions).

The event layer (event_routes.py) uses these to decide which market-wide events go on which stock's chart and which
way they tend to push it. One run a night (jobs.py); saved to studies/factor_links.json. A record of the past: no engine
or BUY rule uses it.
"""
from __future__ import annotations

import json
import logging
import math
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from .config import DATA_DIR
from .db import ListedMeta, MacroDaily, MarketClose, MarketDaily, SessionLocal
from .rates_sensitivity import _decisions, after_decisions, beta, weekly, years

log = logging.getLogger(__name__)
PATH = DATA_DIR / "studies" / "factor_links.json"
FACTORS = {
    "rates": {"label": "3-month T-bill yield", "per": "per 1 pp rise in T-bill yields", "kind": "level"},
    "fx": {"label": "USD/LKR", "per": "per 1% rise in the dollar against the rupee", "kind": "pct", "code": "usdlkr"},
    "oil": {"label": "Brent crude", "per": "per 1% rise in Brent crude", "kind": "pct", "code": "brent"},
    "ndx": {"label": "Nasdaq-100", "per": "per 1% move in the Nasdaq-100", "kind": "pct", "code": "ndx"},
    "nifty": {"label": "Nifty 50", "per": "per 1% move in India's Nifty 50", "kind": "pct", "code": "nifty"},
}
SHOCKS = {
    "us_down": {"label": "US market fell 2% or more", "letter": "W"},
    "oil_up": {"label": "Brent up 8% or more in a week", "letter": "W"},
    "oil_down": {"label": "Brent down 8% or more in a week", "letter": "W"},
    "rupee_weak": {"label": "rupee weakened 1.5% or more in a week (USD/LKR up)", "letter": "$"},
    "rupee_strong": {"label": "rupee strengthened 1.5% or more in a week", "letter": "$"},
}
MIN_SHOCKS = 12
CLEAR_T = 2.5          # |t| for a link to count: ~277 stocks x 5 factors are tested, so |t| >= 2 would let about 1 in 20
                       # through by chance alone (often half of the "links"); at 2.5 about 1 in 80. The expected number of
                       # chance links per factor is saved with the results ("chance") and shown beside them.


def _series(s, code: str, since: date) -> pd.Series:
    rows = s.execute(select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == code, MacroDaily.date >= since)
                     .order_by(MacroDaily.date)).all()
    return pd.Series({pd.Timestamp(d): float(v) for d, v in rows}).sort_index() if rows else pd.Series(dtype=float)


def shock_events(s, since: date) -> dict[str, list[tuple[date, float]]]:
    """Each kind of world shock as (date, move): dated in the series' own market (a US fall on its US date, a weekly move
    on the Friday that ends the week); the move is the day's (or week's) change, the larger fall of the Nasdaq-100 and
    the S&P 500 for the US."""
    out: dict[str, list[tuple[date, float]]] = {k: [] for k in SHOCKS}
    us = pd.concat([_series(s, "ndx", since).pct_change().rename("ndx"), _series(s, "spx", since).pct_change().rename("spx")], axis=1)
    if not us.empty:
        out["us_down"] = [(d.date(), float(min(r.dropna()))) for d, r in us.iterrows() if len(r.dropna()) and min(r.dropna()) <= -0.02]
    for code, up, down, th in (("brent", "oil_up", "oil_down", 0.08), ("usdlkr", "rupee_weak", "rupee_strong", 0.015)):
        w = weekly(_series(s, code, since)).pct_change().dropna()
        out[up] = [(d.date(), float(r)) for d, r in w.items() if r >= th]
        out[down] = [(d.date(), float(r)) for d, r in w.items() if r <= -th]
    return out


def shock_dates(s, since: date) -> dict[str, list[date]]:
    return {k: [d for d, _ in v] for k, v in shock_events(s, since).items()}


def next_session_excess(px: pd.Series, aspi: pd.Series, dates: list[date]) -> list[float]:
    """The stock's move against the ASPI on the first CSE session after each date (world markets close after Colombo)."""
    idx = pd.DatetimeIndex(px.index)
    a = aspi.reindex(idx).ffill()
    out = []
    for d in dates:
        i = int(idx.searchsorted(pd.Timestamp(d), side="right"))
        if i < 1 or i >= len(px) or (idx[i] - pd.Timestamp(d)).days > 5:
            continue
        r = float(px.iloc[i]) / float(px.iloc[i - 1]) - 1
        ra = float(a.iloc[i]) / float(a.iloc[i - 1]) - 1 if pd.notna(a.iloc[i]) and pd.notna(a.iloc[i - 1]) and a.iloc[i - 1] else None
        if ra is not None and abs(r) <= 0.5:
            out.append(r - ra)
    return out


def summarise(xs: list[float]) -> dict[str, Any]:
    n = len(xs)
    if n < 2:
        return {"n": n, "median": None, "mean": None, "t": None, "clear": False}
    mean = float(np.mean(xs))
    sd = float(np.std(xs, ddof=1))
    t = mean / (sd / math.sqrt(n)) if sd else None
    return {"n": n, "median": float(statistics.median(xs)), "mean": mean, "t": t, "clear": bool(n >= MIN_SHOCKS and t is not None and abs(t) >= CLEAR_T)}


def factor_words(key: str, b: dict[str, Any] | None) -> str:
    if not b:
        return "not enough weekly prices"
    if b.get("t") is None or abs(b["t"]) < CLEAR_T:
        return f"no clear link with the {FACTORS[key]['label']}"
    pct = b["beta"] * (100 if FACTORS[key]["kind"] == "level" else 1)
    return f"{'rose' if pct > 0 else 'fell'} about {abs(pct):.2f}% {FACTORS[key]['per']} (t {b['t']:.1f}, {b['n']} weeks)"


def run(today: date | None = None) -> dict[str, Any]:
    from .quant.rates import TBILL
    today = today or date.today()
    since = today - timedelta(days=int(365 * years()))
    with SessionLocal() as s:
        drivers: dict[str, pd.Series] = {"rates": weekly(_series(s, TBILL, since - timedelta(days=14))).diff()}
        for k, f in FACTORS.items():
            if f.get("code"):
                drivers[k] = weekly(_series(s, f["code"], since - timedelta(days=14))).pct_change()
        aspi = pd.Series({pd.Timestamp(d): float(v) for d, v in s.execute(select(MarketDaily.date, MarketDaily.aspi)
                                                                          .where(MarketDaily.date >= since - timedelta(days=14), MarketDaily.aspi.is_not(None)))}).sort_index()
        shocks = shock_dates(s, since)
        events = _decisions(s)
        meta = {m.symbol: m for m in s.scalars(select(ListedMeta))}
        rows = s.execute(select(MarketClose.symbol, MarketClose.date, MarketClose.close)
                         .where(MarketClose.date >= since - timedelta(days=14), MarketClose.close > 0).order_by(MarketClose.symbol, MarketClose.date)).all()
    by: dict[str, dict[pd.Timestamp, float]] = defaultdict(dict)
    for sym, d, c in rows:
        by[sym][pd.Timestamp(d)] = float(c)
    market = {k: beta(weekly(aspi).pct_change(), dy) for k, dy in drivers.items()} if len(aspi) else {}
    out_rows: dict[str, Any] = {}
    for sym, pts in by.items():
        px = pd.Series(pts).sort_index()
        if len(px) < 60:
            continue
        wr = weekly(px).pct_change()
        fs = {}
        for k, dy in drivers.items():
            b = beta(wr, dy)
            fs[k] = None if b is None else {"beta": b["beta"], "t": b["t"], "n": b["n"], "clear": bool(b["t"] is not None and abs(b["t"]) >= CLEAR_T),
                                            "words": factor_words(k, b)}
        sh = {k: summarise(next_session_excess(px, aspi, ds)) for k, ds in shocks.items()}
        m = meta.get(sym)
        out_rows[sym] = {"industry": m.industry if m else None, "sector": m.sector if m else None, "factors": fs, "shocks": sh,
                         "after": after_decisions(px, events)}
    out = {"run_at": datetime.utcnow().isoformat(timespec="seconds") + "Z", "since": str(since), "factors": FACTORS, "shock_kinds": SHOCKS,
           "market": {k: (None if b is None else {"beta": b["beta"], "t": b["t"], "n": b["n"]}) for k, b in market.items()},
           "shock_counts": {k: len(v) for k, v in shocks.items()}, "rows": out_rows, "clear_t": CLEAR_T}
    p_chance = math.erfc(CLEAR_T / math.sqrt(2))                    # two-sided normal tail beyond CLEAR_T
    out["links"] = {k: {"clear": sum(1 for r in out_rows.values() if (r["factors"].get(k) or {}).get("clear")),
                        "tested": sum(1 for r in out_rows.values() if r["factors"].get(k)),
                        "chance": round(p_chance * sum(1 for r in out_rows.values() if r["factors"].get(k)), 1)} for k in FACTORS}
    out["links"].update({k: {"clear": sum(1 for r in out_rows.values() if r["shocks"][k]["clear"]),
                             "tested": sum(1 for r in out_rows.values() if r["shocks"][k]["n"] >= MIN_SHOCKS),
                             "chance": round(p_chance * sum(1 for r in out_rows.values() if r["shocks"][k]["n"] >= MIN_SHOCKS), 1)} for k in SHOCKS})
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(out, default=str))
    _cache["v"] = out
    log.info("factor links: %d stocks", len(out_rows))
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
    return ((saved() or {}).get("rows") or {}).get(sym)
