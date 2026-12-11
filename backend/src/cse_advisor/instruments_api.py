"""Routes for indices, currencies and commodities as securities (instruments.py): /api/sec/... Shared data, like the CSE's:
anyone signed in reads them."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from . import instruments as I
from .auth import User, current_user
from .db import SessionLocal

router = APIRouter()


def _code(code: str) -> str:
    c = I.code_of(code)
    if c is None:
        raise HTTPException(404, f"{code}: not an index, currency or commodity the app follows")
    return c


@router.get("/api/sec")
def sec_list(_: User = Depends(current_user)) -> dict[str, Any]:
    """Every instrument with its last stored close and day change (no network)."""
    rows = []
    with SessionLocal() as s:
        for c in I.REGISTRY:
            d = I.describe(c)
            df = I.daily(s, c)
            if not df.empty:
                last = float(df["close"].iloc[-1])
                prev = float(df["close"].iloc[-2]) if len(df) > 1 else None
                d.update(close=last, date=str(df.index[-1].date()), change_pct=(last / prev - 1) * 100 if prev else None)
            rows.append(d)
    return {"rows": rows, "aliases": I.ALIASES, "yellow": I.YELLOW}


@router.get("/api/sec/{code}")
def sec_one(code: str, _: User = Depends(current_user)) -> dict[str, Any]:
    c = _code(code)
    I.ensure(c)                                           # the first visit before the evening run: fetch its history now
    with SessionLocal() as s:
        out = I.describe(c)
        out["quote"] = I.quote(s, c)
        out["stats"] = I.stats(I.daily(s, c))
        out["link"] = I.link_text(c)
        out["market"] = I.market_today(s) if c == "ASPI" else None
    return out


@router.get("/api/sec/{code}/candles")
def sec_candles(code: str, tf: str = "1D", _: User = Depends(current_user)) -> dict[str, Any]:
    from .engine import frame_chart, weekly_bars
    from .globalstocks import INTRA_MINUTES, intraday_bars
    c = _code(code)
    tv = I.REGISTRY[c].get("tv")
    if tf in ("1D", "1W"):
        I.ensure(c)
        with SessionLocal() as s:
            raw = I.daily(s, c)
        if tf == "1W" and not raw.empty:
            raw = weekly_bars(raw)
    elif tf in INTRA_MINUTES:
        if not tv:
            raise HTTPException(400, f"{c} is a monthly or derived series: daily and weekly charts only")
        raw = intraday_bars(tv, tf)
    else:
        raise HTTPException(400, "unknown timeframe")
    if raw.empty:
        return {"symbol": I.symbol_of(c), "timeframe": tf, "bars": [], "indicators": {}, "events": [], "adjusted": True}
    return frame_chart(I.symbol_of(c), tf, raw)


@router.get("/api/sec/{code}/events")
def sec_events(code: str, tf: str = "1D", _: User = Depends(current_user)) -> dict[str, Any]:
    c = _code(code)
    with SessionLocal() as s:
        return I.events(s, c, tf)


@router.get("/api/sec/{code}/news")
def sec_news(code: str, _: User = Depends(current_user)) -> dict[str, Any]:
    c = _code(code)
    with SessionLocal() as s:
        return {"code": c, "words": I.REGISTRY[c].get("news", []), "items": I.news(s, c)}
