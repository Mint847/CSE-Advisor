"""Market-wide events routed to the stocks they concern (event layer phase E2, 28 Nov 2026).

Each event goes on a stock's chart with the reason it is linked (`link.basis`):
- "measured": the stock's own history says it moves with this factor (factor_links: |t| >= 2.5, or its next-session
  reaction to this kind of shock);
- "industry": an industry that is rate-sensitive by nature (banks, finance, insurance, property), where the stock's own
  link could not be measured;
- "driver": a monthly figure that drives its industry (drivers.py: tourist arrivals -> hotels...);
- "policy": a law / budget / regulation that names its industry or the company (policy.py, phase E3);
- "market": nothing specific; shown only when the "only measured or named links" switch is off.

A direction is given only when it is measured (or the policy reading names one); otherwise it is grey "?".
"""
from __future__ import annotations

import time as _time
from datetime import date, datetime, time as dtime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import event_lens as EL
from .db import BillAuction, ListedMeta, MacroDaily, RateEvent

RATE_INDUSTRIES = {"Major Banks", "Regional Banks", "Finance/Rental/Leasing", "Multi-Line Insurance", "Life/Health Insurance",
                   "Real Estate Development", "Investment Banks/Brokers", "Financial Conglomerates"}
SHOCK_FACTOR = {"us_down": "ndx", "oil_up": "oil", "oil_down": "oil", "rupee_weak": "fx", "rupee_strong": "fx"}
# how long after the month a monthly driver's figure is normally out (for points recorded before the app saw them live)
DRIVER_LAG_DAYS = {"lk_tourists": 3, "lk_cars": 12, "lk_exports": 25, "lk_remit": 10, "wb_tea_col": 4, "wb_rubber": 4, "wb_coconut": 4,
                   "wb_palm": 4, "lk_imports": 25, "lk_trade_bal": 25}
COLOMBO_OFFSET = timedelta(hours=5, minutes=30)
_cache: dict[str, Any] = {}


def _industry(s: Session, symbol: str) -> str | None:
    m = s.get(ListedMeta, symbol)
    return m.industry if m else None


def _links(symbol: str) -> dict[str, Any]:
    from .factor_links import for_symbol
    return for_symbol(symbol) or {}


def _others(key: str, kind: str, n: int = 8) -> list[str]:
    """Other stocks with a measured link of this kind (for the event card), strongest first."""
    from .factor_links import saved
    rows = (saved() or {}).get("rows") or {}
    if kind == "factor":
        got = [(abs((r["factors"].get(key) or {}).get("t") or 0), sym) for sym, r in rows.items() if (r["factors"].get(key) or {}).get("clear")]
    else:
        got = [(abs(r["shocks"][key].get("t") or 0), sym) for sym, r in rows.items() if (r.get("shocks") or {}).get(key, {}).get("clear")]
    return [sym for _, sym in sorted(got, reverse=True)[:n]]


def _rate_link(symbol: str, industry: str | None) -> tuple[dict[str, Any], str, float | None]:
    """(link, scope, beta) for rate events."""
    f = (_links(symbol).get("factors") or {}).get("rates")
    if f and f.get("clear"):
        return {"basis": "measured", "text": f"Measured: {f['words']}"}, "sector", f["beta"]
    if industry in RATE_INDUSTRIES:
        return {"basis": "industry", "text": f"{industry}: a rate-sensitive industry (this stock's own link with rates is not clear in its prices)"}, "sector", None
    return {"basis": "market", "text": "Market-wide: no measured link between this stock and rates"}, "market", None


def _rate_expect(symbol: str, beta: float | None, up: bool | None, what: str) -> dict[str, Any]:
    if beta is None or up is None:
        return {"dir": "unknown", "basis": "none", "n": 0, "text": f"no measured direction for this stock after {what}"}
    goes_up = (beta > 0) == up
    after = (_links(symbol).get("after") or {}).get("hike" if up else "cut") or {}
    txt = f"its weekly moves say it tends to {'rise' if goes_up else 'fall'} when T-bill yields {'rise' if up else 'fall'}"
    if after.get("n") and after.get("median") is not None:
        txt += f"; after past {'hikes' if up else 'cuts'} its median 20-session move was {after['median'] * 100:+.1f}% (n {after['n']})"
    return {"dir": "up" if goes_up else "down", "basis": "this_stock", "n": int(after.get("n") or 0), "text": txt}


def _rates(s: Session, symbol: str, industry: str | None, since: datetime, today: date, future: bool = False) -> list[dict[str, Any]]:
    link, scope, beta = _rate_link(symbol, industry)
    out = []
    q = select(RateEvent).where(RateEvent.kind.in_(("decision", "cpi", "ncpi")))
    q = q.where(RateEvent.actual.is_(None), RateEvent.date >= today) if future else q.where(RateEvent.actual.is_not(None), RateEvent.date >= since.date())
    for e in s.scalars(q.order_by(RateEvent.date)):
        if e.kind == "decision":
            at = datetime.combine(e.date, dtime(7, 30))
            if future:
                fc = f"; consensus {e.forecast:.2f}%" if e.forecast is not None else ""
                title, up, imp, tone = f"CBSL policy rate decision{fc}", None, 4, None
            else:
                ch = round((float(e.actual) - float(e.previous)) * 100) if e.previous is not None else 0
                surprise = e.forecast is not None and abs(float(e.actual) - float(e.forecast)) > 1e-9
                verb = "raised" if ch > 0 else "cut" if ch < 0 else "kept"
                title = (f"CBSL {verb} the policy rate" + (f" {abs(ch)} bp to" if ch else " at") + f" {float(e.actual):.2f}%"
                         + (" (a surprise)" if surprise else ""))
                up = True if ch > 0 else False if ch < 0 else None
                imp = (4 if ch else 2) + (1 if surprise else 0)
                tone = None
        else:
            at = (e.at + COLOMBO_OFFSET) if e.at else datetime.combine(e.date, dtime(15, 0))
            name = "CCPI inflation (Colombo)" if e.kind == "cpi" else "NCPI inflation (national)"
            if future:
                title, up, imp, tone = f"{name} release", None, 2, None
            else:
                gap = float(e.actual) - float(e.previous) if e.previous is not None else 0.0
                title = f"{name} {float(e.actual):.1f}%" + (f" ({gap:+.1f} pp)" if e.previous is not None else "")
                up = True if gap >= 0.3 else False if gap <= -0.3 else None
                imp, tone = (3 if abs(gap) >= 0.5 else 2), None
        exp = _rate_expect(symbol, beta, up, "this " + ("decision" if e.kind == "decision" else "inflation figure"))
        if e.kind != "decision" and exp["dir"] in ("up", "down"):
            exp["text"] = "higher inflation tends to push rates up; " + exp["text"] if up else "lower inflation tends to let rates fall; " + exp["text"]
            exp["basis"] = "rule"
        tone = 0.5 if exp["dir"] == "up" else -0.5 if exp["dir"] == "down" else tone
        m = EL._mark("future" if future else "rates", "decision" if e.kind == "decision" else "inflation", at, title, scope=scope,
                     source="CBSL / TradingView calendar" if e.kind == "decision" else "Department of Census and Statistics",
                     importance=imp, tone=tone, key=e.id, timed=True, link=link, future=future, expected=exp,
                     others=_others("rates", "factor") if link["basis"] == "measured" else [])
        if future:
            m["route_family"] = "rates"
        out.append(m)
    if not future:                                                # T-bill auctions with a big move (12-month, else 3-month)
        for a in s.scalars(select(BillAuction).where(BillAuction.date >= since.date(), BillAuction.tenor.in_((3, 12)), BillAuction.change_bp.is_not(None))
                           .order_by(BillAuction.date)):
            if abs(a.change_bp or 0) < 15 or (a.tenor == 3 and s.get(BillAuction, (a.date, 12)) is not None):
                continue
            up = (a.change_bp or 0) > 0
            exp = _rate_expect(symbol, beta, up, "a T-bill move")
            out.append(EL._mark("rates", "auction", datetime.combine(a.date, dtime(16, 0)),
                                f"T-bill auction: {a.tenor}-month {a.yield_pct:.2f}% ({a.change_bp:+.0f} bp)", scope=scope, source="EconomyNext auction report",
                                importance=3 if abs(a.change_bp) >= 25 else 2, tone=0.5 if exp["dir"] == "up" else -0.5 if exp["dir"] == "down" else None,
                                key=f"{a.date}:{a.tenor}", timed=True, link=link, expected=exp))
    return out


def _shock_events(s: Session, since: date) -> dict[str, list[tuple[date, float]]]:
    if "shocks" in _cache and _time.time() - _cache["shocks"][0] < 3600 and _cache["shocks"][1] <= since:
        return _cache["shocks"][2]
    from .factor_links import shock_events
    ev = shock_events(s, since)
    _cache["shocks"] = (_time.time(), since, ev)
    return ev


def _shocks(s: Session, symbol: str, since: datetime) -> list[dict[str, Any]]:
    from .factor_links import SHOCKS
    links = _links(symbol)
    out = []
    try:
        from .macro import links as market_links
        mk = (market_links() or {}).get("events") or {}
    except Exception:  # noqa: BLE001
        mk = {}
    for kind, evs in _shock_events(s, since.date()).items():
        sh = (links.get("shocks") or {}).get(kind) or {}
        fac = (links.get("factors") or {}).get(SHOCK_FACTOR[kind]) or {}
        if sh.get("clear"):
            link = {"basis": "measured", "text": f"Measured: after past {SHOCKS[kind]['label'].lower()} events this stock moved "
                                                 f"{sh['median'] * 100:+.2f}% vs the ASPI next session (median, n {sh['n']}, t {sh['t']:.1f})"}
            exp = {"dir": "up" if sh["mean"] > 0 else "down", "basis": "this_stock", "n": sh["n"], "text": link["text"][10:]}
            scope = "sector"
        elif fac.get("clear"):
            link = {"basis": "measured", "text": f"Measured: {fac['words']}"}
            exp = {"dir": "unknown", "basis": "none", "n": 0, "text": "linked to the factor, but no clear next-session habit after shocks like this"}
            scope = "sector"
        else:
            link = {"basis": "market", "text": "Market-wide: no measured link between this stock and this shock"}
            m = mk.get("us_down_2") if kind == "us_down" else None
            exp = ({"dir": "down", "basis": "pooled", "n": m.get("n") or 0,
                    "text": f"the ASPI moved {m['next_mean']:+.2f}% the next CSE session on average after US falls of 2% or more "
                            f"(down {m.get('next_down_pct', 0):.0f}% of the time, n {m.get('n')}; {m.get('period', '')})"}
                   if m and m.get("next_mean") is not None else {"dir": "unknown", "basis": "none", "n": 0, "text": "no measured effect"})
            scope = "market"
        for d, mv in evs:
            if d < since.date():
                continue
            label = {"us_down": f"US market fell {abs(mv):.1%}", "oil_up": f"Brent up {mv:.1%} on the week", "oil_down": f"Brent down {abs(mv):.1%} on the week",
                     "rupee_weak": f"Rupee weakened {mv:.1%} on the week", "rupee_strong": f"Rupee strengthened {abs(mv):.1%} on the week"}[kind]
            imp = 4 if (kind == "us_down" and mv <= -0.03) else 3 if kind in ("us_down", "rupee_weak", "rupee_strong") else 2
            out.append(EL._mark("macro", "fx" if kind.startswith("rupee") else "shock", datetime.combine(d, dtime(22, 0)), label, scope=scope,
                                source="TradingView", importance=imp, tone=0.5 if exp["dir"] == "up" else -0.5 if exp["dir"] == "down" else None,
                                key=f"{kind}:{d}", timed=True, link=link, expected=exp, shock=kind,
                                others=_others(kind, "shock") if link["basis"] == "measured" else []))
    return out


def _drivers(s: Session, symbol: str, since: datetime) -> list[dict[str, Any]]:
    from .drivers import change, drivers, members, monthly
    out = []
    for dr in drivers():
        if dr["code"] not in DRIVER_LAG_DAYS:                    # daily series (Brent, milk powder) are covered as shocks
            continue
        try:
            mem = members(s, dr["basket"])
        except Exception:  # noqa: BLE001
            continue
        if symbol not in mem:
            continue
        rows = s.execute(select(MacroDaily.date, MacroDaily.close, MacroDaily.seen_at).where(MacroDaily.code == dr["code"]).order_by(MacroDaily.date)).all()
        if len(rows) < 13:
            continue
        ch = change(monthly([(d, v) for d, v, _ in rows]), dr.get("change", "mom"))
        for d, v, seen in rows:
            month_end = (pd.Timestamp(d) + pd.offsets.MonthEnd(0)).date()
            at = (seen + COLOMBO_OFFSET) if seen else datetime.combine(month_end + timedelta(days=DRIVER_LAG_DAYS[dr["code"]]), dtime(12, 0))
            if at < since or at.date() > date.today():
                continue
            c = ch.get(pd.Timestamp(month_end)) if hasattr(ch, "get") else None
            if c is None or pd.isna(c):
                c = next((float(x) for k, x in ch.items() if k.year == d.year and k.month == d.month and pd.notna(x)), None)
            if c is None:
                continue
            how = "on a year ago" if dr.get("change") == "yoy" else "on the month"
            out.append(EL._mark("macro", "driver", at, f"{dr['label']} {pd.Timestamp(d):%b %Y}: {c:+.1%} {how}", scope="sector", source=dr["label"],
                                importance=3 if abs(c) >= 0.2 else 2, tone=0.4 if c > 0 else -0.4 if c < 0 else 0.0, key=f"{dr['id']}:{d}",
                                timed=bool(seen), link={"basis": "driver", "text": f"{dr['basket_label']}: {dr['why']}"},
                                expected={"dir": "up" if c > 0 else "down" if c < 0 else "none", "basis": "rule", "n": 0,
                                          "text": f"{dr['phrase']} {'up' if c > 0 else 'down'} usually helps {'' if c > 0 else 'hurt '}{dr['basket_label'].lower()} "
                                                  f"(a rule of thumb; the measured link is on the DRV page)"},
                                others=[x for x in mem if x != symbol][:8]))
    return out


def routed(s: Session, symbol: str, closes: pd.Series, aspi: pd.Series, today: date, since: datetime) -> list[dict[str, Any]]:
    industry = _industry(s, symbol)
    marks = _rates(s, symbol, industry, since, today) + _shocks(s, symbol, since) + _drivers(s, symbol, since)
    try:
        from . import policy
        marks += policy.marks_for(s, symbol, industry, since)
    except ImportError:
        pass
    _with_verdicts(marks)
    for m in marks:
        m["future"] = False
        r = EL.realized(closes, aspi, datetime.fromisoformat(m["at"]), m["timed"])
        m["realized"], m["session"] = r, (r["session"] if r else None)
    return marks


def _with_verdicts(marks: list[dict[str, Any]]) -> None:
    """Every routed expectation says what the held-out test found for its family (routed_study)."""
    from .routed_study import verdict
    cache: dict[str, str | None] = {}
    for m in marks:
        ex = m.get("expected")
        if not ex or ex.get("dir") not in ("up", "down"):
            continue
        fam = m.get("shock") or ("rates" if m["family"] == "rates" or m.get("route_family") == "rates" else "policy" if m["family"] == "policy" else None)
        if fam is None:
            continue
        if fam not in cache:
            cache[fam] = verdict(fam)
        if cache[fam]:
            ex["text"] += f"; {cache[fam]}"
            ex["tested"] = cache[fam]


def routed_future(s: Session, symbol: str, today: date) -> list[dict[str, Any]]:
    out = _rates(s, symbol, _industry(s, symbol), datetime.combine(today, dtime()), today, future=True)
    _with_verdicts(out)
    return out
