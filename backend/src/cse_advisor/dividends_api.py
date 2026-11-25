"""Routes for DVD (dividends across the market), one stock's dividend history, PORT income, and the cash ledger."""
from __future__ import annotations

import threading
import time
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from . import accounts, dividends as D, income
from .auth import User, current_user, require_admin
from .db import CashMove, CorpEvent, DividendReceipt, MarketClose, Preference, SessionLocal

router = APIRouter()
_cache: dict[str, Any] = {"key": None, "at": 0.0, "v": None}
_cache_lock = threading.Lock()


def _jsonable(o: Any) -> Any:
    from .engine import _jsonable as j
    return j(o)


def _market(s) -> dict[str, Any]:
    """The ranking and the market-wide XD study: the same for everyone, cached until new events or prices arrive."""
    key = (s.scalar(select(func.count()).select_from(CorpEvent)), s.scalar(select(func.max(MarketClose.date))), date.today())
    with _cache_lock:
        if _cache["key"] == key and time.monotonic() - _cache["at"] < 1800:
            return _cache["v"]
    v = {"ranking": D.ranking(s), "study": D.xd_study(s)}
    with _cache_lock:
        _cache.update(key=key, at=time.monotonic(), v=v)
    return v


@router.get("/api/dividends")
def dividends(days: int = Query(60, ge=7, le=180), u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        mine = accounts.user_symbols(s, u.uid)
        st = D.backfill_state(s)
        polled = s.get(Preference, "corp_events_polled")
        n_div = s.scalar(select(func.count()).select_from(CorpEvent).where(CorpEvent.kind == "cash_dividend")) or 0
        total = len(D.symbol_map(D.listed_symbols(s)))
        return _jsonable({"upcoming": D.upcoming(s, days=days, mine=mine), **_market(s), "days": days, "tax_pct": D.cfg()["dividend_tax_pct"],
                          "backfill": {"done": len(st.get("done") or []), "of": total, "finished": bool(st.get("finished"))},
                          "polled": polled.value if polled else None, "dividends_stored": n_div})


@router.get("/api/dividends/{symbol}")
def dividend_history(symbol: str, _: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        other = [{"kind": e.kind, "category": e.category, "announced": e.announced, "xd": e.xd, "label": e.label, "event": e.event}
                 for e in s.scalars(select(CorpEvent).where(CorpEvent.symbol == symbol, CorpEvent.kind.in_(("scrip_dividend", "rights", "subdivision", "capitalisation", "buyback")))
                                    .order_by(CorpEvent.announced.desc()).limit(20))]
        return _jsonable({"symbol": symbol, "cash": D.cash_dividends(s, symbol)[::-1], "other": other, "study": D.xd_study(s, symbol)})


@router.post("/api/dividends/refresh")
def refresh(_: User = Depends(require_admin)) -> dict[str, Any]:
    def run() -> None:
        D.poll_recent()
        D.backfill()
    threading.Thread(target=run, daemon=True, name="dividends-refresh").start()
    return {"started": True}


# ---------------------------------------------------------------- PORT income
@router.get("/api/income")
def income_view(u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        return _jsonable(income.summary(s, u.uid))


class ReceiptIn(BaseModel):
    symbol: str
    xd: date
    status: Literal["received", "not_received", "clear"]
    amount: float | None = Field(None, ge=0)
    note: str | None = Field(None, max_length=200)


@router.post("/api/income/receipt")
def receipt(body: ReceiptIn, u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        r = s.scalar(select(DividendReceipt).where(DividendReceipt.user_id == u.uid, DividendReceipt.symbol == body.symbol, DividendReceipt.xd == body.xd))
        if body.status == "clear":
            if r is not None:
                s.delete(r)
            return {"ok": True}
        if r is None:
            r = DividendReceipt(user_id=u.uid, symbol=body.symbol, xd=body.xd, status=body.status)
            s.add(r)
        r.status, r.amount, r.note = body.status, body.amount, body.note
    return {"ok": True}


class CashIn(BaseModel):
    date: date
    kind: Literal["deposit", "withdrawal"]
    amount: float = Field(gt=0, lt=1e12)
    note: str | None = Field(None, max_length=200)


@router.post("/api/cash")
def cash_add(body: CashIn, u: User = Depends(current_user)) -> dict[str, Any]:
    if body.date > date.today():
        raise HTTPException(400, "The date can't be in the future")
    with SessionLocal.begin() as s:
        s.add(CashMove(user_id=u.uid, date=body.date, kind=body.kind, amount=body.amount, note=body.note))
    return {"ok": True}


@router.delete("/api/cash/{mid}")
def cash_delete(mid: int, u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        m = s.get(CashMove, mid)
        if m is None or m.user_id != u.uid:
            raise HTTPException(404, "Not found")
        s.delete(m)
    return {"ok": True}
