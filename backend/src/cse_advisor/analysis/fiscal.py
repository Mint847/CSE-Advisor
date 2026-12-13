"""The fiscal-year view of a company's quarters (Fundamentals tab, 13 Dec 2026): each fiscal year's Q1-Q4 against the
year before, the year so far against the same quarters last year and last year's total, records and streaks, and the net
margin per quarter. Built from `earnings_quarters` (TradingView's history plus each statement read as it is posted).

Display only: nothing here feeds a score, BUY/HOLD or an engine. The pace figures are arithmetic, not forecasts.
"""
from __future__ import annotations

import threading
import time
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import EarningsQuarter, ListedMeta
from .earnings import MONTHS, fy_end_month, growth, quarter_label

METRICS = ("net_income", "revenue", "eps")
METRIC_LABEL = {"net_income": "net profit", "revenue": "revenue", "eps": "EPS"}
MAX_YEARS = 8
_cache: dict[str, Any] = {"at": 0.0, "data": None}
_lock = threading.Lock()


# ---------------------------------------------------------------- fiscal calendar
def fiscal_of(p: date, fy_month: int) -> tuple[int, int]:
    """(the year the fiscal year ends in, the fiscal quarter 1-4) for a quarter ending on `p`."""
    return (p.year if p.month <= fy_month else p.year + 1), ((p.month - fy_month - 1) % 12) // 3 + 1


def fy_name(y_end: int, fy_month: int) -> str:
    return f"FY{y_end}" if fy_month == 12 else f"FY{(y_end - 1) % 100:02d}/{y_end % 100:02d}"


def quarter_months(fy_month: int) -> list[str]:
    """Each fiscal quarter's months, e.g. Apr-Jun for a March year-end."""
    return [f"{MONTHS[(fy_month + 3 * i) % 12]}-{MONTHS[(fy_month + 3 * i + 2) % 12]}" for i in range(4)]


def span_name(done: list[int]) -> str:
    """How the quarters reported so far are called: Q1, H1, 9 months."""
    n = len(done)
    return {1: "Q1", 2: "H1", 3: "9 months", 4: "the full year"}.get(n, f"{n} quarters") if done == list(range(n)) else \
        "+".join(f"Q{i + 1}" for i in done)


def rest_name(done: list[int]) -> str:
    rest = [i for i in range(4) if i not in done]
    if done == [0, 1]:
        return "H2"
    return "Q" + str(rest[0] + 1) if len(rest) == 1 else f"Q{rest[0] + 1}-Q{rest[-1] + 1}"


def money(v: float | None, metric: str) -> str:
    if v is None:
        return "–"
    if metric == "eps":
        return f"{v:,.4f}"
    a = abs(v)
    sign = "−" if v < 0 else ""
    return f"{sign}{a / 1e9:,.2f} bn" if a >= 1e9 else f"{sign}{a / 1e6:,.1f} mn" if a >= 1e6 else f"{sign}{a:,.0f}"


def pct(g: float | None) -> str:
    if g is None:
        return "n/a"
    if abs(g) >= 10:
        return "up from a very small base" if g > 0 else "down from a very small base"
    return f"{g * 100:+.1f}%".replace("-", "−")


# ---------------------------------------------------------------- the grid
def _value(q: EarningsQuarter, metric: str) -> float | None:
    return getattr(q, metric)


def grid(rows: list[EarningsQuarter], fy_month: int, metric: str) -> dict[str, Any]:
    """Every fiscal year's Q1-Q4 (value, change on the same quarter a year before) and full-year total, newest first."""
    years: dict[int, dict[str, Any]] = {}
    for q in sorted(rows, key=lambda r: r.period_end):
        v = _value(q, metric)
        if v is None:
            continue
        y, fq = fiscal_of(q.period_end, fy_month)
        yr = years.setdefault(y, {"fy": fy_name(y, fy_month), "y_end": y, "quarters": [None] * 4})
        derived = metric == "net_income" and (q.detail or {}).get("ni_basis") == "eps_x_shares"
        yr["quarters"][fq - 1] = {"period": str(q.period_end), "label": quarter_label(q.period_end, fy_month)["label"], "value": v,
                                  "change": None, "source": q.source, "derived": derived, "unconfirmed": q.status != "verified"}
    for y, yr in years.items():
        prev = years.get(y - 1)
        for i, c in enumerate(yr["quarters"]):
            if c is not None and prev and prev["quarters"][i] is not None:
                c["change"] = growth(c["value"], prev["quarters"][i]["value"])
        yr["complete"] = all(c is not None for c in yr["quarters"])
        yr["total"] = sum(c["value"] for c in yr["quarters"]) if yr["complete"] else None
    for y, yr in years.items():
        prev = years.get(y - 1)
        yr["change"] = growth(yr["total"], prev["total"]) if prev and yr["total"] is not None and prev["total"] is not None else None
    ordered = [years[y] for y in sorted(years, reverse=True)]
    return {"metric": metric, "label": METRIC_LABEL[metric], "q_months": quarter_months(fy_month), "years": ordered[:MAX_YEARS],
            "all_years": len(ordered)}


# ---------------------------------------------------------------- the year so far
def progress(g: dict[str, Any]) -> dict[str, Any] | None:
    """The newest fiscal year so far against the same quarters last year and last year's total."""
    years, metric = g["years"], g["metric"]
    if not years:
        return None
    cur = years[0]
    prev = years[1] if len(years) > 1 and years[1]["y_end"] == cur["y_end"] - 1 else None
    done = [i for i, c in enumerate(cur["quarters"]) if c is not None]
    n = len(done)
    ytd = sum(cur["quarters"][i]["value"] for i in done)
    out: dict[str, Any] = {"fy": cur["fy"], "quarters_done": n, "done": [i + 1 for i in done], "span": span_name(done), "ytd": ytd,
                           "gaps": done != list(range(n)), "last_fy": prev["fy"] if prev else None, "ly_same": None, "change": None,
                           "ly_total": None, "of_last": None, "needs": None, "ly_rest": None, "needs_vs_ly_rest": None,
                           "pace_seasonal": None, "pace_simple": ytd * 4 / n if 0 < n < 4 else None, "status": None, "text": []}
    if prev is None:
        out["text"].append(f"{cur['fy']} so far ({out['span']}): {money(ytd, metric)}. No earlier year to compare with.")
        return out
    same = [prev["quarters"][i] for i in done]
    ly_same = sum(c["value"] for c in same) if all(c is not None for c in same) else None
    ly_total = prev["total"]
    out.update(ly_same=ly_same, ly_total=ly_total, change=growth(ytd, ly_same))
    word = METRIC_LABEL[metric]
    if n == 4:                                                 # the year is complete: the final comparison
        out["status"] = "complete"
        if ly_total is not None:
            out["text"].append(f"{cur['fy']} complete: {word} {money(ytd, metric)} against {money(ly_total, metric)} in {prev['fy']} ({pct(out['change'])}).")
        return out
    if ly_same is not None:
        ahead = ytd >= ly_same
        out["status"] = "ahead" if ahead else "behind"
        out["text"].append(f"{'Ahead of' if ahead else 'Behind'} last year's pace: {out['span']} {word} {money(ytd, metric)} against "
                           f"{money(ly_same, metric)} in the same quarters of {prev['fy']} ({pct(out['change'])}).")
    if ly_total is not None:
        out["needs"] = ly_total - ytd
        rest = [prev["quarters"][i]["value"] for i in range(4) if i not in done]
        out["ly_rest"] = sum(rest)
        if ly_total > 0:
            out["of_last"] = ytd / ly_total
        if out["needs"] <= 0:
            out["status"] = "beaten"
            out["text"].append(f"Already above all of {prev['fy']} ({money(ly_total, metric)}) with {4 - n} quarter{'s' if 4 - n > 1 else ''} to go.")
        else:
            if out["ly_rest"] > 0:
                out["needs_vs_ly_rest"] = out["needs"] / out["ly_rest"]
            r = out["needs_vs_ly_rest"]
            how = "" if r is None else (f", {abs(r - 1) * 100:.0f}% {'more' if r >= 1 else 'less'} than {prev['fy']}'s {rest_name(done)}"
                                        f" ({money(out['ly_rest'], metric)})")
            out["text"].append(f"To beat {prev['fy']}'s {money(ly_total, metric)}, {rest_name(done)} needs {money(out['needs'], metric)}{how}.")
        if ly_same is not None and ly_same > 0 and ly_total > 0 and ytd > 0:
            out["pace_seasonal"] = ytd / (ly_same / ly_total)  # last year's split of the year between these quarters and the rest
        if ly_total <= 0:
            out["text"].append(f"{prev['fy']} was a loss, so percentages against it say little.")
    return out


# ---------------------------------------------------------------- records and streaks
def records(g: dict[str, Any], all_rows: list[EarningsQuarter], fy_month: int) -> dict[str, Any] | None:
    metric = g["metric"]
    full = grid(all_rows, fy_month, metric) if g["all_years"] > len(g["years"]) else g
    cells = [c for yr in reversed(full["years"]) for c in yr["quarters"] if c is not None]
    cells.sort(key=lambda c: c["period"])
    if len(cells) < 2:
        return None
    latest = cells[-1]
    best = max(cells, key=lambda c: c["value"])
    rank = 1 + sum(1 for c in cells if c["value"] > latest["value"])
    fq = fiscal_of(date.fromisoformat(latest["period"]), fy_month)[1]
    same_q = [yr["quarters"][fq - 1] for yr in full["years"] if yr["quarters"][fq - 1] is not None]
    best_same = max(same_q, key=lambda c: c["value"])
    complete = [yr for yr in full["years"] if yr["total"] is not None]
    best_year = max(complete, key=lambda yr: yr["total"]) if complete else None
    changes = [c["change"] for c in cells if c["change"] is not None]
    up = 0
    for ch in reversed(changes):
        if ch <= 0:
            break
        up += 1
    down = 0
    for ch in reversed(changes):
        if ch >= 0:
            break
        down += 1
    last8 = changes[-8:]
    return {"metric": metric, "since": cells[0]["label"], "quarters": len(cells),
            "record_quarter": {"label": best["label"], "value": best["value"], "is_latest": best is latest},
            "latest": {"label": latest["label"], "value": latest["value"], "rank": rank, "of": len(cells)},
            "best_same_quarter": {"label": best_same["label"], "value": best_same["value"], "is_latest": best_same is latest, "fq": fq, "of": len(same_q)},
            "record_year": {"fy": best_year["fy"], "value": best_year["total"], "is_latest": best_year is complete[0]} if best_year else None,
            "streak_up": up, "streak_down": down, "grew_last8": sum(1 for c in last8 if c > 0), "last8_of": len(last8)}


# ---------------------------------------------------------------- margins
def margins(rows: list[EarningsQuarter], fy_month: int, lender: bool) -> dict[str, Any] | None:
    pts = [{"period": str(q.period_end), "label": quarter_label(q.period_end, fy_month)["label"], "margin": q.net_income / q.revenue * 100,
            "derived": (q.detail or {}).get("ni_basis") == "eps_x_shares"}
           for q in sorted(rows, key=lambda r: r.period_end) if q.net_income is not None and q.revenue and q.revenue > 0][-32:]
    if len(pts) < 4:
        return None
    vals = [p["margin"] for p in pts]
    avg = sum(vals) / len(vals)
    best, worst = max(pts, key=lambda p: p["margin"]), min(pts, key=lambda p: p["margin"])
    latest = pts[-1]
    ago = f"{int(latest['period'][:4]) - 1}{latest['period'][4:7]}"           # the same quarter a year before (yyyy-mm)
    year_ago = next((p["margin"] for p in pts if p["period"][:7] == ago), None)
    return {"points": pts, "average": avg, "latest": latest["margin"], "latest_label": latest["label"], "vs_average_pp": latest["margin"] - avg,
            "year_ago": year_ago, "best": {"label": best["label"], "margin": best["margin"]}, "worst": {"label": worst["label"], "margin": worst["margin"]},
            "note": ("A bank or finance company: its revenue is mostly interest income, so its margin is best compared with its own past, "
                     "not with other kinds of company.") if lender else None}


# ---------------------------------------------------------------- the whole view
def _lender(s: Session, symbol: str) -> bool:
    from .cashflow import profile_of
    meta = s.get(ListedMeta, symbol)
    return profile_of(meta.industry if meta else None, meta.sector if meta else None, symbol) == "lender"


def view(s: Session, symbol: str) -> dict[str, Any]:
    rows = list(s.scalars(select(EarningsQuarter).where(EarningsQuarter.symbol == symbol).order_by(EarningsQuarter.period_end)))
    fy_m, found = fy_end_month(s, symbol)
    out: dict[str, Any] = {"symbol": symbol, "fy_end_month": fy_m, "fy_assumed": not found, "quarters": len(rows),
                           "q_months": quarter_months(fy_m), "metrics": {}, "margins": None, "data_notes": []}
    if len(rows) < 2:
        out["reason"] = "fewer than two quarters are known"
        return out
    for m in METRICS:
        g = grid(rows, fy_m, m)
        out["metrics"][m] = {"grid": g, "progress": progress(g), "records": records(g, rows, fy_m)}
    out["margins"] = margins(rows, fy_m, _lender(s, symbol))
    out["data_notes"] = [f"{quarter_label(q.period_end, fy_m)['label']}: {(q.detail or {}).get('ni_note') or 'net profit worked out from EPS x shares'}"
                         for q in rows[-12:] if (q.detail or {}).get("ni_basis") == "eps_x_shares"]
    if not found:
        out["data_notes"].append("The financial year end was not found in the company's annual reports: March is assumed.")
    return out


def bulk(s: Session, max_age: float = 900) -> dict[str, dict[str, Any]]:
    """Every company's net-profit year so far, for the screener (cached for 15 minutes)."""
    with _lock:
        if _cache["data"] is not None and time.time() - _cache["at"] < max_age:
            return _cache["data"]
    by: dict[str, list[EarningsQuarter]] = {}
    for q in s.scalars(select(EarningsQuarter).where(EarningsQuarter.net_income.is_not(None)).order_by(EarningsQuarter.period_end)):
        by.setdefault(q.symbol, []).append(q)
    out: dict[str, dict[str, Any]] = {}
    for sym, rows in by.items():
        if len(rows) < 5:
            continue
        fy_m, _ = fy_end_month(s, sym)
        p = progress(grid(rows, fy_m, "net_income"))
        if p is None or p["quarters_done"] == 4 or p["ly_same"] is None:
            continue
        out[sym] = {"fy": p["fy"], "quarters": p["quarters_done"], "ytd_change": p["change"], "of_last": p["of_last"],
                    "needs_vs_ly_rest": p["needs_vs_ly_rest"], "beaten": p["status"] == "beaten"}
    with _lock:
        _cache.update(at=time.time(), data=out)
    return out
