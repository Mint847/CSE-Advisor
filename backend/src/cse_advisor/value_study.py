"""Does the intrinsic value or the cash flow reading pick stocks that then beat the ASPI? (plan C6, QLAB "Value").

Point in time, once a year (30 June, 2013 onwards), every listed company that is not a bank, finance company or insurer:
- only financial years whose figures were out by then (year end + 150 days: CSE annual figures are due within 5 months);
- shares at the time = that year's profit / EPS (TradingView's history, split-adjusted like its prices), so a later share
  issue does not leak in;
- intrinsic value the way the tab works it out, simplified to what history allows: free cash flow (3-year average)
  discounted for 10 years, growth from 5-year revenue / profit growth (3-year averaged ends) held to -5%..15%, fading to
  5%; cost of equity = the 3-month T-bill then + 6% (beta 1: no history of betas). Margin of safety = value / market cap - 1;
- cash flow readings: free cash flow yield (3-year average / market cap), free cash flow positive or not, and cash
  conversion (3-year free cash flow / 3-year profit).
The return is the next 12 months' against the ASPI (prices adjusted for splits and rights; dividends not added back).
Quintiles each year; the top-minus-bottom spread per year gives the t-statistic; the last three years (2023-25) are the
held-out test. Nothing here was tuned to this data. Measurement only: no score or BUY rule changes on it.
"""
from __future__ import annotations

import json
import logging
import math
import statistics
import threading
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import select

from .analysis.cashflow import profile_of
from .analysis.intrinsic import dcf_ev
from .config import DATA_DIR
from .db import AnnualFigure, ListedMeta, MacroDaily, MarketClose, MarketDaily, SessionLocal

log = logging.getLogger(__name__)
PATH = DATA_DIR / "studies" / "value_study.json"
FIRST_YEAR = 2013
LAG_DAYS = 150
HELD_OUT = 3                         # the last three rebalance years are the test
ROUND_TRIP = 2 * (0.0112 + 0.002)
ERP = 0.06
MIN_TURNOVER = 1_000_000
state: dict[str, Any] = {"running": False, "error": None}
_lock = threading.Lock()
_saved: dict[str, Any] = {}


def _cagr(a: float | None, b: float | None, n: int) -> float | None:
    if not a or not b or a <= 0 or b <= 0:
        return None
    return (b / a) ** (1 / n) - 1


def _price_on(px: pd.DataFrame, d: pd.Timestamp, back_days: int = 10) -> float | None:
    s = px.loc[(px.index <= d) & (px.index > d - pd.Timedelta(days=back_days)), "close"]
    return float(s.iloc[-1]) if len(s) else None


def observations(s) -> pd.DataFrame:
    years: dict[str, list[AnnualFigure]] = defaultdict(list)
    for a in s.scalars(select(AnnualFigure).order_by(AnnualFigure.fy_end)):
        years[a.symbol].append(a)
    meta = {m.symbol: m for m in s.scalars(select(ListedMeta))}
    rows = s.execute(select(MarketClose.symbol, MarketClose.date, MarketClose.close, MarketClose.volume).order_by(MarketClose.symbol, MarketClose.date)).all()
    df = pd.DataFrame(rows, columns=["symbol", "date", "close", "volume"])
    px = {sym: g.set_index(pd.to_datetime(g["date"]))[["close", "volume"]].astype(float) for sym, g in df.groupby("symbol")}
    aspi = pd.Series({pd.Timestamp(d): v for d, v in s.execute(select(MarketDaily.date, MarketDaily.aspi).where(MarketDaily.aspi.is_not(None)))}).sort_index()
    tb = pd.Series({pd.Timestamp(d): v for d, v in s.execute(select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == "lk_tbill_3m"))}).sort_index()
    out = []
    last_year = date.today().year - (1 if date.today() >= date(date.today().year, 7, 1) else 2)
    for yr in range(FIRST_YEAR, last_year + 1):
        d = pd.Timestamp(date(yr, 6, 30))
        d1 = d + pd.Timedelta(days=365)
        a0, a1 = aspi[aspi.index <= d], aspi[aspi.index <= d1]
        if not len(a0) or not len(a1) or a1.index[-1] <= d:
            continue
        aspi_ret = float(a1.iloc[-1] / a0.iloc[-1] - 1)
        rf_s = tb[tb.index <= d]
        rf = float(rf_s.iloc[-1]) / 100 if len(rf_s) else 0.10
        ke = rf + ERP
        tg = min(0.05, rf - 0.01, ke - 0.02)
        for sym, ys in years.items():
            m = meta.get(sym)
            prof = profile_of(m.industry if m else None, m.sector if m else None, sym)
            if prof in ("lender", "insurer"):
                continue
            known = [y for y in ys if y.fy_end + timedelta(days=LAG_DAYS) <= d.date()]
            if len(known) < 3:
                continue
            p = px.get(sym)
            if p is None:
                continue
            p0, p1 = _price_on(p, d), _price_on(p, d1)
            if not p0 or not p1:
                continue
            last = known[-1]
            if not last.eps or not last.net_income or last.eps <= 0 or last.net_income <= 0:
                shares = None
            else:
                shares = last.net_income / last.eps
            if not shares or shares <= 0:
                continue
            mcap = p0 * shares
            f3 = [y.fcf for y in known[-3:]]
            n3 = [y.net_income for y in known[-3:]]
            if None in f3:
                continue
            fcf3 = sum(f3) / 3
            gs = []
            if len(known) >= 8:
                for key in ("revenue", "net_income"):
                    end, start = [getattr(y, key) for y in known[-3:]], [getattr(y, key) for y in known[-8:-5]]
                    if None not in end and None not in start:
                        g = _cagr(sum(start) / 3, sum(end) / 3, 5)
                        if g is not None:
                            gs.append(g)
            g1 = max(-0.05, min(0.15, statistics.median(gs))) if gs else tg
            iv = dcf_ev(fcf3, g1, tg, ke)["ev"] if fcf3 > 0 else None
            vol = p.loc[(p.index <= d) & (p.index > d - pd.Timedelta(days=45))]
            turn = float((vol["close"] * vol["volume"]).median()) if len(vol) else 0.0
            out.append({"year": yr, "symbol": sym, "profile": prof, "price": p0, "mcap": mcap, "excess": (p1 / p0 - 1) - aspi_ret,
                        "mos": (iv / mcap - 1) if iv else None, "fcf_yield": fcf3 / mcap, "fcf_pos": (last.fcf or 0) > 0,
                        "conversion": (sum(f3) / sum(n3)) if None not in n3 and sum(n3) > 0 else None, "liquid": turn >= MIN_TURNOVER})
    return pd.DataFrame(out)


def _quintiles(df: pd.DataFrame, field: str) -> dict[str, Any]:
    """Each year: five groups by `field`; their mean excess return; the top-minus-bottom spread per year."""
    per_q: dict[int, list[float]] = defaultdict(list)
    spreads: dict[int, float] = {}
    n = 0
    for yr, g in df.dropna(subset=[field]).groupby("year"):
        if len(g) < 25:
            continue
        q = pd.qcut(g[field].rank(method="first"), 5, labels=False)
        means = g.groupby(q)["excess"].mean()
        for k, v in means.items():
            per_q[int(k)].append(float(v))
        spreads[int(yr)] = float(means.iloc[-1] - means.iloc[0])
        n += len(g)
    return _summary(per_q, spreads, n, ["lowest", "low", "middle", "high", "highest"])


def _split(df: pd.DataFrame, field: str) -> dict[str, Any]:
    """Two groups by a yes / no field (free cash flow positive or not)."""
    per_q: dict[int, list[float]] = defaultdict(list)
    spreads: dict[int, float] = {}
    n = 0
    for yr, g in df.groupby("year"):
        a, b = g[~g[field]], g[g[field]]
        if len(a) < 8 or len(b) < 8:
            continue
        per_q[0].append(float(a["excess"].mean()))
        per_q[1].append(float(b["excess"].mean()))
        spreads[int(yr)] = float(b["excess"].mean() - a["excess"].mean())
        n += len(g)
    return _summary(per_q, spreads, n, ["no", "yes"])


def _summary(per_q: dict[int, list[float]], spreads: dict[int, float], n: int, names: list[str]) -> dict[str, Any]:
    ys = sorted(spreads)
    if len(ys) < 4:
        return {"years": len(ys), "n": n}
    test = ys[-HELD_OUT:]
    early = ys[:-HELD_OUT]
    sp = [spreads[y] for y in ys]
    sd = statistics.stdev(sp) if len(sp) > 1 else 0.0
    t = (statistics.mean(sp) / sd * math.sqrt(len(sp))) if sd else None
    out = {"years": len(ys), "n": n, "from": ys[0], "to": ys[-1],
           "groups": [{"group": names[k], "mean": statistics.mean(v)} for k, v in sorted(per_q.items())],
           "spread": statistics.mean(sp), "t": round(t, 2) if t is not None else None, "hit_years": sum(1 for x in sp if x > 0),
           "early": statistics.mean(spreads[y] for y in early) if early else None, "held_out": statistics.mean(spreads[y] for y in test),
           "held_out_years": test, "by_year": {str(y): spreads[y] for y in ys}}
    out["held"] = bool(out["t"] is not None and out["t"] >= 2 and (out["early"] or 0) > 0 and out["held_out"] > 0 and out["spread"] > ROUND_TRIP)
    return out


def summarise(df: pd.DataFrame) -> dict[str, Any]:
    liquid = df[df["liquid"]]
    tests = {
        "mos": {"label": "Intrinsic value margin of safety (DCF on free cash flow)", "all": _quintiles(df, "mos"), "liquid": _quintiles(liquid, "mos")},
        "fcf_yield": {"label": "Free cash flow yield", "all": _quintiles(df, "fcf_yield"), "liquid": _quintiles(liquid, "fcf_yield")},
        "conversion": {"label": "Cash conversion (3-year free cash flow ÷ profit)", "all": _quintiles(df, "conversion"), "liquid": _quintiles(liquid, "conversion")},
        "fcf_pos": {"label": "Free cash flow positive last year", "all": _split(df, "fcf_pos"), "liquid": _split(liquid, "fcf_pos")},
    }
    lines = []
    for k, t in tests.items():
        a = t["all"]
        if a.get("years", 0) < 4:
            lines.append(f"{t['label']}: too few years to judge.")
            continue
        top = "highest minus lowest fifth" if k != "fcf_pos" else "positive minus negative"
        lines.append(f"{t['label']}: {top} beat the ASPI by {a['spread'] * 100:+.1f} pp a year on average over {a['years']} years (t {a['t']}), "
                     f"{a['early'] * 100:+.1f} pp before {a['held_out_years'][0]} and {a['held_out'] * 100:+.1f} pp in the held-out years "
                     f"{a['held_out_years'][0]}-{a['held_out_years'][-1]}. " + ("Held by the study's test." if a["held"] else "Not a reliable edge by the study's test."))
    lines.append("A test 'holds' when the spread is above a round trip's costs, t is at least 2, and it is positive both before and in the held-out years.")
    lines.append("Measurement of the past only: the intrinsic value and cash flows stay out of the score and BUY/HOLD unless you decide otherwise after reading this.")
    return {"tests": tests, "verdict": lines}


def run() -> dict[str, Any]:
    if not _lock.acquire(blocking=False):
        return {"started": False, "message": "already running"}
    state.update(running=True, error=None)
    try:
        with SessionLocal() as s:
            df = observations(s)
        if df.empty:
            raise RuntimeError("no observations: the yearly figures (TradingView) or the market's price history are not loaded yet")
        out = {"made": datetime.now().isoformat(timespec="minutes"), "observations": int(len(df)), "companies": int(df["symbol"].nunique()),
               "years": sorted(int(y) for y in df["year"].unique()), "round_trip_cost": ROUND_TRIP, **summarise(df),
               "caveats": ["Figures are TradingView's, including later restatements (slight hindsight); delisted companies are missing (survivorship).",
                           "The value is simplified to what history allows: no beta, net debt or minority interests at the time; the 3-month T-bill stands in for the 7-year yield.",
                           "Banks, finance companies and insurers are left out (their value comes from book value, which has no long history here).",
                           "Prices are adjusted for splits and rights issues; dividends are not added back, which slightly favours low-dividend stocks.",
                           "One observation per company a year: about a dozen yearly spreads, so the t-statistic is rough."]}
        PATH.parent.mkdir(parents=True, exist_ok=True)
        PATH.write_text(json.dumps(out, default=str))
        _saved.clear()
        return out
    except Exception as exc:
        log.exception("value study failed")
        state["error"] = str(exc)[:300]
        return {"error": state["error"]}
    finally:
        state["running"] = False
        _lock.release()


def run_async() -> bool:
    if state["running"]:
        return False
    threading.Thread(target=run, name="value-study", daemon=True).start()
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
    return _saved.get("v")
