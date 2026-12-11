"""Routes for Sri Lanka's economy beyond rates (Phase C): releases and surprises, the indicators, liquidity and valuation,
fuel / power / tax. Shared data: anyone signed in reads it; refreshing is the admin's."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from . import admin_prices, lk_econ, lk_imf, lk_isb, lk_rates, lk_ratings, releases
from .auth import User, current_user, require_admin
from .db import MarketDaily, SessionLocal

router = APIRouter()

INDICATORS = ("LKGDPYY", "LKGDPA", "LKGDPMAN", "LKGDPC", "LKIPYY", "LKMPRYY", "LKBCOI", "LKCIR", "LKFI", "LKUR",
              "LKCA", "LKED", "LKGBP", "LKM0")
TAXES = ("LKCTR", "LKSTR", "LKPITR")


def _pts(rows: list[tuple[date, float]], n: int | None = None) -> list[list[Any]]:
    rows = rows[-n:] if n else rows
    return [[d.isoformat(), round(v, 4)] for d, v in rows]


def valuation(s) -> dict[str, Any]:
    """The ASPI's earnings yield (100 / market P/E, cse.lk) against the 12-month T-bill: what shares earn on their price
    against what the government pays. Builds forward from the P/E the app records each session."""
    pe = [(d, float(v)) for d, v in s.execute(select(MarketDaily.date, MarketDaily.per).where(MarketDaily.per.is_not(None), MarketDaily.per > 0)
                                              .order_by(MarketDaily.date))]
    pts = []
    for d, p in pe:
        tb = lk_rates.value_on_or_before(s, lk_rates.BILLS[12], d)
        if tb is None:
            continue
        ey = 100.0 / p
        pts.append({"date": d.isoformat(), "pe": round(p, 2), "ey": round(ey, 2), "tbill": round(tb[1], 2), "spread": round(ey - tb[1], 2)})
    last = pts[-1] if pts else None
    if last:
        last = {**last, "text": (f"Shares earn {last['ey']:.1f}% on their price (P/E {last['pe']:.1f}) against {last['tbill']:.2f}% on a 12-month bill: "
                                 + ("shares yield more than the bill." if last["spread"] > 0 else "the bill pays more than shares earn."))}
    return {"points": pts, "last": last, "since": pts[0]["date"] if pts else None,
            "note": "Recorded from the market P/E cse.lk publishes each session, so the history starts when the app began recording it. "
                    "A higher earnings yield than the bill is not a buy signal: earnings can fall, and the bill is certain."}


def liquidity(s) -> dict[str, Any]:
    since = date.today() - timedelta(days=730)
    pick = lambda code, d=since: _pts(lk_econ.points(s, code, d))  # noqa: E731
    return {"excess": pick("lk_liq"), "call": pick("lk_callrate"), "interbank": _pts(lk_econ.points(s, "lk_interbank")),
            "srr": pick("lk_crr", date.today() - timedelta(days=3650)), "slfr": pick("lk_slfr", date.today() - timedelta(days=3650)),
            "opr": pick(lk_rates.OPR, date.today() - timedelta(days=3650)),
            "m0": lk_econ.latest(s, "LKM0"),
            "note": "Excess liquidity and the call money rate are read from EconomyNext's articles when they state a level, so the points "
                    "are irregular. TradingView's interbank rate stops in February 2024."}


@router.get("/api/econ")
def econ(_: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        return {
            "releases": releases.recent(s, days=180),
            "upcoming": releases.upcoming(s),
            "indicators": [x for x in (lk_econ.latest(s, sym) for sym in INDICATORS) if x],
            "taxes": [x for x in (lk_econ.latest(s, sym) for sym in TAXES) if x],
            "liquidity": liquidity(s),
            "valuation": valuation(s),
            "admin": admin_prices.summary(s),
            "imf": lk_imf.status(s),
            "isb": lk_isb.view(s),
            "ratings": lk_ratings.view(s)["latest"],
            "surprise_note": ("Expected = TradingView's consensus where it has one (CCPI inflation and the policy rate, since 2025); otherwise "
                              f"the previous figure, marked 'vs previous'. The z-score compares the surprise with that release's earlier "
                              f"surprises (from {releases.MIN_HISTORY} of them); big = {releases.BIG_Z} or more."),
        }


@router.get("/api/econ/study")
def econ_study(_: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        return releases.study(s)


@router.post("/api/econ/refresh")
def econ_refresh(_: User = Depends(require_admin)) -> dict[str, Any]:
    return {"series": lk_econ.update(), "calendar": lk_econ.backfill_calendar(force=True), "prices": admin_prices.scan_headlines(since_days=30),
            "imf": lk_imf.scan_headlines(days=30), "isb": lk_isb.update(alert=False)}


class NextReview(BaseModel):
    day: date | None = None
    note: str | None = None


@router.post("/api/econ/imf/next")
def imf_next(body: NextReview, _: User = Depends(require_admin)) -> dict[str, Any]:
    """The admin sets the next IMF review date (or clears it: back to the announced date or the estimate)."""
    return lk_imf.set_next(body.day, body.note)


@router.delete("/api/econ/imf/{rid:path}")
def imf_hide(rid: str, _: User = Depends(require_admin)) -> dict[str, Any]:
    out = lk_imf.hide(rid)
    if not out["ok"]:
        raise HTTPException(404, "no such IMF event")
    return out


@router.get("/api/eco")
def eco_page(_: User = Depends(current_user)) -> dict[str, Any]:
    """ECO: the headline tiles and the measured links (the releases, IMF and bonds come from /api/econ)."""
    from . import eco
    with SessionLocal() as s:
        return {"tiles": eco.tiles(s), "links": eco.links(), "ratings": lk_ratings.view(s)["history"][:20], "asof": date.today().isoformat()}
