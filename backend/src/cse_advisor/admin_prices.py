"""Administered prices in Sri Lanka (Phase C, 11 Dec 2026): fuel price revisions (CPC / Lanka IOC, usually at a month end)
and electricity tariff decisions (PUCSL), read from the stored headlines. Tax rates come from TradingView (lk_econ).

A revision is stored as a `rate_events` row (kind "fuel" or "power"; actual = the change: rupees a litre for fuel, % for
electricity; 0 for an announced "no change"), and when the text gives the new pump price, that price goes into
`macro_daily` (lk_petrol92, lk_diesel...). The same story from several outlets is one row (one per day and grade).

Hedged or foreign items are skipped: a proposal, a request, "likely", an Indian or Philippine pump price. The event layer
(policy.py) already pins these headlines on the affected stocks' charts; this module adds the numbers. Display and alerts
only.
"""
from __future__ import annotations

import calendar
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Headline, MacroDaily, RateEvent, SessionLocal

log = logging.getLogger(__name__)

GRADES: list[tuple[re.Pattern[str], str, str]] = [            # (pattern, grade, macro_daily code)
    (re.compile(r"\b(?:octane\s*92|petrol\s*\(?92\)?|92\s*octane|92\s*petrol)\b", re.I), "petrol92", "lk_petrol92"),
    (re.compile(r"\b(?:octane\s*95|petrol\s*\(?95\)?|95\s*octane|95\s*petrol)\b", re.I), "petrol95", "lk_petrol95"),
    (re.compile(r"\bsuper\s+diesel\b", re.I), "super_diesel", "lk_sdiesel"),
    (re.compile(r"\b(?:auto\s+)?diesel\b", re.I), "diesel", "lk_diesel"),
    (re.compile(r"\bkerosene\b", re.I), "kerosene", "lk_kerosene"),
]
GRADE_LABEL = {"petrol92": "Petrol 92", "petrol95": "Petrol 95", "super_diesel": "Super diesel", "diesel": "Auto diesel",
               "kerosene": "Kerosene", "fuel": "Fuel"}
FUELWORD = re.compile(r"\b(fuel|petrol|diesel|kerosene|octane)\b", re.I)
DOWN = re.compile(r"\b(reduc\w*|cut|cuts|lower\w*|slash\w*|decreas\w*|down|drop\w*)\b", re.I)
UP = re.compile(r"\b(increas\w*|rais\w*|hike\w*|up|rise|rises|risen|jump\w*)\b", re.I)
BY = re.compile(r"\bby\s+(?:Rs\.?|LKR|rupees)\s*(\d{1,3}(?:\.\d{1,2})?)", re.I)
TO = re.compile(r"\bto\s+(?:Rs\.?|LKR)\s*(\d{2,4}(?:\.\d{1,2})?)", re.I)
HOLD_FUEL = re.compile(r"\b(?:no\s+(?:change|revision)s?\s+(?:in|to|of)\s+(?:the\s+)?fuel\s+prices?|fuel\s+prices?\s+(?:remain\s+)?unchanged)\b", re.I)
HEDGE = re.compile(r"\b(likely|expected|expects?|may|might|could|propos\w*|seeks?|seeking|request\w*|mulls?|consider\w*|calls?\s+for|urges?|"
                   r"demand\w*|plans?|mooted|warns?|risk|if)\b|\?$", re.I)
LANKA = re.compile(r"\b(sri\s*lanka\w*|lankan|cpc|ceypetco|ceylon\s+petroleum|lanka\s+ioc|lioc|sinopec|rm\s+parks|united\s+petroleum|pucsl|ceb)\b", re.I)
FOREIGN = re.compile(r"\b(india\w*|philippin\w*|pakistan\w*|bangladesh\w*|malaysia\w*|nepal\w*|kenya\w*|nigeria\w*|u\.?s\.?|uk|britain|china|"
                     r"hardeep|rollbacks?)\b", re.I)

POWER_PCT = re.compile(r"(\d{1,2}(?:\.\d{1,2})?)\s*(?:%|percent|per\s+cent|pct)", re.I)
POWER = re.compile(r"\b(electricity|power)\s+(tariffs?|bills?|rates?)\b|\btariffs?\b.{0,30}\belectricity\b", re.I)
HOLD_POWER = re.compile(r"\bno\s+(?:electricity\s+)?tariff\s+(?:revision|change|hike|increase|cut|reduction)s?\b|\btariffs?\s+(?:remain\s+)?unchanged\b", re.I)


def _local(title: str, source: str | None, kind: str | None) -> bool:
    if FOREIGN.search(title) and not LANKA.search(title):
        return False
    return bool(LANKA.search(title)) or kind == "local" or (source or "") in ("EconomyNext", "Ada Derana", "Daily FT", "Daily Mirror", "The Island",
                                                                             "Daily News", "LBO", "Newsfirst", "Sunday Times")


def parse_fuel(title: str) -> list[dict[str, Any]]:
    """[{grade, change (Rs, signed), price (Rs or None)}] for a revision; [{grade: 'fuel', change: 0}] for "no change"."""
    t = title or ""
    if not FUELWORD.search(t) or HEDGE.search(t):
        return []
    if HOLD_FUEL.search(t):
        return [{"grade": "fuel", "change": 0.0, "price": None}]
    by = BY.search(t)
    up, down = UP.search(t), DOWN.search(t)
    if not by or bool(up) == bool(down):                    # no amount, or no single direction
        return []
    amt = float(by.group(1)) * (1 if up else -1)
    to = TO.search(t)
    grades = [(g, code) for rx, g, code in GRADES if rx.search(t)]
    if any(g == "super_diesel" for g, _ in grades):
        grades = [x for x in grades if x[0] != "diesel" or re.search(r"\bauto\s+diesel\b", t, re.I)]
    if not grades:
        return [{"grade": "fuel", "change": amt, "price": None}]
    price = float(to.group(1)) if to and len(grades) == 1 else None
    return [{"grade": g, "change": amt, "price": price} for g, _ in grades]


def parse_power(title: str) -> dict[str, Any] | None:
    """{'change': % (signed), 'hold': bool} for an electricity tariff decision."""
    t = title or ""
    if not re.search(r"electricity|power\s+tariff|pucsl|ceb", t, re.I):
        return None
    if HOLD_POWER.search(t) and not HEDGE.search(t.replace("risk", "")):
        return {"change": 0.0, "hold": True}
    if HEDGE.search(t) or not POWER.search(t):
        return None
    m = POWER_PCT.search(t)
    up, down = UP.search(t), DOWN.search(t)
    if not m or bool(up) == bool(down):
        return None
    if not re.search(r"\b(pucsl|approv\w*|announc\w*|effective|from|revis\w*|cut|reduc\w*|increas\w*|hike\w*)\b", t, re.I):
        return None
    return {"change": float(m.group(1)) * (1 if up else -1), "hold": False}


GRADE_CODE = {g: code for _, g, code in GRADES}


def store(s: Session, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """items: {title, published (Colombo time), source, kind, url}. Returns the new revisions / decisions."""
    new = []
    for it in items:
        title, pub = it.get("title") or "", it.get("published")
        if not pub or not _local(title, it.get("source"), it.get("kind")):
            continue
        d = pub.date()
        for f in parse_fuel(title):
            rid = f"fuel:{d.isoformat()}:{f['grade']}"
            if s.get(RateEvent, rid) is not None:
                continue
            label = GRADE_LABEL[f["grade"]]
            s.add(RateEvent(id=rid, kind="fuel", date=d, at=pub - timedelta(hours=5, minutes=30), title=f"{label}: {title}"[:120],
                            actual=f["change"], previous=None, forecast=None, source=(it.get("source") or "news")[:20]))
            if f["price"] is not None and f["grade"] in GRADE_CODE:
                code = GRADE_CODE[f["grade"]]
                row = s.scalar(select(MacroDaily).where(MacroDaily.code == code, MacroDaily.date == d))
                if row is None:
                    s.add(MacroDaily(code=code, date=d, close=f["price"]))
            s.flush()
            new.append({"id": rid, "kind": "fuel", "grade": f["grade"], "date": d, "change": f["change"], "price": f["price"], "title": title,
                        "url": it.get("url"), "source": it.get("source")})
        p = parse_power(title)
        if p:
            rid = f"power:{d.isoformat()}"
            near = s.scalar(select(RateEvent.id).where(RateEvent.kind == "power", RateEvent.date >= d - timedelta(days=14),
                                                       RateEvent.date <= d + timedelta(days=14),
                                                       (RateEvent.actual == 0) if p["hold"] else (RateEvent.actual != 0)).limit(1))
            if s.get(RateEvent, rid) is None and not near:      # several outlets, several days: one decision
                s.add(RateEvent(id=rid, kind="power", date=d, at=pub - timedelta(hours=5, minutes=30), title=title[:120], actual=p["change"],
                                previous=None, forecast=None, source=(it.get("source") or "news")[:20]))
                s.flush()
                new.append({"id": rid, "kind": "power", "date": d, "change": p["change"], "hold": p["hold"], "title": title,
                            "url": it.get("url"), "source": it.get("source")})
    return new


def scan_headlines(since_days: int = 3, alert: bool = True) -> dict[str, Any]:
    since = datetime.now() - timedelta(days=since_days)
    with SessionLocal.begin() as s:
        rows = list(s.scalars(select(Headline).where(Headline.published >= since)))
        items = [{"title": h.title, "url": h.link, "published": h.published, "source": h.outlet or h.source, "kind": h.kind} for h in rows]
        new = store(s, items)
    out: dict[str, Any] = {"new": len(new)}
    if new and alert:
        out["alerts"] = alerts_for(new)
    return out


def words(x: dict[str, Any]) -> str:
    if x["kind"] == "fuel":
        g = GRADE_LABEL[x["grade"]]
        if x["change"] == 0:
            return f"No change in fuel prices: “{x['title']}” ({x.get('source') or 'news'})."
        p = f" to Rs {x['price']:,.0f}" if x.get("price") is not None else ""
        return (f"{g} price {'raised' if x['change'] > 0 else 'cut'} by Rs {abs(x['change']):,.0f}{p} a litre: “{x['title']}” "
                f"({x.get('source') or 'news'}). Touches fuel sellers (LIOC, LLUB), transport costs and inflation.")
    if x.get("hold"):
        return f"Electricity tariffs unchanged: “{x['title']}” ({x.get('source') or 'news'})."
    return (f"Electricity tariffs {'raised' if x['change'] > 0 else 'cut'} {abs(x['change']):.1f}%: “{x['title']}” "
            f"({x.get('source') or 'news'}). Touches power producers and every company's costs.")


def alerts_for(new: list[dict[str, Any]]) -> dict[str, Any]:
    """Under the Sri Lanka rates & economy alert. A change is "big" (Telegram on the default setting); "no change" goes to
    the inbox only. One alert per day and kind for fuel (all grades of a revision in one line)."""
    from . import rates_alerts
    cut = date.today() - timedelta(days=3)
    items, seen = [], set()
    for x in new:
        if x["date"] < cut:
            continue
        key = f"rates:{x['kind']}:{x['date']}"
        if x["kind"] == "fuel":
            same = [y for y in new if y["kind"] == "fuel" and y["date"] == x["date"] and y["change"] != 0]
            if key in seen:
                continue
            seen.add(key)
            text = " ".join(words(y) for y in same) if same else words(x)
            big = bool(same)
        else:
            text, big = words(x), not x.get("hold")
        items.append({"kind": "rates", "symbol": None, "inbox": text, "key": key, "tg_level": "big" if big else "routine", "rank": 70 if big else 30,
                      "data": {"type": x["kind"], "change": x["change"], "date": x["date"].isoformat(), "url": x.get("url")},
                      "telegram": f"{'⛽' if x['kind'] == 'fuel' else '⚡'} <b>{'Fuel prices' if x['kind'] == 'fuel' else 'Electricity'}</b> {text}"
                                  + (f"\n{x['url']}" if x.get("url") else "")})
    return rates_alerts.send(items) if items else {"events": 0, "telegram": 0}


# ---------------------------------------------------------------- reading
def next_fuel_review(today: date | None = None) -> date:
    """Fuel prices follow a monthly formula, revised at the end of each month (an estimate: the date is not announced)."""
    t = today or date.today()
    last = date(t.year, t.month, calendar.monthrange(t.year, t.month)[1])
    if t >= last:
        nxt = t + timedelta(days=1)
        last = date(nxt.year, nxt.month, calendar.monthrange(nxt.year, nxt.month)[1])
    return last


def summary(s: Session, days: int = 400) -> dict[str, Any]:
    since = date.today() - timedelta(days=days)
    rows = list(s.scalars(select(RateEvent).where(RateEvent.kind.in_(("fuel", "power")), RateEvent.date >= since).order_by(RateEvent.date.desc())))
    prices = {}
    for g, code in GRADE_CODE.items():
        r = s.execute(select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == code).order_by(MacroDaily.date.desc()).limit(1)).first()
        if r:
            prices[g] = {"label": GRADE_LABEL[g], "price": float(r[1]), "date": r[0].isoformat()}
    return {"fuel": [{"date": e.date.isoformat(), "grade": e.id.split(":")[-1], "label": GRADE_LABEL.get(e.id.split(":")[-1], "Fuel"),
                      "change": e.actual, "title": e.title, "source": e.source} for e in rows if e.kind == "fuel"],
            "power": [{"date": e.date.isoformat(), "change": e.actual, "title": e.title, "source": e.source} for e in rows if e.kind == "power"],
            "prices": prices, "next_fuel_review": next_fuel_review().isoformat(),
            "note": "Read from headlines: a revision the news did not carry is missing, and the new pump price is shown only when a headline states it."}
