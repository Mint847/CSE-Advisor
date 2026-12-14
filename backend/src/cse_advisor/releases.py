"""Economic releases and their surprises, Bloomberg-ECO style (Phase C, 11 Dec 2026).

Each release has an actual, a previous and an *expected* figure. Expected is TradingView's consensus where the calendar
has one (CCPI inflation and the policy-rate decision, since 2025); for everything else it is the previous figure, labelled
"vs previous" and never called a consensus. The surprise is actual minus expected; its size is measured against the same
kind's earlier surprises (a z-score, once there are at least MIN_HISTORY of them).

The study is record-only: what the ASPI did 1, 5 and 20 sessions after the big surprises, with n shown. It feeds nothing.
"""
from __future__ import annotations

import logging
import statistics
from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import RateEvent, SessionLocal

log = logging.getLogger(__name__)

MIN_HISTORY = 6          # earlier surprises (same kind and basis) needed before a z-score is given
WINDOW = 24              # the last this many of them
BIG_Z = 1.5              # |z| at or above: a big surprise (Telegram)
NOTABLE_Z = 1.0
# the calendar's own kinds, with the lk_econ series' kinds added from lk_econ.KIND_INFO
CAL_INFO: dict[str, dict[str, Any]] = {
    "decision": {"label": "CBSL policy rate", "unit": "%", "freq": "event"},
    "cpi": {"label": "CCPI inflation (Colombo)", "unit": "% y/y", "freq": "M"},
    "ncpi": {"label": "NCPI inflation (national)", "unit": "% y/y", "freq": "M"},
    "gdp": {"label": "GDP growth", "unit": "% y/y", "freq": "Q"},
    "crr": {"label": "Statutory reserve ratio", "unit": "%", "freq": "event"},
}


def info() -> dict[str, dict[str, Any]]:
    from .lk_econ import KIND_INFO
    return {**CAL_INFO, **{k: {"label": v["label"], "unit": v["unit"], "freq": v["freq"]} for k, v in KIND_INFO.items()}}


def expected_of(e: RateEvent) -> tuple[float | None, str]:
    """(expected, basis): the consensus where there is one, else the previous figure."""
    if e.forecast is not None:
        return float(e.forecast), "consensus"
    if e.previous is not None:
        return float(e.previous), "previous"
    return None, "none"


def _released(s: Session, kinds: list[str] | None = None) -> list[RateEvent]:
    q = select(RateEvent).where(RateEvent.actual.is_not(None))
    q = q.where(RateEvent.kind.in_(kinds or list(info())))
    return list(s.scalars(q.order_by(RateEvent.date, RateEvent.id)))


def scale(hist: list[float]) -> float | None:
    """A robust spread of past surprises: 1.4826 x the median absolute deviation (a crisis year's jumps do not swamp it),
    the standard deviation when most surprises are exactly zero."""
    if len(hist) < MIN_HISTORY:
        return None
    med = statistics.median(hist)
    mad = statistics.median(abs(x - med) for x in hist) * 1.4826
    sd = mad if mad > 1e-9 else statistics.pstdev(hist)
    return sd if sd > 1e-9 else None


def scored(events: list[RateEvent]) -> list[dict[str, Any]]:
    """Every release with its expected figure, surprise and z-score: against the same kind's EARLIER surprises on the
    same basis (consensus or previous), the last WINDOW of them."""
    meta = info()
    past: dict[tuple[str, str], list[float]] = {}
    out = []
    for e in events:
        exp, basis = expected_of(e)
        surprise = round(float(e.actual) - exp, 4) if exp is not None else None
        hist = past.setdefault((e.kind, basis), [])
        z = None
        sd = scale(hist[-WINDOW:]) if surprise is not None else None
        if sd:
            z = round(surprise / sd, 2)
        size = None if z is None else "big" if abs(z) >= BIG_Z else "notable" if abs(z) >= NOTABLE_Z else "small"
        m = meta.get(e.kind, {})
        out.append({"id": e.id, "kind": e.kind, "label": m.get("label", e.kind), "unit": m.get("unit", ""), "title": e.title,
                    "date": e.date.isoformat(), "at": e.at.isoformat() if e.at else None, "actual": float(e.actual),
                    "previous": None if e.previous is None else float(e.previous), "forecast": None if e.forecast is None else float(e.forecast),
                    "expected": exp, "basis": basis, "surprise": surprise, "z": z, "size": size, "n_history": min(len(hist), WINDOW),
                    "source": e.source})
        if surprise is not None:
            hist.append(surprise)
    return out


def recent(s: Session, days: int = 120, today: date | None = None) -> list[dict[str, Any]]:
    since = ((today or date.today()) - timedelta(days=days)).isoformat()
    return [r for r in reversed(scored(_released(s))) if r["date"] >= since]


def upcoming(s: Session, days: int = 45) -> list[dict[str, Any]]:
    today = date.today()
    meta = info()
    meta = {**meta, "imf_sched": {"label": "IMF board meeting"}}       # an announced board date (lk_imf)
    rows = s.scalars(select(RateEvent).where(RateEvent.actual.is_(None), RateEvent.kind.in_(list(meta)), RateEvent.date >= today,
                                             RateEvent.date <= today + timedelta(days=days)).order_by(RateEvent.date))
    return [{"id": e.id, "kind": e.kind, "label": meta.get(e.kind, {}).get("label", e.title), "date": e.date.isoformat(),
             "at": e.at.isoformat() if e.at else None, "previous": e.previous, "forecast": e.forecast,
             "basis": "consensus" if e.forecast is not None else "previous"} for e in rows]


# ---------------------------------------------------------------- words and alerts
def _fmt(v: float | None, unit: str) -> str:
    if v is None:
        return "–"
    if unit.startswith("USD"):
        return f"{v:,.0f} {unit}" if abs(v) >= 100 else f"{v:,.1f} {unit}"
    if unit == "index":
        return f"{v:,.1f}"
    return f"{v:+.1f}%" if "y/y" in unit else f"{v:.2f}%"


def words(r: dict[str, Any]) -> str:
    u = r["unit"]
    head = f"{r['title'] if r['kind'] not in CAL_INFO else r['label']}: {_fmt(r['actual'], u)}"
    if r["basis"] == "consensus":
        tail = f", expected {_fmt(r['expected'], u)} (consensus), previous {_fmt(r['previous'], u)}"
    else:
        tail = f", previous {_fmt(r['previous'], u)}"
    if r["surprise"] is not None:
        diff = r["surprise"]
        unit = "" if u in ("index",) or u.startswith("USD") else " pts"
        tail += f" ({'+' if diff >= 0 else ''}{diff:,.2f}{unit} {'vs consensus' if r['basis'] == 'consensus' else 'vs previous'}"
        tail += f"; {r['size']} for this release, z {r['z']:+.1f})" if r["z"] is not None else ")"
    return head + tail + "."


def alert(new: list[dict[str, Any]]) -> dict[str, Any]:
    """Inbox (and Telegram for big surprises) for releases just found by lk_econ.update. Goes out under the Sri Lanka rates
    alert (UserAlert kind "rates"), whose Telegram setting decides: big = only big surprises, all = every release."""
    from . import rates_alerts
    ids = {x["id"] for x in new}
    recent_cut = (date.today() - timedelta(days=3)).isoformat()
    with SessionLocal() as s:
        rows = [r for r in scored(_released(s)) if r["id"] in ids and r["date"] >= recent_cut]
    items = [item(r) for r in rows]
    return rates_alerts.send(items)


def item(r: dict[str, Any]) -> dict[str, Any]:
    big = r["size"] == "big"
    return {"kind": "rates", "symbol": None, "inbox": words(r), "key": f"rates:release:{r['id']}", "tg_level": "big" if big else "routine",
            "rank": 75 if big else 40, "data": {"type": "release", "release": r["kind"], "actual": r["actual"], "expected": r["expected"],
                                                 "basis": r["basis"], "z": r["z"], "date": r["date"]},
            "telegram": f"📊 <b>Sri Lanka data</b> {words(r)}"}


# ---------------------------------------------------------------- the study (record only)
def study(s: Session) -> dict[str, Any]:
    """The ASPI after each surprise, grouped: above expected (z >= 1), below (z <= -1), in line. Mean and n per window."""
    from .event_lens import aspi_series, realized
    aspi = aspi_series(s)
    if aspi.empty:
        return {"rows": [], "note": "no ASPI history"}
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in scored(_released(s)):
        if r["z"] is None:
            continue
        when = (datetime.fromisoformat(r["at"]) + timedelta(hours=5, minutes=30)) if r["at"] else datetime.combine(date.fromisoformat(r["date"]), datetime.min.time())
        got = realized(aspi, pd.Series(dtype=float), when, timed=r["at"] is not None)
        if not got:
            continue
        side = "above" if r["z"] >= NOTABLE_Z else "below" if r["z"] <= -NOTABLE_Z else "in line"
        groups.setdefault((r["kind"], side), []).append(got)
    meta = info()
    rows = []
    for (kind, side), xs in sorted(groups.items()):
        row: dict[str, Any] = {"kind": kind, "label": meta.get(kind, {}).get("label", kind), "side": side, "n": len(xs)}
        for k in ("r0", "r5", "r20"):
            vals = [x[k] for x in xs if k in x]
            row[k] = round(sum(vals) / len(vals), 2) if vals else None
            row[f"n_{k}"] = len(vals)
        rows.append(row)
    return {"rows": rows, "note": ("What the ASPI did after each release, from the close before the first session that could react: "
                                   "that session (r0), 5 and 20 sessions. Surprises are against the consensus where TradingView has one "
                                   "(CCPI and decisions since 2025), else against the previous figure. Small samples since 2022: "
                                   "a record, not a rule; nothing in the app uses it.")}
