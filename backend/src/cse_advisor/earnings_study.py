"""Does the earnings signal work on the CSE? (stage R5)

Every quarterly result since 2018 with a known posting time is graded the way the app grades it today (EPS card rules,
using only quarters that existed by then) and the stock's return after it is measured against the ASPI:

- entry: the open of the first session the market could act on (same day when posted before 09:30, else the next day);
- horizons: 1, 5, 20 and 60 sessions, close to close from the entry open; excess = stock minus the ASPI over the same days;
- costs: 1.12% fees + 0.2% slippage each way (2.64% a round trip) for the "net" figures;
- significance: t-statistic clustered by posting date (results posted together share the market's move), plus the
  first half of the events against the second half;
- groups: results grade, valuation (forward P/E vs the sector median at the time), the move already made by the entry
  open, and the full signal.

Caveats it states on the page: TradingView's EPS history includes later corrections (slight hindsight); companies that
delisted are missing (survivorship); thinly traded stocks are reported separately because their prices are noisy.
Measurement only: the engines' BUY rules do not change unless the user decides so after reading it."""
from __future__ import annotations

import json
import logging
import statistics
import threading
from collections import defaultdict
from datetime import date, datetime, time as dtime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from .analysis import earnings as E
from .analysis.eps_reader import q_back
from .config import DATA_DIR
from .db import EarningsQuarter, ListedMeta, MarketClose, MarketDaily, SessionLocal

log = logging.getLogger(__name__)
FILE = DATA_DIR / "studies" / "earnings_study.json"
HORIZONS = (1, 5, 20, 60)
ROUND_TRIP = 2 * (0.0112 + 0.002)
START = date(2018, 1, 1)
OPEN = dtime(9, 30)
MIN_N = 10                          # fewer events in a group: no figures for it
MIN_TURNOVER = 1_000_000            # median daily traded value (LKR) over the 20 sessions before: below = thinly traded
state: dict[str, Any] = {"running": False, "error": None, "progress": None}
_lock = threading.Lock()


def _load(s) -> tuple[dict[str, list[EarningsQuarter]], dict[str, pd.DataFrame], pd.Series, dict[str, str]]:
    qs: dict[str, list[EarningsQuarter]] = defaultdict(list)
    for q in s.scalars(select(EarningsQuarter).where(EarningsQuarter.eps.is_not(None), EarningsQuarter.status == "verified")
                       .order_by(EarningsQuarter.period_end)):
        qs[q.symbol].append(q)
    px: dict[str, pd.DataFrame] = {}
    rows = s.execute(select(MarketClose.symbol, MarketClose.date, MarketClose.open, MarketClose.close, MarketClose.volume)
                     .order_by(MarketClose.symbol, MarketClose.date)).all()
    df = pd.DataFrame(rows, columns=["symbol", "date", "open", "close", "volume"])
    for sym, g in df.groupby("symbol"):
        g = g.set_index(pd.to_datetime(g["date"]))[["open", "close", "volume"]].astype(float)
        g["open"] = g["open"].where(g["open"] > 0, g["close"].shift(1)).fillna(g["close"])
        px[sym] = g
    aspi = pd.Series({pd.Timestamp(d): v for d, v in s.execute(select(MarketDaily.date, MarketDaily.aspi).where(MarketDaily.aspi.is_not(None)))}).sort_index()
    sectors = {m.symbol: m.sector or "Other" for m in s.scalars(select(ListedMeta))}
    return qs, px, aspi, sectors


def _pe_at(qs: list[EarningsQuarter], when: datetime, price: float) -> float | None:
    """TTM P/E with only the quarters posted before `when` (a quarter with no known posting time counts 60 days after its end)."""
    known = {q.period_end: q.eps for q in qs if (q.released_at or datetime.combine(q.period_end + timedelta(days=60), dtime())) < when}
    if not known:
        return None
    c = E.card(known, max(known), price)
    return c.get("pe") if c.get("complete") and c.get("pe") and 0 < c["pe"] < 200 else None


def _sector_medians(qs_by: dict[str, list[EarningsQuarter]], px: dict[str, pd.DataFrame], sectors: dict[str, str]) -> dict[str, dict[str, float]]:
    """Month-end median TTM P/E by sector (and 'ALL'), from what was known at each month end."""
    out: dict[str, dict[str, float]] = {}
    months = pd.date_range(START - timedelta(days=31), date.today(), freq="ME")
    for m in months:
        when = m.to_pydatetime()
        by: dict[str, list[float]] = defaultdict(list)
        for sym, qs in qs_by.items():
            p = px.get(sym)
            if p is None:
                continue
            closes = p["close"][: m]
            if closes.empty or (m - closes.index[-1]).days > 30:
                continue
            pe = _pe_at(qs, when, float(closes.iloc[-1]))
            if pe:
                by[sectors.get(sym, "Other")].append(pe)
                by["ALL"].append(pe)
        out[m.strftime("%Y-%m")] = {k: (statistics.median(v), len(v)) for k, v in by.items() if v}
    return out


def events(progress=None) -> pd.DataFrame:
    with SessionLocal() as s:
        qs_by, px, aspi, sectors = _load(s)
    med = _sector_medians(qs_by, px, sectors)
    vc = E.cfg().get("valuation") or {}
    rows = []
    syms = sorted(qs_by)
    for k, sym in enumerate(syms):
        if progress:
            progress(k, len(syms))
        p = px.get(sym)
        if p is None or len(p) < 80:
            continue
        qs = qs_by[sym]
        for q in qs:
            rel = q.released_at
            if rel is None or rel.date() < START:
                continue
            known = {x.period_end: x.eps for x in qs if x.period_end <= q.period_end
                     and (x.period_end == q.period_end or (x.released_at or datetime.combine(x.period_end + timedelta(days=60), dtime())) < rel)}
            cut = pd.Timestamp(rel.date() if rel.time() >= OPEN else rel.date() - timedelta(days=1))
            after = p[p.index > cut]
            before = p[p.index <= pd.Timestamp(rel.date() if rel.time() >= dtime(14, 30) else rel.date() - timedelta(days=1))]
            if len(after) < 2 or before.empty or (after.index[0] - cut).days > 10:
                continue
            base = float(before["close"].iloc[-1])
            entry = float(after["open"].iloc[0])
            c = E.card(known, q.period_end, base)
            month = (rel.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")        # the last month end before the release
            mm = med.get(month, {})
            sec = sectors.get(sym, "Other")
            ref = mm.get(sec) if mm.get(sec) and mm[sec][1] >= int(vc.get("min_sector_peers", 5)) else mm.get("ALL")
            val = {"ref_pe": ref[0], "ref_label": "sector"} if ref else {}
            sig = E.signal(c, "verified", val, None)
            if not sig.get("gradable"):
                continue
            turn = float((before["close"] * before["volume"]).tail(20).median()) if len(before) >= 5 else 0.0
            ev: dict[str, Any] = {"symbol": sym, "period": str(q.period_end), "released": rel.isoformat(sep=" ", timespec="minutes"),
                                  "entry_date": str(after.index[0].date()), "grade": sig["grade"], "valuation": sig.get("valuation") or "N/A",
                                  "gap": entry / base - 1 if base else None, "yoy_q": c.get("yoy_q"), "pe": c.get("pe"), "fwd_pe": c.get("fwd_pe"),
                                  "liquid": turn >= MIN_TURNOVER, "turnover": turn}
            a0 = aspi[aspi.index < after.index[0]]
            for h in HORIZONS:
                if len(after) < h:
                    ev[f"r{h}"] = ev[f"x{h}"] = None
                    continue
                exit_ = after.index[h - 1]
                r = float(after["close"].iloc[h - 1]) / entry - 1
                a1 = aspi[aspi.index <= exit_]
                ar = float(a1.iloc[-1]) / float(a0.iloc[-1]) - 1 if len(a0) and len(a1) else None
                ev[f"r{h}"] = r
                ev[f"x{h}"] = r - ar if ar is not None else None
            rows.append(ev)
    return pd.DataFrame(rows)


def _stats(df: pd.DataFrame, h: int) -> dict[str, Any]:
    from .quant.stats_tests import clustered_t
    x = df[f"x{h}"].dropna()
    if len(x) < MIN_N:
        return {"n": int(len(x))}
    groups = df.loc[x.index, "released"].str.slice(0, 10)
    half = len(x) // 2
    order = df.loc[x.index, "released"].sort_values().index
    first, second = x.loc[order[:half]], x.loc[order[half:]]
    t = clustered_t(x, groups)
    return {"n": int(len(x)), "mean": float(x.mean()), "median": float(x.median()), "hit": float((x > 0).mean()),
            "net_mean": float((x - ROUND_TRIP).mean()), "net_hit": float((x - ROUND_TRIP > 0).mean()),
            "t": None if not np.isfinite(t) else round(float(t), 2), "first_half": float(first.mean()), "second_half": float(second.mean()),
            "dates": int(groups.nunique())}


def summarise(df: pd.DataFrame) -> dict[str, Any]:
    def table(by: str, frame: pd.DataFrame, order: list[str] | None = None) -> list[dict[str, Any]]:
        keys = order or sorted(frame[by].dropna().unique())
        return [{"group": k, **{f"h{h}": _stats(frame[frame[by] == k], h) for h in HORIZONS}} for k in keys if (frame[by] == k).any()]
    liquid = df[df["liquid"]]
    df = df.copy()
    df["moved"] = pd.cut(df["gap"].fillna(0), [-np.inf, 0.05, 0.15, np.inf], labels=["under +5%", "+5% to +15%", "+15% or more"]).astype(str)
    df["signal"] = df["grade"] + " · " + df["valuation"]
    top = df[(df["grade"] == "STRONG BEAT") & (df["valuation"] == "CHEAP") & (df["moved"] == "under +5%")]
    grades = list(E.GRADES)
    out = {
        "all": {f"h{h}": _stats(df, h) for h in HORIZONS},
        "by_grade": table("grade", df, grades),
        "by_grade_liquid": table("grade", liquid, grades),
        "by_valuation": table("valuation", df, ["CHEAP", "FAIR", "RICH", "N/A"]),
        "strong_by_valuation": table("valuation", df[df["grade"] == "STRONG BEAT"], ["CHEAP", "FAIR", "RICH", "N/A"]),
        "strong_by_moved": table("moved", df[df["grade"] == "STRONG BEAT"], ["under +5%", "+5% to +15%", "+15% or more"]),
        "top_signal": {f"h{h}": _stats(top, h) for h in HORIZONS},
        "top_signal_liquid": {f"h{h}": _stats(top[top["liquid"]], h) for h in HORIZONS},
    }
    out["verdict"] = verdict(out)
    return out


def verdict(o: dict[str, Any]) -> list[str]:
    """Plain words from the numbers, by fixed rules (a group 'held' = net excess > 0, t >= 2 and both halves positive)."""
    lines = []

    def held(st: dict[str, Any]) -> bool:
        return bool(st.get("n", 0) >= 30 and st.get("net_mean", -1) > 0 and (st.get("t") or 0) >= 2 and st.get("first_half", -1) > 0 and st.get("second_half", -1) > 0)
    base = o["all"]
    for name, st in (("STRONG BEAT · CHEAP · not yet moved", o["top_signal"]), ("The same, liquid stocks only", o["top_signal_liquid"])):
        good = [h for h in HORIZONS if held(st[f"h{h}"])]
        h20, h60 = st["h20"], st["h60"]
        if h20.get("n", 0) < MIN_N:
            lines.append(f"{name}: too few events to judge ({h20.get('n', 0)}).")
            continue
        txt = (f"{name}: {h20['n']} events. Against the ASPI: {h20['mean'] * 100:+.1f}% after 20 sessions ({h20['net_mean'] * 100:+.1f}% after costs, t {h20.get('t')})")
        if h60.get("mean") is not None:
            txt += f", {h60['mean'] * 100:+.1f}% after 60 ({h60['net_mean'] * 100:+.1f}% after costs, t {h60.get('t')}; halves {h60['first_half'] * 100:+.1f}% / {h60['second_half'] * 100:+.1f}%)"
        lines.append(txt + ". " + (f"Held at {', '.join(str(h) for h in good)} sessions by the study's test." if good else "Not a reliable edge by the study's test."))
    if base["h60"].get("mean") is not None:
        lines.append(f"Careful: every graded result together also beat the ASPI by {base['h60']['mean'] * 100:+.1f}% after 60 sessions (t {base['h60'].get('t')}), "
                     "partly because delisted companies are missing. Judge a group by how far it is above that, not above zero.")
    g = {r["group"]: r for r in o["by_grade"]}
    for h in (20, 60):
        if "STRONG BEAT" in g and "MISS" in g and g["STRONG BEAT"][f"h{h}"].get("n", 0) >= 30 and g["MISS"][f"h{h}"].get("n", 0) >= 30:
            d = g["STRONG BEAT"][f"h{h}"]["mean"] - g["MISS"][f"h{h}"]["mean"]
            lines.append(f"STRONG BEAT minus MISS after {h} sessions: {d * 100:+.1f} percentage points.")
    lines.append("Measurement of the past only. The engines' BUY rules are unchanged; changing them is your decision after reading this.")
    return lines


def run() -> dict[str, Any]:
    if not _lock.acquire(blocking=False):
        return {"started": False, "message": "already running"}
    state.update(running=True, error=None, progress="loading")
    try:
        df = events(lambda k, n: state.update(progress=f"{k} of {n} companies"))
        if df.empty:
            raise RuntimeError("no events: the price history for the whole market has not been downloaded yet (it runs at startup)")
        state["progress"] = "summarising"
        out = {"made": datetime.now().isoformat(timespec="minutes"), "events": int(len(df)), "companies": int(df["symbol"].nunique()),
               "from": str(df["released"].min())[:10], "to": str(df["released"].max())[:10], "horizons": list(HORIZONS),
               "round_trip_cost": ROUND_TRIP, "min_turnover": MIN_TURNOVER, **summarise(df),
               "caveats": ["TradingView's EPS history includes later corrections and restatements (slight hindsight).",
                           "Companies that delisted are not in the data (survivorship: results look a little better than reality).",
                           "Prices are TradingView's, adjusted for splits, bonus and rights issues; dividends are not added back.",
                           "Thin trading: an open price may not have been tradable in size; the liquid-only rows show the effect.",
                           "Grades use today's thresholds on past data; if they had been tuned to this data the results would flatter them (they were not)."],
               "sample": df.sort_values("released", ascending=False).head(60).replace({np.nan: None}).to_dict("records")}
        FILE.parent.mkdir(parents=True, exist_ok=True)
        FILE.write_text(json.dumps(out, default=str))
        return {"started": True, "events": out["events"]}
    except Exception as exc:
        log.exception("earnings study failed")
        state["error"] = str(exc)[:300]
        return {"started": False, "error": state["error"]}
    finally:
        state.update(running=False, progress=None)
        _lock.release()


def saved() -> dict[str, Any] | None:
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return None
