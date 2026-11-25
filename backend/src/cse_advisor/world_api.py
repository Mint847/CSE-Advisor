"""Routes for the GLB extras: the world earnings card (EARN), filings and fundamentals (FIL), the report calendar and the
IPO section. Shared data like the rest of GLB: anyone signed in reads it, the admin edits the IPO watch list."""
from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select

from . import ipo_watch, world_earnings, world_filings
from .auth import User, current_user, require_admin
from .db import GlobalStock, IpoWatch, SessionLocal

router = APIRouter()


def _jsonable(o: Any) -> Any:
    from .engine import _jsonable as j
    return j(o)


@router.get("/api/global/calendar")
def world_calendar(days: int = Query(14, ge=1, le=90), _: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        return _jsonable({"rows": world_earnings.calendar(s, days)})


@router.get("/api/global/markets")
def world_markets_board(set: str = Query("list", pattern="^(list|major)$"), _: User = Depends(current_user)) -> dict[str, Any]:
    """Open / closed for each market behind the GLB list, or (set=major) the major world markets plus the CSE with each
    one's session times for the page's ticking timers (worked out from trading hours; no network call)."""
    from datetime import datetime, timezone
    from . import world_markets
    from .globalstocks import split
    if set == "major":
        return {"now": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"), "markets": world_markets.major_board()}
    with SessionLocal() as s:
        exchanges = [split(g.symbol)[0] for g in s.scalars(select(GlobalStock))]
    return {"markets": world_markets.board(exchanges or ["NASDAQ"])}


@router.get("/api/global/ipos")
def ipos(_: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        ipo_watch.seed_watch(s)
    with SessionLocal() as s:
        return _jsonable(ipo_watch.listing(s))


class WatchIn(BaseModel):
    name: str


@router.post("/api/global/ipos/watch")
def ipo_watch_add(body: WatchIn, _: User = Depends(require_admin)) -> dict[str, Any]:
    name = " ".join(body.name.split())[:120]
    if len(name) < 2:
        raise HTTPException(400, "Type a company name, e.g. OpenAI")
    with SessionLocal.begin() as s:
        if any(w.name.lower() == name.lower() for w in s.scalars(select(IpoWatch))):
            raise HTTPException(400, f"{name} is already on the watch list")
        s.add(IpoWatch(name=name))
    threading.Thread(target=ipo_watch.read_sec, kwargs={"names": [name]}, daemon=True, name="ipo-sec-one").start()
    return {"ok": True, "name": name}


@router.delete("/api/global/ipos/watch/{wid}")
def ipo_watch_delete(wid: int, _: User = Depends(require_admin)) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        w = s.get(IpoWatch, wid)
        if w is None:
            raise HTTPException(404, "Not on the watch list")
        s.delete(w)
    return {"ok": True}


@router.post("/api/global/ipos/run")
def ipo_run(_: User = Depends(require_admin)) -> dict[str, Any]:
    return _jsonable(ipo_watch.poll(force=True))


@router.get("/api/global/{symbol}/earnings")
def world_earnings_card(symbol: str, pe: list[float] = Query(default=[]), _: User = Depends(current_user)) -> dict[str, Any]:
    from .globalstocks import quotes
    with SessionLocal() as s:
        if s.get(GlobalStock, symbol) is None:
            raise HTTPException(404, "Not on the world list")
    try:
        price = (quotes([symbol]).get(symbol) or {}).get("close")
    except Exception:  # noqa: BLE001
        price = None
    with SessionLocal() as s:
        return _jsonable(world_earnings.snapshot(s, symbol, price, pe[:3]))


@router.get("/api/global/{symbol}/filings")
def world_filings_view(symbol: str, _: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        if s.get(GlobalStock, symbol) is None:
            raise HTTPException(404, "Not on the world list")
        return _jsonable(world_filings.view(s, symbol))
