"""Routes for Sri Lanka rates: the RATES page and the MKT card (/api/rates), a refresh, the study, and the
rate-sensitive stocks (the whole table, or one stock for its DES chip)."""
from __future__ import annotations

import threading
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import lk_imf, lk_rates as L
from .auth import User, current_user, require_admin
from .db import Headline, PriceDaily, RateEvent, SessionLocal

router = APIRouter()
LABELS = {L.OPR: "Policy rate (OPR)", L.BILLS[3]: "3-month T-bill", L.BILLS[6]: "6-month T-bill", L.BILLS[12]: "12-month T-bill",
          L.BENCH[5]: "5-year bond", L.BENCH[7]: "7-year bond", L.BENCH[10]: "10-year bond", L.CPI: "CCPI inflation"}


def _jsonable(o: Any) -> Any:
    from .engine import _jsonable as j
    return j(o)


def _change_bp(s, code: str, back: date) -> float | None:
    now, then = L.last(s, code), L.value_on_or_before(s, code, back)
    if not now or not then or then[0] >= now[0]:
        return None
    return round((now[1] - then[1]) * 100, 1)


def _ev(e: RateEvent | None) -> dict[str, Any] | None:
    if e is None:
        return None
    out = {"id": e.id, "kind": e.kind, "date": str(e.date), "at": e.at.isoformat() + "Z" if e.at else None, "title": L.KIND_LABEL.get(e.kind, e.title),
           "actual": e.actual, "previous": e.previous, "forecast": e.forecast, "days": (e.date - date.today()).days}
    if e.kind == "decision" and e.actual is not None:
        out.update(L.decision_words(e.actual, e.previous, e.forecast))
    return out


def _mine_since(s, uid: str, since: date) -> list[dict[str, Any]]:
    from . import accounts
    out = []
    for sym in sorted(accounts.user_symbols(s, uid))[:60]:
        base = s.scalar(select(PriceDaily.close).where(PriceDaily.symbol == sym, PriceDaily.date < since).order_by(PriceDaily.date.desc()).limit(1))
        now = s.execute(select(PriceDaily.date, PriceDaily.close).where(PriceDaily.symbol == sym).order_by(PriceDaily.date.desc()).limit(1)).first()
        if base and now and now[0] >= since:
            out.append({"symbol": sym, "change": now[1] / base - 1, "as_of": str(now[0])})
    return sorted(out, key=lambda x: x["change"])


@router.get("/api/rates")
def rates(years: int = Query(2, ge=1, le=25), u: User = Depends(current_user)) -> dict[str, Any]:
    from .news_feeds import macro_theme
    from .rates_study import saved
    today = date.today()
    since = today - timedelta(days=365 * years)
    with SessionLocal() as s:
        last_dec, nxt = L.last_decision(s), L.next_decision(s)
        opr, cpi = L.last(s, L.OPR), L.last(s, L.CPI)
        fx = L.last(s, "usdlkr")
        table = []
        for code in (L.OPR, L.BILLS[3], L.BILLS[6], L.BILLS[12], L.BENCH[5], L.BENCH[7], L.BENCH[10]):
            v = L.last(s, code)
            if v is None:
                continue
            table.append({"code": code, "label": LABELS[code], "value": v[1], "as_of": str(v[0]), "d1": _change_bp(s, code, v[0] - timedelta(days=1)),
                          "w1": _change_bp(s, code, v[0] - timedelta(days=7)), "m1": _change_bp(s, code, v[0] - timedelta(days=30)),
                          "since_decision": _change_bp(s, code, last_dec.date - timedelta(days=1)) if last_dec else None})
        charts = {code: [[str(d), v] for d, v in L.series(s, code, since)] for code in (L.BILLS[3], L.BILLS[6], L.BILLS[12], L.BENCH[5], L.BENCH[7], L.BENCH[10])}
        charts[L.OPR] = [[str(d), v] for d, v in L.series(s, L.OPR, since - timedelta(days=400))]
        policy_all = [[str(d), v] for d, v in L.series(s, L.OPR)]
        cur = L.curve(s)
        curves = {"now": cur}
        if cur:
            d0 = date.fromisoformat(cur["date"])
            curves["week"] = L.curve(s, d0 - timedelta(days=7))
            curves["month"] = L.curve(s, d0 - timedelta(days=30))
            if last_dec:
                curves["decision"] = L.curve(s, last_dec.date - timedelta(days=1))
        decisions = [_ev(e) for e in s.scalars(select(RateEvent).where(RateEvent.kind == "decision", RateEvent.actual.is_not(None))
                                                 .order_by(RateEvent.date.desc()).limit(30))]
        upcoming = [_ev(e) for e in s.scalars(select(RateEvent).where(RateEvent.date >= today, RateEvent.actual.is_(None), RateEvent.kind.not_in(lk_imf.DONE_KINDS))
                                                .order_by(RateEvent.date).limit(12))]
        recent = [_ev(e) for e in s.scalars(select(RateEvent).where(RateEvent.kind.in_(("cpi", "ncpi", "gdp")), RateEvent.actual.is_not(None))
                                              .order_by(RateEvent.date.desc()).limit(8))]
        heads = [h for h in s.scalars(select(Headline).where(Headline.published >= datetime.now() - timedelta(days=21))
                                      .order_by(Headline.published.desc()).limit(600)) if macro_theme(h.title) == "rates_inflation"][:20]
        mine = _mine_since(s, u.uid, last_dec.date) if last_dec else []
        status = L.source_status(s)
        watch = L.watch_status(s)
        from . import lk_curve, lk_ratings
        from . import rates_outlook as O
        extra: dict[str, Any] = {}
        for key, fn in (("outlook", lambda: O.outlook(s, today)), ("vs_bills", lambda: O.vs_bills(s, u.uid, today)),
                        ("auctions", lambda: O.auctions(s, today)), ("monthly", lambda: O.monthly(s, today)),
                        ("yield_curve", lambda: lk_curve.view(s, today)), ("ratings", lambda: lk_ratings.view(s)),
                        ("curve_load", lambda: lk_curve.load_state(s))):
            try:
                extra[key] = fn()
            except Exception as exc:  # noqa: BLE001  one section failing must not take the page down
                extra[key] = None
                import logging
                logging.getLogger(__name__).warning("rates %s: %s", key, exc)
    return _jsonable({
        "opr": {"value": opr[1], "as_of": str(opr[0])} if opr else None, "last_decision": _ev(last_dec), "next_decision": _ev(nxt),
        "cpi": {"value": cpi[1], "as_of": str(cpi[0]), "real_rate": (opr[1] - cpi[1]) if opr else None} if cpi else None,
        "usdlkr": {"value": fx[1], "as_of": str(fx[0])} if fx else None,
        "table": table, "charts": charts, "labels": LABELS, "policy_all": policy_all, "curves": curves,
        "decisions": decisions, "upcoming": upcoming, "releases": recent, "study": saved(), "mine_since_decision": mine,
        "headlines": [{"title": h.title, "link": h.link, "outlet": h.outlet or h.source, "published": h.published.isoformat(timespec="minutes") if h.published else None}
                      for h in heads],
        "sources": status, "watch": watch, "years": years, **extra, "sensitivity": _sens_summary()})


def _sens_summary() -> dict[str, Any] | None:
    from .rates_sensitivity import saved
    st = saved()
    if not st:
        return None
    return {k: st.get(k) for k in ("run_at", "since", "rate", "market", "rows", "decisions")}


@router.get("/api/rates/sensitivity")
def sensitivity(symbol: str | None = None, _: User = Depends(current_user)) -> dict[str, Any]:
    from . import rates_sensitivity
    if symbol:
        return _jsonable({"row": rates_sensitivity.for_symbol(symbol)})
    return _jsonable(_sens_summary() or {})


@router.post("/api/rates/sensitivity/run")
def sensitivity_run(_: User = Depends(require_admin)) -> dict[str, Any]:
    from . import rates_sensitivity
    threading.Thread(target=rates_sensitivity.run, daemon=True, name="rates-sensitivity").start()
    return {"started": True}


@router.post("/api/rates/refresh")
def refresh(_: User = Depends(require_admin)) -> dict[str, Any]:
    from . import lk_curve
    out = {"policy": L.poll_policy(), "feed": L.poll_feed(force=True), "curve": lk_curve.update(n=10)}
    return _jsonable(out)


class RatingIn(BaseModel):
    agency: str = Field(pattern=r"^(S&P|Moody's|Fitch)$")
    rating: str = Field(min_length=1, max_length=8)
    day: date
    outlook: str | None = Field(default=None, max_length=20)
    action: str | None = Field(default=None, pattern=r"^(upgrade|downgrade|affirm|new|outlook)$")
    scale: str = Field(default="fc", pattern=r"^(fc|lc)$")
    url: str | None = Field(default=None, max_length=300)


@router.post("/api/rates/ratings")
def rating_add(body: RatingIn, _: User = Depends(require_admin)) -> dict[str, Any]:
    """Add or correct a sovereign rating by hand (when the news reader missed it)."""
    from . import lk_ratings
    return lk_ratings.add_manual(body.agency, body.rating.strip(), body.day, (body.outlook or "").strip().lower() or None, body.action,
                                 body.scale, body.url)


@router.delete("/api/rates/ratings/{rid}")
def rating_hide(rid: int, _: User = Depends(require_admin)) -> dict[str, Any]:
    from . import lk_ratings
    return lk_ratings.hide(rid)


@router.post("/api/rates/study")
def study(_: User = Depends(require_admin)) -> dict[str, Any]:
    from . import rates_study
    threading.Thread(target=rates_study.run, daemon=True, name="rates-study").start()
    return {"started": True}
