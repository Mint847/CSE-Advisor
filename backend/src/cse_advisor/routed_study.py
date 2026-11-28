"""Quant Lab › Routed events: does the event layer's routing pick the stocks that actually move, the way it says?
(Event layer phase E5, 28 Nov 2026.)

Out of sample: the links are measured on the years before the split (the last `TEST_YEARS` years are held out), then
tested on the events after it.
- Rate decisions (a hike or a cut): stocks with a clear rate link before the split -> the predicted direction is
  sign(beta) x sign(change); the outcome is the move against the ASPI over 5 and 20 sessions from the close before.
- World shocks (US fall of 2%+, Brent ±8% week, rupee ±1.5% week): stocks with a clear next-session habit before the
  split -> its sign; the outcome is the next session's move against the ASPI (and 5 sessions).
- Laws / budget / regulation (policy.py, only since the app started reading them, so in sample and few): each target
  with a direction -> the move against the ASPI over 5 sessions.

"Signed" = the outcome multiplied by the predicted sign: above zero when the routing called the direction. t is over
event dates (the stocks of one event are averaged first). Linked stocks' average absolute move is compared with the
rest's: do the routed stocks move more? A measurement, never used by an engine or a BUY rule.
"""
from __future__ import annotations

import json
import logging
import math
import threading
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from .config import DATA_DIR
from .db import MarketClose, MarketDaily, PolicyEvent, SessionLocal, ListedMeta
from . import factor_links as F
from .rates_sensitivity import _decisions, weekly

log = logging.getLogger(__name__)
PATH = DATA_DIR / "studies" / "routed_events.json"
TRAIN_YEARS, TEST_YEARS = 6, 3
state: dict[str, Any] = {"running": False, "error": None}
_lock = threading.Lock()


def _stats(per_event: list[list[float]]) -> dict[str, Any]:
    """per_event: the signed outcomes of each event's stocks. Mean over all, t over event means, hit rate."""
    flat = [x for ev in per_event for x in ev]
    means = [float(np.mean(ev)) for ev in per_event if ev]
    n = len(flat)
    if n == 0:
        return {"n": 0, "events": 0}
    t = None
    if len(means) >= 3 and np.std(means, ddof=1) > 0:
        t = round(float(np.mean(means)) / (float(np.std(means, ddof=1)) / math.sqrt(len(means))), 2)
    half = len(means) // 2
    return {"n": n, "events": len(means), "mean": round(float(np.mean(flat)) * 100, 3), "hit": round(sum(1 for x in flat if x > 0) / n, 3), "t": t,
            "first_half": round(float(np.mean(means[:half])) * 100, 3) if half else None,
            "second_half": round(float(np.mean(means[half:])) * 100, 3) if half else None}


def _abs(per_event: list[list[float]]) -> float | None:
    flat = [abs(x) for ev in per_event for x in ev]
    return round(float(np.mean(flat)) * 100, 3) if flat else None


def _excess(px: pd.Series, a: pd.Series, d: date, h: int, after: bool) -> float | None:
    """From the close before the first session that reacts (`after`: the first session after d) to h sessions on, minus the ASPI."""
    idx = pd.DatetimeIndex(px.index)
    i = int(idx.searchsorted(pd.Timestamp(d), side="right" if after else "left"))
    if i < 1 or i + h - 1 >= len(px) or (idx[i] - pd.Timestamp(d)).days > 6:
        return None
    r = float(px.iloc[i + h - 1]) / float(px.iloc[i - 1]) - 1
    ap, a1 = a.iloc[i - 1], a.iloc[i + h - 1]
    if pd.isna(ap) or pd.isna(a1) or not ap or abs(r) > 0.6:
        return None
    return r - (float(a1) / float(ap) - 1)


def run(today: date | None = None) -> dict[str, Any]:
    from .quant.rates import TBILL
    today = today or date.today()
    split = today - timedelta(days=365 * TEST_YEARS)
    start = split - timedelta(days=365 * TRAIN_YEARS)
    with SessionLocal() as s:
        rows = s.execute(select(MarketClose.symbol, MarketClose.date, MarketClose.close)
                         .where(MarketClose.date >= start - timedelta(days=14), MarketClose.close > 0).order_by(MarketClose.symbol, MarketClose.date)).all()
        aspi = pd.Series({pd.Timestamp(d): float(v) for d, v in s.execute(select(MarketDaily.date, MarketDaily.aspi)
                                                                          .where(MarketDaily.date >= start - timedelta(days=14), MarketDaily.aspi.is_not(None)))}).sort_index()
        dy = weekly(F._series(s, TBILL, start - timedelta(days=14))).diff()
        shocks = F.shock_events(s, start)
        decisions = _decisions(s)
        policies = list(s.scalars(select(PolicyEvent).where(PolicyEvent.status.in_(("auto", "confirmed")))))
        industry = {m.symbol: m.industry for m in s.scalars(select(ListedMeta))}
    by: dict[str, dict[pd.Timestamp, float]] = defaultdict(dict)
    for sym, d, c in rows:
        by[sym][pd.Timestamp(d)] = float(c)
    px = {sym: pd.Series(p).sort_index() for sym, p in by.items() if len(p) > 200}
    aspi_by = {sym: aspi.reindex(p.index).ffill() for sym, p in px.items()}
    cut = pd.Timestamp(split)

    # ---- links measured before the split
    rate_beta: dict[str, float] = {}
    habit: dict[str, dict[str, float]] = defaultdict(dict)
    for sym, p in px.items():
        tr = p[p.index < cut]
        if len(tr) < 150:
            continue
        b = F.beta(weekly(tr).pct_change(), dy[dy.index < cut])
        if b and b["t"] is not None and abs(b["t"]) >= F.CLEAR_T:
            rate_beta[sym] = b["beta"]
        for kind, evs in shocks.items():
            sm = F.summarise(F.next_session_excess(tr, aspi, [d for d, _ in evs if pd.Timestamp(d) < cut]))
            if sm["clear"]:
                habit[sym][kind] = sm["mean"]

    families = []
    # ---- rate decisions after the split
    lk, un = [], []
    test_dec = [(d, k) for d, k in decisions if d >= split]
    for h in (5, 20):
        lk_h, un_h = [], []
        for d, kind in test_dec:
            sgn_change = 1 if kind == "hike" else -1
            ev_l, ev_u = [], []
            for sym, p in px.items():
                x = _excess(p, aspi_by[sym], d, h, after=False)
                if x is None:
                    continue
                if sym in rate_beta:
                    ev_l.append(x * (1 if rate_beta[sym] * sgn_change > 0 else -1))
                else:
                    ev_u.append(x)
            lk_h.append(ev_l)
            un_h.append(ev_u)
        lk.append((h, lk_h))
        un.append((h, un_h))
    families.append({"family": "rates", "label": "CBSL rate decisions (hikes and cuts)", "events": len(test_dec), "linked_stocks": len(rate_beta),
                     "horizons": {str(h): {"linked": _stats(l_), "linked_abs": _abs(l_), "others_abs": _abs(u_)} for (h, l_), (_, u_) in zip(lk, un)}})
    # ---- world shocks after the split
    for kind, evs in shocks.items():
        test = [d for d, _ in evs if pd.Timestamp(d) >= cut]
        hz = {}
        for h in (1, 5):
            l_, u_ = [], []
            for d in test:
                ev_l, ev_u = [], []
                for sym, p in px.items():
                    x = _excess(p, aspi_by[sym], d, h, after=True)
                    if x is None:
                        continue
                    m = habit.get(sym, {}).get(kind)
                    if m is not None:
                        ev_l.append(x * (1 if m > 0 else -1))
                    else:
                        ev_u.append(x)
                l_.append(ev_l)
                u_.append(ev_u)
            hz[str(h)] = {"linked": _stats(l_), "linked_abs": _abs(l_), "others_abs": _abs(u_)}
        families.append({"family": kind, "label": F.SHOCKS[kind]["label"], "events": len(test),
                         "linked_stocks": sum(1 for v in habit.values() if kind in v), "horizons": hz})
    # ---- policy events (in sample: the app has read them only recently)
    l_, u_ = [], []
    for e in policies:
        ev_l = []
        for t in e.targets or []:
            if t.get("dir") not in ("up", "down") or t.get("removed"):
                continue
            syms = [t["symbol"]] if t.get("symbol") else [x for x, ind in industry.items() if ind == t.get("industry")] if t.get("industry") != "*" else []
            for sym in syms:
                p = px.get(sym)
                if p is None:
                    continue
                x = _excess(p, aspi_by[sym], e.at.date(), 5, after=e.at.hour >= 14)
                if x is not None:
                    ev_l.append(x * (1 if t["dir"] == "up" else -1))
        l_.append(ev_l)
    families.append({"family": "policy", "label": "Laws, budget measures, regulation (named industries)", "events": len(policies), "in_sample": True,
                     "horizons": {"5": {"linked": _stats(l_), "linked_abs": _abs(l_), "others_abs": None}}})
    out = {"made": datetime.utcnow().isoformat(timespec="seconds") + "Z", "train": [str(start), str(split)], "test": [str(split), str(today)],
           "stocks": len(px), "families": families,
           "caveats": ["Links come from the years before the split and are tested only on the events after it.",
                       "Signed move: above zero when the routing called the direction; t over event dates.",
                       "Laws and regulation have been read only since November 2026: few events, and the rules were tuned on them (in sample).",
                       "Delisted companies are missing from the prices (survivorship).", "A measurement: no engine or BUY rule uses it."]}
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(out, default=str))
    return out


def run_async() -> bool:
    if not _lock.acquire(blocking=False):
        return False

    def go() -> None:
        state.update(running=True, error=None)
        try:
            run()
        except Exception as exc:  # noqa: BLE001
            log.exception("routed study")
            state["error"] = str(exc)[:200]
        finally:
            state["running"] = False
            _lock.release()
    threading.Thread(target=go, daemon=True, name="routed-study").start()
    return True


_saved: dict[str, Any] = {}


def saved() -> dict[str, Any] | None:
    try:
        mt = PATH.stat().st_mtime
        if _saved.get("mt") != mt:
            _saved.update(mt=mt, v=json.loads(PATH.read_text()))
        return _saved["v"]
    except (OSError, ValueError):
        return None


def verdict(family: str) -> str | None:
    """One line for the chart's "what usually follows": what the held-out test found for this family of routed events."""
    st = saved()
    f = next((x for x in (st or {}).get("families") or [] if x["family"] == family), None)
    if not f:
        return None
    h = f["horizons"].get("5") or f["horizons"].get("1") or {}
    lk = h.get("linked") or {}
    if not lk.get("n"):
        return "not tested yet (QLAB › Routed events)"
    t = lk.get("t")
    period = "in sample" if f.get("in_sample") else f"held out, {st['test'][0][:4]}-{st['test'][1][:4]}"
    if t is not None and t >= 2 and (lk.get("first_half") or 0) > 0 and (lk.get("second_half") or 0) > 0:
        return f"the test ({period}) found these calls right more often than chance (t {t:.1f}, {lk['events']} events)"
    return (f"caution: in the test ({period}) these calls did not predict the direction "
            f"(right {lk.get('hit', 0):.0%} of the time, t {t if t is not None else '–'}, {lk['events']} events)")
