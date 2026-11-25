"""Routes for DRV (sector drivers), FX (currencies and commodities) and PARK (where to keep money)."""
from __future__ import annotations

import threading
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from . import drivers, fxcom, park
from .auth import User, current_user, require_admin
from .db import MacroDaily, MarketClose, SessionLocal, UserPref

router = APIRouter()
_cache: dict[str, Any] = {"key": None, "at": 0.0, "v": None}
_lock = threading.Lock()


def _jsonable(o: Any) -> Any:
    from .engine import _jsonable as j
    return j(o)


@router.get("/api/drivers")
def drivers_view(_: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        key = (s.scalar(select(func.max(MarketClose.date))), s.scalar(select(func.count()).select_from(MacroDaily)))
        with _lock:
            if _cache["key"] == key and time.monotonic() - _cache["at"] < 1800:
                return _cache["v"]
        v = _jsonable(drivers.view(s))
    with _lock:
        _cache.update(key=key, at=time.monotonic(), v=v)
    return v


@router.post("/api/drivers/refresh")
def drivers_refresh(_: User = Depends(require_admin)) -> dict[str, Any]:
    def run() -> None:
        drivers.poll(force=True)
        fxcom.top_up()
    threading.Thread(target=run, daemon=True, name="drivers-refresh").start()
    return {"started": True}


@router.get("/api/fxcom")
def fxcom_view(_: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        return _jsonable(fxcom.view(s))


@router.get("/api/park")
def park_view(amount: float = Query(1_000_000, gt=0, lt=1e12), months: int = Query(12), u: User = Depends(current_user)) -> dict[str, Any]:
    if months not in park.TENORS:
        raise HTTPException(400, f"months must be one of {park.TENORS}")
    with SessionLocal() as s:
        return _jsonable(park.compare(s, u.uid, amount, months))


class FdIn(BaseModel):
    bank: str = Field(max_length=60)
    months: int = Field(ge=1, le=120)
    rate: float = Field(gt=0, lt=60)


class ParkRatesIn(BaseModel):
    fd: list[FdIn] = Field(default_factory=list, max_length=30)
    fund: float | None = Field(None, gt=0, lt=60)


@router.post("/api/park/rates")
def park_rates(body: ParkRatesIn, u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        s.merge(UserPref(user_id=u.uid, key=park.PREF_KEY, value={"fd": [f.model_dump() for f in body.fd], "fund": body.fund}))
    return {"ok": True}
