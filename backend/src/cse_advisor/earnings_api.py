"""Routes for the earnings card (DES tab), typed-in EPS, and the Results page (RES). Display and alerts only."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from .auth import User, current_user, require_admin
from .db import EarningsQuarter, SessionLocal

router = APIRouter()


def _live_price(symbol: str) -> float | None:
    """Today's last trade while the live feed is running (it polls only during market hours)."""
    from .live import today_price
    return today_price(symbol)


@router.get("/api/stocks/{symbol}/fiscal")
def stock_fiscal(symbol: str, _: User = Depends(current_user)) -> dict[str, Any]:
    """The fiscal-year view on the Fundamentals tab: Q1-Q4 by fiscal year, the year so far, records, margins."""
    from .analysis import fiscal
    from .engine import _jsonable
    with SessionLocal() as s:
        return _jsonable(fiscal.view(s, symbol.upper()))


@router.get("/api/stocks/{symbol}/earnings")
def stock_earnings(symbol: str, pe: list[float] = Query(default=[]), _: User = Depends(current_user)) -> dict[str, Any]:
    from .analysis import earnings
    from .engine import _jsonable
    with SessionLocal() as s:
        return _jsonable(earnings.snapshot(s, symbol.upper(), _live_price(symbol.upper()), [x for x in pe if 0 < x < 1000][:3]))


class QuarterIn(BaseModel):
    period_end: date
    eps: float = Field(ge=-1e6, le=1e6)
    note: str | None = Field(default=None, max_length=200)


@router.put("/api/stocks/{symbol}/earnings/quarter")
def set_quarter(symbol: str, body: QuarterIn, _: User = Depends(current_user)) -> dict[str, Any]:
    """Type in a quarter's EPS (e.g. from a scanned statement). It is used as checked and never overwritten by the feeds."""
    from .analysis.eps_reader import q_back
    if q_back(body.period_end, 0) != body.period_end:
        raise HTTPException(400, "period_end must be a quarter end (31 Mar, 30 Jun, 30 Sep or 31 Dec)")
    if body.period_end > date.today():
        raise HTTPException(400, "that quarter has not ended yet")
    with SessionLocal.begin() as s:
        sym = symbol.upper()
        q = s.scalar(select(EarningsQuarter).where(EarningsQuarter.symbol == sym, EarningsQuarter.period_end == body.period_end))
        q = q or EarningsQuarter(symbol=sym, period_end=body.period_end)
        prev = q.eps
        q.eps, q.source, q.status, q.updated_at = body.eps, "manual", "verified", datetime.utcnow()
        q.check = ("typed in" + (f" (was {prev:g})" if prev is not None and prev != body.eps else "") + (f": {body.note}" if body.note else ""))[:300]
        s.add(q)
    return {"ok": True}


@router.delete("/api/stocks/{symbol}/earnings/quarter")
def clear_quarter(symbol: str, period_end: date, _: User = Depends(current_user)) -> dict[str, Any]:
    """Remove a typed-in figure; the next TradingView refresh fills the quarter again."""
    with SessionLocal.begin() as s:
        q = s.scalar(select(EarningsQuarter).where(EarningsQuarter.symbol == symbol.upper(), EarningsQuarter.period_end == period_end))
        if q is None or q.source != "manual":
            raise HTTPException(404, "no typed-in figure for that quarter")
        s.delete(q)
    from . import earnings_data
    try:
        earnings_data.tv_top_up(0)
    except Exception:
        pass
    return {"ok": True}


# ------------------------------------------------------------------ RES: every statement posted lately, whole market
_res_cache: dict[str, Any] = {}


@router.get("/api/results")
def results(days: int = Query(14, ge=1, le=120), u: User = Depends(current_user)) -> dict[str, Any]:
    """Statements posted in the last `days`, one row per company and quarter, with the card figures, the signal and the price
    move since. `mine` marks the stocks on your lists or in your portfolio."""
    import time
    from sqlalchemy import func
    from . import accounts, earnings_data
    from .analysis import earnings
    from .db import EarningsCompany, FinancialReport, ListedMeta
    from .engine import _jsonable
    since = datetime.now() - timedelta(days=days)
    with SessionLocal() as s:
        key = (days, s.scalar(select(func.max(FinancialReport.id))), s.scalar(select(func.max(EarningsQuarter.updated_at))))
        hit = _res_cache.get("v")
        if hit and hit[0] == key and time.time() - hit[1] < 600:
            rows, due = hit[2], hit[3]
        else:
            b = earnings.bulk(s)
            names = {c.symbol: c.name for c in s.scalars(select(EarningsCompany))}
            sectors = {m.symbol: m.sector for m in s.scalars(select(ListedMeta))}
            seen: dict[tuple[str, str], dict[str, Any]] = {}
            for r in s.scalars(select(FinancialReport).where(FinancialReport.kind == "quarterly", FinancialReport.uploaded >= since)
                               .order_by(FinancialReport.uploaded)):
                p = earnings_data.report_period(r)
                if p is None:
                    continue
                k = (r.symbol, str(p))
                if k in seen:                                  # a second version (e.g. the "extractable" one): keep the first time
                    seen[k]["versions"] += 1
                    continue
                e = b.get(r.symbol) or {}
                same = e.get("period") == str(p)
                row = {"symbol": r.symbol, "name": names.get(r.symbol), "sector": sectors.get(r.symbol), "period": str(p),
                       "label": earnings.quarter_label(p)["label"], "released_at": r.uploaded.isoformat(sep=" ", timespec="minutes") if r.uploaded else None,
                       "url": earnings_data.report_url(r), "read": r.eps_status, "versions": 1,
                       **({k2: e.get(k2) for k2 in ("eps", "ttm", "fwd_ttm", "pe", "fwd_pe", "yoy_q", "qoq", "yoy_ttm", "grade", "valuation", "rank", "status")} if same else
                          {"eps": None, "status": None, "grade": None, "note": "not read yet" if r.eps_status is None else f"statement {r.eps_status}"})}
                if same and r.uploaded:
                    rx = earnings.reaction(s, r.symbol, r.uploaded)
                    if rx and rx.get("waiting"):
                        row["reaction"] = None
                        row["waiting"] = True
                    if rx and rx.get("change") is not None:
                        row["change_since"] = rx["change"]
                        row["volume_ratio"] = rx.get("volume_ratio")
                        rc = (earnings.cfg().get("reaction") or {})
                        row["reaction"] = ("NOT YET PRICED" if rx["change"] < rc.get("not_priced", 0.05) else
                                           "ALREADY MOVED" if rx["change"] >= rc.get("moved", 0.15) else "MOVING")
                        if row.get("rank") is not None:
                            row["rank"] = row["rank"] - 10 + {"NOT YET PRICED": 20, "MOVING": 10, "ALREADY MOVED": 0}[row["reaction"]]
                seen[k] = row
            rows = sorted(seen.values(), key=lambda x: x["released_at"] or "", reverse=True)
            from . import results_watch
            due = results_watch.market_due(s, date.today())
            _res_cache["v"] = (key, time.time(), rows, due)
        mine = set(accounts.user_symbols(s, u.uid))
    return _jsonable({"days": days, "currency": "LKR", "rows": [{**r, "mine": r["symbol"] in mine} for r in rows],
                      "due": [{**d, "mine": d["symbol"] in mine} for d in due]})


# ------------------------------------------------------------------ Quant Lab: does the earnings signal work on the CSE?
@router.get("/api/lab/earnings-study")
def earnings_study_view(_: User = Depends(current_user)) -> dict[str, Any]:
    from . import earnings_study
    return {"result": earnings_study.saved(), "running": earnings_study.state["running"], "progress": earnings_study.state["progress"],
            "error": earnings_study.state["error"]}


@router.post("/api/lab/earnings-study/run")
def earnings_study_run(_: User = Depends(require_admin)) -> dict[str, Any]:
    import threading
    from . import earnings_study
    if earnings_study.state["running"]:
        return {"started": False, "message": "already running"}
    threading.Thread(target=earnings_study.run, daemon=True, name="earnings-study").start()
    return {"started": True}
