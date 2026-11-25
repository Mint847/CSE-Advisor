"""Routes for INSD (director dealings and ownership changes), FLOW (crossings, foreign flow) and RV (peer comparison)."""
from __future__ import annotations

import threading
import time
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query

from . import accounts, flows, insiders, peers
from .auth import User, current_user
from .db import SessionLocal

router = APIRouter()
_study: dict[str, Any] = {"at": 0.0, "v": None}
_study_lock = threading.Lock()


def _jsonable(o: Any) -> Any:
    from .engine import _jsonable as j
    return j(o)


def _insider_study(s) -> dict[str, Any]:
    with _study_lock:
        if _study["v"] is not None and time.monotonic() - _study["at"] < 3600:
            return _study["v"]
    v = insiders.study(s)
    with _study_lock:
        _study.update(at=time.monotonic(), v=v)
    return v


@router.get("/api/insiders")
def insiders_view(days: int = Query(90, ge=7, le=365), u: User = Depends(current_user)) -> dict[str, Any]:
    today = date.today()
    with SessionLocal() as s:
        mine = accounts.user_symbols(s, u.uid)
        latest = insiders.trades(s, since=today - timedelta(days=30))
        return _jsonable({"ranking": [{**r, "mine": r["symbol"] in mine} for r in insiders.ranking(s, days, today)],
                          "latest": [{**t, "mine": t["symbol"] in mine} for t in latest[:150]],
                          "ownership": [{**o, "mine": o["symbol"] in mine} for o in insiders.ownership(s, since=today - timedelta(days=90))],
                          "study": _insider_study(s), "days": days})


@router.get("/api/insiders/{symbol}")
def insider_card(symbol: str, _: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        return _jsonable(insiders.for_symbol(s, symbol))


@router.get("/api/flows")
def flows_view(u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        mine = accounts.user_symbols(s, u.uid)
        return _jsonable({"crossings": flows.crossings(s, mine=mine), "foreign": flows.foreign(s), "unusual_mult": flows.cfg()["unusual_mult"]})


@router.get("/api/peers/{symbol}")
def peer_compare(symbol: str, _: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        return _jsonable(peers.compare(s, symbol))
