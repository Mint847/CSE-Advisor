"""What the CSE did after past CBSL policy-rate decisions (the RATES page, the decision alert's "history" line).

Events: every change of the policy rate since 2003 (TradingView's LKINTR history; hikes and cuts) and, from the economic
calendar (2025 on), holds and whether each decision was a surprise against the consensus. Decisions are announced before
the market opens, so the first session that can react is the decision day itself (or the next trading day).

Measured: the ASPI and the S&P/CSE sector indices most tied to rates (banks, diversified financials, insurance, real
estate) from the close before the decision to 1, 5, 20 and 60 sessions after; median, mean, share of rises, n. The ASPI goes
back to 2012 here; sector indices to whatever TradingView holds. Small samples are flagged. A record, not a forecast, and
nothing here touches the engines.
"""
from __future__ import annotations

import json
import logging
import statistics
from datetime import date, datetime
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import DATA_DIR
from .db import Preference, RateEvent, SectorDaily, SessionLocal

log = logging.getLogger(__name__)
PATH = DATA_DIR / "studies" / "rates_study.json"
HORIZONS = (1, 5, 20, 60)
SERIES = {"^ASPI": "ASPI", "sector:BNK": "Banks", "sector:DF": "Diversified financials", "sector:INS": "Insurance",
          "sector:RE": "Real estate"}
SECTORS_KEY = "sectors_backfilled_long"
MIN_N = 5


def _events(s: Session) -> list[dict[str, Any]]:
    out = []
    for e in s.scalars(select(RateEvent).where(RateEvent.kind == "decision", RateEvent.actual.is_not(None)).order_by(RateEvent.date)):
        ch = round((e.actual - e.previous) * 100) if e.previous is not None else None
        if ch is None:
            continue
        kind = "hike" if ch > 0 else "cut" if ch < 0 else "hold"
        out.append({"date": e.date, "kind": kind, "change_bp": ch, "rate": e.actual,
                    "surprise": None if e.forecast is None else abs(e.actual - e.forecast) > 1e-9})
    return out


def returns_after(price: pd.Series, when: date, horizons=HORIZONS) -> dict[int, float]:
    """From the close before the first session on or after `when` to the close `h` sessions on (h = 1: that session)."""
    from .quant.events import first_session
    days = pd.DatetimeIndex(price.index)
    i = first_session(days, pd.Timestamp(when), can_be_after_close=False)
    if i is None or i == 0:
        return {}
    base = float(price.iloc[i - 1])
    return {h: float(price.iloc[i + h - 1]) / base - 1 for h in horizons if i + h - 1 < len(price) and base}


def _stats(xs: list[float]) -> dict[str, Any]:
    if not xs:
        return {"n": 0}
    return {"n": len(xs), "median": statistics.median(xs), "mean": sum(xs) / len(xs), "up": sum(x > 0 for x in xs) / len(xs),
            "few": len(xs) < MIN_N}


def compute(events: list[dict[str, Any]], prices: dict[str, pd.Series]) -> dict[str, Any]:
    rows = []
    for e in events:
        for ident, px in prices.items():
            r = returns_after(px, e["date"])
            if r:
                rows.append({**e, "series": ident, "r": r})
    by_kind: dict[str, Any] = {}
    for kind in ("hike", "cut", "hold"):
        by_kind[kind] = {ident: {str(h): _stats([x["r"][h] for x in rows if x["kind"] == kind and x["series"] == ident and h in x["r"]])
                                 for h in HORIZONS} for ident in prices}
    surprise = {lab: {ident: {str(h): _stats([x["r"][h] for x in rows if x["surprise"] is flag and x["series"] == ident and h in x["r"]])
                              for h in HORIZONS} for ident in prices} for lab, flag in (("surprise", True), ("expected", False))}
    each = []
    for e in events[-12:]:
        r = {ident: {str(h): v for h, v in returns_after(px, e["date"]).items()} for ident, px in prices.items()}
        each.append({**e, "date": str(e["date"]), "returns": r})
    return {"by_kind": by_kind, "by_surprise": surprise, "recent": each[::-1], "series": SERIES, "horizons": list(HORIZONS),
            "counts": {k: sum(e["kind"] == k for e in events) for k in ("hike", "cut", "hold")},
            "since": str(events[0]["date"]) if events else None}


def ensure_sector_history(s: Session) -> int:
    """Once: the sector indices' full TradingView history (the evening run keeps only ~1 year)."""
    if s.get(Preference, SECTORS_KEY) is not None:
        return 0
    from .ingest import backfill_sectors
    n = backfill_sectors(s, n=5000)
    s.merge(Preference(key=SECTORS_KEY, value=datetime.utcnow().isoformat(timespec="seconds")))
    return n


def run(backfill: bool = True) -> dict[str, Any]:
    from .quant.report import load_benchmark
    if backfill:
        try:
            with SessionLocal.begin() as s:
                ensure_sector_history(s)
        except Exception as exc:  # noqa: BLE001
            log.warning("sector history: %s", exc)
    with SessionLocal() as s:
        events = _events(s)
        prices = {}
        for ident in SERIES:
            b = load_benchmark(s, ident)
            if b is not None and len(b.price) > 30:
                prices[ident] = b.price.sort_index()
    out = {**compute(events, prices), "run_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
           "available": {k: (str(v.index[0].date()), str(v.index[-1].date())) for k, v in prices.items()}}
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


def sector_rows(s: Session) -> int:
    return s.scalar(select(func.count()).select_from(SectorDaily).where(SectorDaily.code == "BNK")) or 0
