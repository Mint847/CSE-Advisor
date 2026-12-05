"""Does a break with a volume spike lead anywhere on the CSE? (QLAB > Breakouts)

Every daily close that breaks structure (SMC: the last swing high / low, BoS with the trend, CHoCH against it) or makes
a new 52-week high / low, for the stocks the app has daily bars for (tracked, plus the liquid ones the watcher follows),
since 2013. Each break's volume is its day's volume / the 20 sessions before. The return is from that close, 5 and 20
sessions on, in the break's direction, minus the ASPI over the same days; a round trip's costs are taken off for "net".
Groups: scenario x volume (under 1x, 1-2x, 2x and over); t is clustered by date; the last three years are held out.
The live alerts' own track record (breakout_events) is shown beside it. Measurement only.

Three BoS definitions are measured side by side (30 Nov 2026): "fractal" (the SMC engine's: a swing is a high above the
3 bars each side, any close beyond breaks), "tjr_close" (TJR's swings: where the candles turn colour; any close beyond)
and "tjr" (TJR's swings, and only a displacement candle, body at least half its range, can break). The main table uses
the definition the watcher is set to (breakouts.bos_style).
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from ..config import DATA_DIR
from ..db import BreakoutBar, BreakoutEvent, MarketDaily, SessionLocal

log = logging.getLogger(__name__)
PATH = DATA_DIR / "studies" / "breakout_study.json"
ROUND_TRIP = 2 * (0.0112 + 0.002)
HELD_OUT_YEARS = 3
MIN_N = 30
STYLES = ("fractal", "tjr_close", "tjr")
STYLE_NAME = {"fractal": "App's original (3 bars each side, any close)", "tjr_close": "TJR swings, any close",
              "tjr": "TJR swings + displacement close (TJR's full rule)"}
state: dict[str, Any] = {"running": False, "error": None}
_lock = threading.Lock()
_saved: dict[str, Any] = {}


def _vbucket(rv: float) -> str:
    return "2x and over" if rv >= 2 else "1-2x" if rv >= 1 else "under 1x"


def events_for(sym: str, df: pd.DataFrame, aspi: pd.Series, styles: tuple[str, ...] = STYLES) -> list[dict[str, Any]]:
    """The breaks in one stock's daily bars (open, high, low, close, volume[, open_estimated]): SMC events under each BoS
    definition (tagged with "style"), plus new 52-week highs / lows (style None)."""
    from ..analysis.smc import structure_style
    if len(df) < 300:
        return []
    h, l, c, v = (df[x].to_numpy(float) for x in ("high", "low", "close", "volume"))
    o = df["open"].to_numpy(float) if "open" in df else np.full(len(c), np.nan)
    est = df["open_estimated"].fillna(False).astype(bool).to_numpy() if "open_estimated" in df else None
    dates = df.index
    avg = pd.Series(v).rolling(20, min_periods=10).mean().shift().to_numpy()
    out = []

    def add(j: int, scen: str, kind: str, d: int, style: str | None = None) -> None:
        if j + 20 >= len(c) or not np.isfinite(avg[j]) or avg[j] <= 0 or c[j] <= 0:
            return
        rv = v[j] / avg[j]
        a0 = aspi.asof(dates[j]) if len(aspi) else np.nan
        row = {"symbol": sym, "date": dates[j].date(), "scenario": scen, "kind": kind, "dir": "up" if d > 0 else "down", "rvol": rv,
               "vol": _vbucket(rv), "style": style}
        for hz in (5, 20):
            r = c[j + hz] / c[j] - 1
            a1 = aspi.asof(dates[j + hz]) if len(aspi) else np.nan
            if np.isfinite(a0) and np.isfinite(a1) and a0 > 0:
                r -= a1 / a0 - 1
            row[f"x{hz}"] = d * r
        out.append(row)

    for style in styles:
        for e in structure_style(o, h, l, c, style, k=3, est=est)["events"]:
            add(e["idx"], "smc", e["kind"], 1 if e["dir"] == "up" else -1, style)
    hi = pd.Series(h).rolling(250, min_periods=200).max().shift().to_numpy()
    lo = pd.Series(l).rolling(250, min_periods=200).min().shift().to_numpy()
    last_hi = last_lo = -99
    for j in range(250, len(c)):
        if np.isfinite(hi[j]) and c[j] > hi[j] and j - last_hi > 20:
            add(j, "52w", "high_52w", 1)
            last_hi = j
        if np.isfinite(lo[j]) and c[j] < lo[j] and j - last_lo > 20:
            add(j, "52w", "low_52w", -1)
            last_lo = j
    return [x for x in out if x["date"] >= date(2013, 1, 1)]


def _stats(df: pd.DataFrame, hz: int, cut: date) -> dict[str, Any]:
    from ..quant.stats_tests import clustered_t
    x = df[f"x{hz}"].dropna()
    if len(x) < MIN_N:
        return {"n": int(len(x))}
    t = clustered_t(x, df.loc[x.index, "date"].astype(str))
    early, late = x[df.loc[x.index, "date"] < cut], x[df.loc[x.index, "date"] >= cut]
    return {"n": int(len(x)), "mean": float(x.mean()), "net": float(x.mean() - ROUND_TRIP), "hit": float((x > 0).mean()),
            "t": None if not np.isfinite(t) else round(float(t), 2), "early": float(early.mean()) if len(early) else None,
            "held_out": float(late.mean()) if len(late) else None, "n_held_out": int(len(late))}


def compare_styles(ev: pd.DataFrame, cut: date) -> list[dict[str, Any]]:
    """Each BoS definition's breaks (BoS and CHoCH, up and down), on any volume and on 2x+: n, breaks per stock-year,
    and the 20-session result."""
    out = []
    smc = ev[ev["scenario"] == "smc"]
    if smc.empty or "style" not in smc:
        return out
    years = max(1e-9, (pd.to_datetime(ev["date"]).max() - pd.to_datetime(ev["date"]).min()).days / 365.25)
    stocks = max(1, ev["symbol"].nunique())
    for style in STYLES:
        g0 = smc[smc["style"] == style]
        if g0.empty:
            continue
        for kind in ("bos", "choch"):
            for d in ("up", "down"):
                g = g0[(g0["kind"] == kind) & (g0["dir"] == d)]
                out.append({"style": style, "name": STYLE_NAME[style], "kind": kind, "dir": d, "per_stock_year": round(len(g) / stocks / years, 2),
                            "all": _stats(g, 20, cut), "vol2": _stats(g[g["vol"] == "2x and over"], 20, cut),
                            "h5_vol2": _stats(g[g["vol"] == "2x and over"], 5, cut)})
    return out


def _style_lines(rows: list[dict[str, Any]], cut: date) -> list[str]:
    lines = []
    for r in rows:
        if r["kind"] != "bos" or r["dir"] != "up":
            continue
        st = r["vol2"]
        if st.get("n", 0) < MIN_N:
            lines.append(f"{r['name']}: too few BoS-up breaks on 2x volume to judge ({st.get('n', 0)}).")
            continue
        held = (st.get("t") or 0) >= 2 and st["net"] > 0 and (st.get("early") or -1) > 0 and (st.get("held_out") or -1) > 0
        lines.append(f"{r['name']}: BoS up on 2x+ volume, {st['n']} breaks ({r['per_stock_year']:.1f} BoS-up a stock a year on any volume), "
                     f"{st['mean'] * 100:+.1f}% vs the ASPI after 20 sessions ({st['net'] * 100:+.1f}% after costs, t {st.get('t')}; "
                     f"{(st.get('held_out') or 0) * 100:+.1f}% since {cut.year}). "
                     + ("Held by the study's test." if held else "Not a reliable edge by the study's test."))
    return lines


def summarise(ev: pd.DataFrame, style: str | None = None) -> dict[str, Any]:
    cut = date(date.today().year - HELD_OUT_YEARS, date.today().month, 1)
    styles = compare_styles(ev, cut)
    if "style" in ev and style is not None:
        ev = ev[ev["style"].isna() | (ev["style"] == style)]
    groups = []
    for (scen, kind, d), g in ev.groupby(["scenario", "kind", "dir"]):
        for vb in ("2x and over", "1-2x", "under 1x"):
            gg = g[g["vol"] == vb]
            groups.append({"scenario": scen, "kind": kind, "dir": d, "vol": vb, "h5": _stats(gg, 5, cut), "h20": _stats(gg, 20, cut)})
    lines = []
    for gr in groups:
        st = gr["h20"]
        if gr["vol"] != "2x and over" or st.get("n", 0) < MIN_N:
            continue
        held = (st.get("t") or 0) >= 2 and st["net"] > 0 and (st.get("early") or -1) > 0 and (st.get("held_out") or -1) > 0
        name = {"bos": "BoS", "choch": "CHoCH", "high_52w": "new 52-week high", "low_52w": "new 52-week low"}[gr["kind"]]
        lines.append(f"{name} {gr['dir']} on 2x+ volume: {st['n']} breaks, {st['mean'] * 100:+.1f}% vs the ASPI after 20 sessions "
                     f"({st['net'] * 100:+.1f}% after costs, t {st.get('t')}, right {st['hit'] * 100:.0f}% of the time; "
                     f"{(st.get('early') or 0) * 100:+.1f}% before {cut.year}, {(st.get('held_out') or 0) * 100:+.1f}% since). "
                     + ("Held by the study's test." if held else "Not a reliable edge by the study's test."))
    vol_effect = []
    for (scen, kind, d), g in ev.groupby(["scenario", "kind", "dir"]):
        hi, lo = g[g["vol"] == "2x and over"]["x20"].dropna(), g[g["vol"] == "under 1x"]["x20"].dropna()
        if len(hi) >= MIN_N and len(lo) >= MIN_N:
            vol_effect.append({"scenario": scen, "kind": kind, "dir": d, "with_volume": float(hi.mean()), "without": float(lo.mean()),
                               "diff": float(hi.mean() - lo.mean())})
    if vol_effect:
        avg = np.mean([x["diff"] for x in vol_effect])
        lines.append(f"Does volume help? Across the break types, a 2x+ volume break did {avg * 100:+.1f} percentage points "
                     "better over 20 sessions than a break on below-average volume.")
    lines.append("A test 'holds' when the 20-session result after costs is above zero, t is at least 2, and it is positive both before "
                 f"{cut.year} and since. Measurement of the past only: the alerts tell you a level broke, not that the move will continue.")
    return {"groups": groups, "volume_effect": vol_effect, "verdict": lines, "held_out_from": str(cut), "style": style,
            "styles": styles, "style_verdict": _style_lines(styles, cut)}


def live_record() -> dict[str, Any]:
    """The alerts actually sent: how each stage went after 1 / 5 / 20 sessions."""
    with SessionLocal() as s:
        rows = list(s.scalars(select(BreakoutEvent)))
    out = []
    for stage in ("setup", "break", "break_novol", "confirmed", "weak", "fakeout", "failed"):
        rs = [r for r in rows if r.stage == stage]
        r5 = [r.r5 for r in rs if r.r5 is not None]
        r20 = [r.r20 for r in rs if r.r20 is not None]
        out.append({"stage": stage, "n": len(rs), "n5": len(r5), "r5": float(np.mean(r5)) if r5 else None,
                    "hit5": float(np.mean([x > 0 for x in r5])) if r5 else None, "r20": float(np.mean(r20)) if r20 else None})
    return {"stages": out, "total": len(rows)}


def run() -> dict[str, Any]:
    from ..engine import load_adjusted
    from .. import ingest
    if not _lock.acquire(blocking=False):
        return {"started": False, "message": "already running"}
    state.update(running=True, error=None)
    try:
        rows: list[dict[str, Any]] = []
        with SessionLocal() as s:
            aspi = pd.Series({pd.Timestamp(d): v for d, v in s.execute(select(MarketDaily.date, MarketDaily.aspi).where(MarketDaily.aspi.is_not(None)))},
                             dtype=float).sort_index()
            tracked = list(ingest.watchlist_symbols(s))
            for sym in tracked:
                adj, _ = load_adjusted(s, sym)
                if len(adj):
                    rows += events_for(sym, adj[[x for x in ("open", "high", "low", "close", "volume", "open_estimated") if x in adj]], aspi)
            others = sorted({x for (x,) in s.execute(select(BreakoutBar.symbol))} - set(tracked))
            for sym in others:
                b = s.execute(select(BreakoutBar.date, BreakoutBar.open, BreakoutBar.high, BreakoutBar.low, BreakoutBar.close, BreakoutBar.volume)
                              .where(BreakoutBar.symbol == sym).order_by(BreakoutBar.date)).all()
                df = pd.DataFrame(b, columns=["date", "open", "high", "low", "close", "volume"])
                if len(df):
                    rows += events_for(sym, df.set_index(pd.to_datetime(df["date"])).drop(columns="date"), aspi)
        if not rows:
            raise RuntimeError("no daily history to study yet")
        ev = pd.DataFrame(rows)
        from .levels import bos_style
        out = {"made": datetime.now().isoformat(timespec="minutes"),
               "breaks": int((ev["style"].isna() | (ev["style"] == bos_style())).sum()),       # the definition in use
               "stocks": int(ev["symbol"].nunique()),
               "from": str(ev["date"].min()), "to": str(ev["date"].max()), "round_trip_cost": ROUND_TRIP, **summarise(ev, bos_style()),
               "live": live_record(),
               "caveats": ["Breaks are on the daily close (the live alerts fire earlier, during the day, so their entry price differs).",
                           "Prices are adjusted for splits and rights; dividends are not added back.",
                           "Only stocks the app has daily highs and lows for: the ones tracked, plus the liquid ones the watcher follows.",
                           "The same levels and swing rules as the live watcher's SMC and 52-week levels; chart patterns are in the "
                           "earlier pattern study (no reliable edge found there)."]}
        PATH.parent.mkdir(parents=True, exist_ok=True)
        PATH.write_text(json.dumps(out, default=str))
        _saved.clear()
        return out
    except Exception as exc:
        log.exception("breakout study failed")
        state["error"] = str(exc)[:300]
        return {"error": state["error"]}
    finally:
        state["running"] = False
        _lock.release()


def run_async() -> bool:
    if state["running"]:
        return False
    threading.Thread(target=run, name="breakout-study", daemon=True).start()
    return True


def saved() -> dict[str, Any] | None:
    try:
        m = PATH.stat().st_mtime
    except OSError:
        return None
    if _saved.get("m") != m:
        try:
            _saved.update(m=m, v=json.loads(PATH.read_text()))
        except (OSError, ValueError):
            return None
    out = _saved.get("v")
    if out is not None:
        out = {**out, "live": live_record()}
    return out
