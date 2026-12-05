"""The level book: for each watched stock, every level that can break next session, with direction, scenario and why.

Built each evening from daily bars (adjusted), with the same detectors the engines use:
- chart patterns still forming (flags, triangles, wedges, rectangle, doubles, head & shoulders, cup & handle, channels):
  the breakout line, and the invalidation line (the pattern failing);
- SMC structure: the last unbroken swing high and low, daily and weekly. Breaking one with the trend is a BoS, against it
  a CHoCH (a change of character);
- support / resistance zones (the nearest two each side), the 52-week high and low, and trendlines (projected one bar on).
Levels of the same direction within a quarter ATR of each other are merged (a confluence: "bull-flag line + resistance").
Each level has a stable id (scenario, kind, direction, anchor date), so the same level is never announced twice.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import BreakoutBar, LevelBook, PriceIntraday, SessionLocal
from . import cfg

log = logging.getLogger(__name__)

SESSION_MIN = 300                    # the CSE trades 09:30-14:30
SLOT = 5                             # the time-of-day profile is kept in 5-minute steps (61 points: 09:30 ... 14:30)
RANK = {"pattern": 0, "smc": 1, "trendline": 2, "level": 3}


def _id(symbol: str, scenario: str, kind: str, direction: str, anchor: str) -> str:
    return "L" + hashlib.md5(f"{symbol}|{scenario}|{kind}|{direction}|{anchor}".encode()).hexdigest()[:12]


def _lv(symbol: str, scenario: str, kind: str, name: str, direction: str, price: float, anchor: str, tf: str = "1D", **extra: Any) -> dict[str, Any]:
    return {"id": _id(symbol, scenario, kind, direction, f"{tf}:{anchor}"), "scenario": scenario, "kind": kind, "name": name,
            "dir": direction, "price": round(float(price), 4), "tf": tf, "anchor": anchor, **extra}


def active_swings(c: np.ndarray, h: np.ndarray, l: np.ndarray, sw: list[dict], disp: np.ndarray | None = None) -> tuple[dict | None, dict | None, int]:
    """The swing high and low still unbroken at the last bar, and the trend (+1 / -1 / 0): the smc.structure walk (a close
    beyond a swing breaks it; with disp, only a displacement candle's close does)."""
    from ..analysis.smc import structure
    st = structure(c, h, l, sw, disp)
    return st["hi"], st["lo"], st["trend"]


def bos_style() -> str:
    """Which BoS definition the watcher uses: "tjr" (colour-flip swings + a displacement close, the default) or "fractal"
    (k bars each side, any close; the SMC engine's own rule)."""
    st = str(cfg().get("bos_style", "tjr")).lower()
    return st if st in ("tjr", "tjr_close", "fractal") else "tjr"


def _smc_levels(symbol: str, df: pd.DataFrame, tf: str, k: int, style: str | None = None) -> list[dict[str, Any]]:
    from ..analysis.smc import displacement, frame_bodies, swings, swings_tjr
    style = style or bos_style()
    if len(df) < 4 * k + 5:
        return []
    h, l, c = (df[x].to_numpy(float) for x in ("high", "low", "close"))
    disp = None
    if style == "fractal":
        sw = swings(h, l, k)
    else:
        body = frame_bodies(df)
        sw = swings_tjr(h, l, np.sign(np.nan_to_num(body)))
        if style == "tjr":
            disp = displacement(body, h, l, float(cfg().get("displacement", 0.5)))
    hi, lo, trend = active_swings(c, h, l, sw, disp)
    label = "weekly" if tf == "1W" else "daily"
    out = []
    dates = [d.date() if hasattr(d, "date") else d for d in df.index]
    extra = {"trend": trend, "style": style}
    if hi:
        kind = "choch" if trend == -1 else "bos"
        out.append(_lv(symbol, "smc", kind, f"{label} swing high {hi['price']:.2f} ({'CHoCH: would end the downtrend' if kind == 'choch' else 'BoS: continues the uptrend' if trend == 1 else 'break of structure'})",
                       "up", hi["price"], str(dates[hi["idx"]]), tf, **extra))
    if lo:
        kind = "choch" if trend == 1 else "bos"
        out.append(_lv(symbol, "smc", kind, f"{label} swing low {lo['price']:.2f} ({'CHoCH: would end the uptrend' if kind == 'choch' else 'BoS: continues the downtrend' if trend == -1 else 'break of structure'})",
                       "down", lo["price"], str(dates[lo["idx"]]), tf, **extra))
    return out


def levels_for_frame(symbol: str, raw: pd.DataFrame) -> dict[str, Any] | None:
    """The book for one stock from its daily bars (open/high/low/close/volume, DatetimeIndex), or None if too short."""
    from ..analysis import indicators
    from ..analysis.chart_patterns import detect_chart_patterns
    from ..analysis.levels import sr_zones, volume_profile
    from ..analysis.model import pattern_catalog
    from ..analysis.pivots import zigzag
    from ..analysis.structure import trendlines
    from ..strategy.smc import _cfg as smc_cfg
    raw = raw.dropna(subset=["close"])
    if len(raw) < 60:
        return None
    df = indicators.add_all(raw.tail(800))
    atr = float(df["atr"].iloc[-1])
    close = float(df["close"].iloc[-1])
    if not np.isfinite(atr) or atr <= 0 or close <= 0:
        return None
    vol20 = float(df["volume"].tail(20).mean())
    piv = zigzag(df, df["atr"], k=1.5)
    cat = pattern_catalog()
    out: list[dict[str, Any]] = []
    # chart patterns still forming
    for p in detect_chart_patterns(df, piv):
        if p.status != "forming" or "breakout" not in p.levels:
            continue
        name = cat.get(p.type, {}).get("name", p.type.replace("_", " "))
        bo, inv, tgt = p.levels.get("breakout"), p.levels.get("invalidation"), p.levels.get("target")
        slope = p.levels.get("slope_per_bar") or 0.0
        if p.direction == "neutral" and inv is not None:     # symmetric triangle / rectangle: either side
            up, dn = max(bo, inv), min(bo, inv)
            h = up - dn
            out.append(_lv(symbol, "pattern", p.type, f"{name} upper line", "up", up + slope, p.start, target=up + h, invalidation=dn))
            out.append(_lv(symbol, "pattern", p.type, f"{name} lower line", "down", dn + slope, p.start, target=dn - h, invalidation=up))
            continue
        d = "up" if p.direction == "bullish" else "down"
        out.append(_lv(symbol, "pattern", p.type, f"{name} {'breakout' if d == 'up' else 'breakdown'} line", d, bo + slope, p.start,
                       target=tgt, invalidation=inv))
        if inv is not None:
            out.append(_lv(symbol, "pattern", p.type + "_fail", f"{name} invalidation line (the pattern fails beyond it)", "down" if d == "up" else "up",
                           inv + slope, p.start, failure=True))
    # SMC structure, daily and weekly
    k = int(smc_cfg()["swing_len"])
    out += _smc_levels(symbol, df, "1D", k)              # bos_style decides the swings (tjr: colour flips) and the break rule
    wk = raw.resample("W-FRI").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna(subset=["close"])
    out += _smc_levels(symbol, wk, "1W", 2)
    # support / resistance: the nearest two zones each side
    zones = sr_zones(df, piv, atr, volume_profile(df, lookback=min(120, len(df))))
    above = sorted([z for z in zones if z["low"] > close], key=lambda z: z["low"])[:2]
    below = sorted([z for z in zones if z["high"] < close], key=lambda z: -z["high"])[:2]
    for z in above:
        out.append(_lv(symbol, "level", "resistance", f"resistance {z['low']:.2f}-{z['high']:.2f} ({z['touches']} touches)", "up", z["high"], z["first_touch"]))
    for z in below:
        out.append(_lv(symbol, "level", "support", f"support {z['low']:.2f}-{z['high']:.2f} ({z['touches']} touches)", "down", z["low"], z["first_touch"]))
    # 52-week high / low
    yr = df.tail(250)
    hi52, lo52 = float(yr["high"].max()), float(yr["low"].min())
    out.append(_lv(symbol, "level", "high_52w", f"52-week high {hi52:.2f}", "up", hi52, "52w"))
    out.append(_lv(symbol, "level", "low_52w", f"52-week low {lo52:.2f}", "down", lo52, "52w"))
    # trendlines still unbroken, projected to the next session
    for t in trendlines(df, piv):
        if t.status != "forming":
            continue
        now = t.levels.get("level")
        if now is None:
            continue
        nxt = now + float(t.levels.get("slope_per_bar") or 0)
        if t.type == "trendline_resistance":
            out.append(_lv(symbol, "trendline", "trendline_resistance", f"falling trendline {nxt:.2f}", "up", nxt, t.start))
        else:
            out.append(_lv(symbol, "trendline", "trendline_support", f"rising trendline {nxt:.2f}", "down", nxt, t.start))
    # keep only levels near enough to matter, on the right side of the close
    c = cfg()
    reach = max(close * c["range_pct"] / 100, c["range_atr"] * atr)
    out = [x for x in out if abs(x["price"] - close) <= reach and ((x["dir"] == "up" and x["price"] > close - 0.05 * atr)
                                                                    or (x["dir"] == "down" and x["price"] < close + 0.05 * atr))]
    return {"close": close, "atr": atr, "avg_vol": vol20, "date": df.index[-1].date(), "levels": merge(out, atr)}


def merge(levels: list[dict[str, Any]], atr: float) -> list[dict[str, Any]]:
    """Same-direction levels within a quarter ATR: one level, named after all of them (the strongest kind leads)."""
    levels = sorted(levels, key=lambda x: (x["dir"], x["price"]))
    out: list[dict[str, Any]] = []
    for x in levels:
        if out and out[-1]["dir"] == x["dir"] and abs(out[-1]["price"] - x["price"]) <= 0.25 * atr:
            m = out[-1]
            lead, other = (m, x) if RANK[m["scenario"]] <= RANK[x["scenario"]] else (x, m)
            merged = {**lead, "price": lead["price"], "also": list(dict.fromkeys(m.get("also", []) + [other["name"]] + other.get("also", []))),
                      "ids": list(dict.fromkeys(m.get("ids", [m["id"]]) + x.get("ids", [x["id"]])))}
            for key in ("target", "invalidation"):
                if merged.get(key) is None and other.get(key) is not None:
                    merged[key] = other[key]
            out[-1] = merged
        else:
            out.append({**x, "ids": x.get("ids", [x["id"]])})
    return out


# ---------------------------------------------------------------- volume by time of day
def _default_profile() -> list[float]:
    """When no intraday history exists: a CSE-like day, busier at the open and towards the close."""
    t = np.linspace(0, 1, SESSION_MIN // SLOT + 1)
    cum = 0.55 * t + 0.25 * (1 - (1 - t) ** 3) + 0.2 * t ** 3
    return [round(float(x / cum[-1]), 4) for x in cum]


def profile_from_bars(rows: list[tuple[datetime, float]]) -> list[float] | None:
    """Cumulative share of each day's volume by 5-minute slot from 09:30, averaged over the days (at least 5)."""
    by_day: dict[date, np.ndarray] = {}
    n = SESSION_MIN // SLOT + 1
    for ts, v in rows:
        m = (ts.hour * 60 + ts.minute) - (9 * 60 + 30)
        if m < 0 or m > SESSION_MIN or not v:
            continue
        arr = by_day.setdefault(ts.date(), np.zeros(n))
        arr[min(n - 1, m // SLOT + 1)] += v          # a bar's volume counts once it is done
    days = [a for a in by_day.values() if a.sum() > 0]
    if len(days) < 5:
        return None
    cum = np.mean([np.cumsum(a) / a.sum() for a in days], axis=0)
    cum[-1] = 1.0
    return [round(float(x), 4) for x in np.maximum.accumulate(cum)]


def intraday_profile(s: Session, symbol: str, days: int = 30) -> list[float] | None:
    since = datetime.utcnow() - timedelta(days=days)
    rows = s.execute(select(PriceIntraday.ts, PriceIntraday.volume).where(PriceIntraday.symbol == symbol, PriceIntraday.interval.in_(("1m", "5m")),
                                                                      PriceIntraday.ts >= since)).all()
    return profile_from_bars([(r[0], r[1]) for r in rows])


def expected_share(profile: list[float] | None, minutes: float) -> float:
    """Share of a normal day's volume done after `minutes` of the session."""
    prof = profile or _default_profile()
    x = max(0.0, min(SESSION_MIN, minutes)) / SLOT
    i = int(x)
    if i >= len(prof) - 1:
        return 1.0
    return prof[i] + (prof[i + 1] - prof[i]) * (x - i)


# ---------------------------------------------------------------- which stocks, and their bars
def watched(s: Session) -> dict[str, str]:
    """symbol -> source: 'yours' (any account's lists and holdings), 'liquid' (tonight's screener ranking)."""
    from .. import ingest, screener
    out = {sym: "yours" for sym in ingest.watchlist_symbols(s)}
    run = screener.latest()
    for r in (run or {}).get("rows", []):
        out.setdefault(r["symbol"], "liquid")
    return out


def _untracked_bars(s: Session, symbol: str, last_day: date) -> pd.DataFrame:
    """TradingView daily bars for a stock nobody tracks (the CSE closing data has no highs and lows): fetched once
    (about 3 years), then topped up each evening."""
    from ..tv_client import fetch_bars
    have = s.scalar(select(BreakoutBar.date).where(BreakoutBar.symbol == symbol).order_by(BreakoutBar.date.desc()).limit(1))
    if have is None or have < last_day:
        n = 800 if have is None else max(10, (last_day - have).days + 5)
        got = {b["ts"].date(): b for b in fetch_bars(symbol, "1D", n)}
        existing = {r.date: r for r in s.scalars(select(BreakoutBar).where(BreakoutBar.symbol == symbol, BreakoutBar.date.in_(list(got))))}
        for d, b in got.items():
            row = existing.get(d) or BreakoutBar(symbol=symbol, date=d)
            row.open, row.high, row.low, row.close, row.volume = b["open"], b["high"], b["low"], b["close"], b["volume"]
            s.add(row)
        s.flush()
    rows = s.execute(select(BreakoutBar.date, BreakoutBar.open, BreakoutBar.high, BreakoutBar.low, BreakoutBar.close, BreakoutBar.volume)
                     .where(BreakoutBar.symbol == symbol).order_by(BreakoutBar.date)).all()
    df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"])
    return df.set_index(pd.to_datetime(df["date"])).drop(columns="date") if len(df) else df


def frame_for(s: Session, symbol: str, source: str, last_day: date) -> pd.DataFrame:
    if source == "glb":
        from ..globalstocks import frame
        df = frame(s, symbol)
        return df[["open", "high", "low", "close", "volume"]] if len(df) else df
    if source == "yours":
        from ..engine import load_adjusted
        adj, _ = load_adjusted(s, symbol)
        if len(adj):
            return adj[[c for c in ("open", "high", "low", "close", "volume", "open_estimated") if c in adj]]
    return _untracked_bars(s, symbol, last_day)


def build(symbols: dict[str, str] | None = None, glb: bool = True) -> dict[str, Any]:
    """Rebuild the book (each evening after the analysis; GLB after the US close). One stock's trouble never stops the rest."""
    from ..jobs import last_trading_day
    out = {"stocks": 0, "levels": 0, "failed": 0}
    last_day = last_trading_day()
    with SessionLocal() as s:
        todo = dict(symbols) if symbols is not None else watched(s)
        if glb and symbols is None:
            from ..db import GlobalStock
            for g in s.scalars(select(GlobalStock)):
                todo[g.symbol] = "glb"
    market_prof = None
    for sym, src in todo.items():
        try:
            with SessionLocal.begin() as s:
                df = frame_for(s, sym, src, last_day)
                if df is None or len(df) < 60:
                    continue
                book = levels_for_frame(sym, df)
                if book is None:
                    continue
                prof = None
                if src != "glb":
                    prof = intraday_profile(s, sym)
                    if prof is None:
                        if market_prof is None:
                            rows = s.execute(select(PriceIntraday.ts, PriceIntraday.volume).where(
                                PriceIntraday.interval.in_(("1m", "5m")), PriceIntraday.ts >= datetime.utcnow() - timedelta(days=20))).all()
                            market_prof = profile_from_bars([(r[0], r[1]) for r in rows]) or _default_profile()
                        prof = market_prof
                row = s.get(LevelBook, sym) or LevelBook(symbol=sym)
                row.market, row.date, row.close, row.atr, row.avg_vol = ("glb" if src == "glb" else "cse"), book["date"], book["close"], book["atr"], book["avg_vol"]
                row.source, row.levels, row.profile, row.updated_at = src, book["levels"], prof, datetime.utcnow()
                s.add(row)
                out["stocks"] += 1
                out["levels"] += len(book["levels"])
        except Exception as exc:                    # noqa: BLE001
            out["failed"] += 1
            log.warning("level book %s failed: %s", sym, exc)
    return out
