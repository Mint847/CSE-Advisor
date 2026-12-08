"""Sri Lanka's sovereign credit ratings (S&P, Moody's, Fitch), read from news headlines.

No free ratings feed exists, so the app reads rating actions the way it reads policy decisions: from headlines such as
"Fitch upgrades Sri Lanka to 'CCC+'" or "Moody's affirms Sri Lanka at Caa1, outlook positive". Sources: the EconomyNext
feed (read every 5 minutes by lk_rates), the stored news headlines (news_feeds), and once, EconomyNext's search feed
for the history. Hedged headlines ("may upgrade", "expects") and ratings of companies or banks are ignored. The admin
can add or hide a rating by hand on the RATE page. Display and alerts only.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import CreditRating, Headline, Preference, SessionLocal

log = logging.getLogger(__name__)
BACKFILLED = "lk_ratings_backfilled"
AGENCIES = (("S&P", re.compile(r"\bS\s?&\s?P\b|Standard\s+(?:&|and)\s+Poor", re.I)), ("Moody's", re.compile(r"\bMoody", re.I)),
            ("Fitch", re.compile(r"\bFitch\b", re.I)))
SP_SCALE = r"AAA|AA[+-]?|A[+-]?|BBB[+-]?|BB[+-]?|B[+-]?|CCC[+-]?|CC|C|RD|SD|D"
MOODYS_SCALE = r"Aaa|Aa[1-3]|A[1-3]|Baa[1-3]|Ba[1-3]|B[1-3]|Caa[1-3]|Ca|C"
Q = r"[\"'‘’“”]?"
ACTIONS = (("upgrade", re.compile(r"\bupgrade[sd]?\b|\braise[sd]?\b|\blifts?\b|\bupped\b", re.I)),
           ("downgrade", re.compile(r"\bdowngrade[sd]?\b|\bcuts?\b|\blower(?:s|ed)?\b", re.I)),
           ("affirm", re.compile(r"\baffirm(?:s|ed)?\b|\bmaintain(?:s|ed)?\b|\bkeeps?\b|\bretain(?:s|ed)?\b", re.I)),
           ("new", re.compile(r"\bassign(?:s|ed)?\b", re.I)))
SUBJECT = re.compile(r"\bSri\s+Lanka(?:'s|’s)?\b", re.I)
# not the sovereign's own rating action: a company or bank, a bond issue, a watch or warning, a reaction story, another country
NOT_SOVEREIGN = re.compile(r"\(lka\)|\bbanks?\b|\bPLC\b|\binsurance\b|\bfinance\b|\bleasing\b|\bholdings\b|\bcompany\b|\bcorporates?\b|\bfirms?\b"
                           r"|\bSLT\b|\bCEB\b|\bLECO\b|\bbonds?\b|\bISBs?\b|\bissue\b|\bwatch\b|\bwarning\b|\bdisputes?\b|\bsays\b|\bslams?\b"
                           r"|\bcriticis|\bunfair\b|\bPakistan\b|\bMaldives\b|\bBangladesh\b|\bIndia\b|\bVietnam\b|\bGhana\b|\bZambia\b|\bEgypt\b", re.I)
# the word after "Sri Lanka('s)": only these keep it about the country's own rating ("Sri Lanka's HNB…", "Sri Lanka rupee…" are not)
NEXT_OK = {"sovereign", "rating", "ratings", "credit", "long-term", "long", "local", "local-currency", "foreign", "foreign-currency", "outlook",
           "to", "at", "by", "from", "upgraded", "downgraded", "affirmed", "confirmed", "rated", "idr", "issuer", "government", "on", "with",
           "one", "two", "three", "a", "notch", "further", "out"}
VERBS = r"(?:upgrade[sd]?|downgrade[sd]?|raise[sd]?|cuts?|lower(?:s|ed)?|affirm(?:s|ed)?|confirm(?:s|ed)?|maintain(?:s|ed)?|keeps?|retain(?:s|ed)?|assign(?:s|ed)?|lifts?|upped|rates?)"
OBJECT = re.compile(VERBS + r"\s+(?:[\w&'’-]+\s+){0,2}?Sri\s+Lanka", re.I)          # "S&P raises Sri Lanka…", "Fitch affirms Sri Lanka…"
PASSIVE = re.compile(r"Sri\s+Lanka(?:'s|’s)?\s+(?:[\w-]+\s+){0,4}?(?:upgraded|downgraded|affirmed|confirmed|rated|raised|cut|lowered)\b", re.I)
WORDS = (("SD", re.compile(r"selective\s+default", re.I)), ("RD", re.compile(r"restricted\s+default", re.I)))
ZW = re.compile("[​-‏⁠﻿]")                                    # zero-width characters some headlines carry
OUTLOOK = re.compile(r"outlook\s+(?:to\s+|is\s+|revised\s+to\s+)?(positive|negative|stable|developing)|(positive|negative|stable|developing)\s+outlook", re.I)
LOCAL = re.compile(r"local[- ]currency", re.I)


def _rating(agency: str, text: str) -> str | None:
    scale = MOODYS_SCALE if agency == "Moody's" else SP_SCALE
    m = re.search(rf"\b(?:to|at|from)\s+{Q}({scale}){Q}(?![\w+-])", text)
    if not m:
        m = re.search(rf"{Q}({scale}){Q}\s+(?:rating|from|with|on|outlook)\b", text)
    if m and m.group(1) in ("A", "C", "D") and not re.search(rf"[\"'‘’]{m.group(1)}[\"'‘’]", text):
        return None                                      # a bare "A" / "C" / "D" is too easy to read wrongly without quotes
    return m.group(1) if m else None


def rating_action(title: str, body: str = "") -> dict[str, Any] | None:
    """A headline about Sri Lanka's sovereign rating -> {agency, rating, scale, outlook, action}; None for anything else."""
    from .lk_rates import _hedged
    t = " ".join(ZW.sub("", title or "").split())
    if not SUBJECT.search(t) or NOT_SOVEREIGN.search(t) or _hedged(t):
        return None
    for m in re.finditer(r"\bSri\s+Lanka(?:'s|’s)?\s+([\w&-]+)", t, re.I):
        if m.group(1).lower() not in NEXT_OK:
            return None
    if not (OBJECT.search(t) or PASSIVE.search(t)):
        return None
    agency = next((name for name, rx in AGENCIES if rx.search(t)), None)
    if agency is None:
        return None
    action = next((a for a, rx in ACTIONS if rx.search(t)), None)
    lead = " ".join(ZW.sub("", body or "").split())[:500]
    rating = _rating(agency, t) or next((code for code, rx in WORDS if rx.search(t)), None)
    in_title = rating is not None
    rating = rating or (_rating(agency, lead) if action else None)
    if rating is None or action is None and not re.search(r"\brating\b", t, re.I):
        return None
    if not in_title and re.search(r"\boutlook\b", t, re.I):
        action = "outlook"                                   # "rating outlook upgraded to stable": the rating itself is unchanged
    o = OUTLOOK.search(t) or OUTLOOK.search(lead)
    return {"agency": agency, "rating": rating, "scale": "lc" if LOCAL.search(t) else "fc",
            "outlook": (o.group(1) or o.group(2)).lower() if o else None, "action": action}


def _colombo_day(ts: datetime | None) -> date | None:
    from .lk_rates import colombo_date
    return colombo_date(ts) if ts else None


def store(s: Session, found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Upsert actions (one per agency, day and scale). Returns the new ones."""
    new = []
    for a in found:
        row = s.scalar(select(CreditRating).where(CreditRating.agency == a["agency"], CreditRating.date == a["date"], CreditRating.scale == a["scale"]))
        if row is None:
            s.add(CreditRating(agency=a["agency"], date=a["date"], rating=a["rating"], scale=a["scale"], outlook=a.get("outlook"),
                               action=a.get("action"), title=ZW.sub("", a.get("title") or "")[:300], url=(a.get("url") or "")[:300] or None,
                               source=a.get("source", "headline")))
            new.append(a)
            s.flush()
        elif row.source != "manual" and not row.outlook and a.get("outlook"):
            row.outlook = a["outlook"]
    return new


def scan_items(items: list[dict[str, Any]], alert: bool = True) -> int:
    """Feed items (lk_rates.feed_items: title, url, published, body) -> stored rating actions, alerted when new."""
    found = []
    for it in items:
        a = rating_action(it.get("title") or "", it.get("body") or "")
        d = _colombo_day(it.get("published"))
        if a and d:
            found.append({**a, "date": d, "title": it.get("title"), "url": it.get("url")})
    if not found:
        return 0
    from .lk_curve import retry_locked

    def write() -> list[dict[str, Any]]:
        with SessionLocal.begin() as s:
            return store(s, found)
    new = retry_locked(write)
    if new and alert:
        from . import rates_alerts
        rates_alerts.rating_items(new)
    return len(new)


def scan_headlines(days: int = 30, alert: bool = True) -> int:
    with SessionLocal() as s:
        rows = [{"title": h.title, "url": h.link, "published": h.published} for h in
                s.scalars(select(Headline).where(Headline.published >= datetime.utcnow() - timedelta(days=days)))]
    return scan_items(rows, alert=alert)


def backfill(pages: int = 8, get: Any = None, sleep: float = 2.0) -> dict[str, Any]:
    """Once: EconomyNext's search feed for each agency's Sri Lanka rating stories (no alerts)."""
    from .lk_rates import feed_items, fetch_feed
    get = get or fetch_feed
    out: dict[str, Any] = {"found": 0}
    for query in ("Fitch Sri Lanka rating", "S&P Sri Lanka rating", "Moody's Sri Lanka rating"):
        for p in range(1, pages + 1):
            try:
                items = feed_items(get(p, query))
            except Exception as exc:  # noqa: BLE001
                out.setdefault("errors", []).append(f"{query} p{p}: {str(exc)[:80]}")
                break
            if not items:
                break
            out["found"] += scan_items(items, alert=False)
            time.sleep(sleep)
    with SessionLocal.begin() as s:
        s.merge(Preference(key=BACKFILLED, value=datetime.utcnow().isoformat(timespec="seconds")))
    return out


def catch_up() -> dict[str, Any]:
    with SessionLocal() as s:
        done = s.get(Preference, BACKFILLED) is not None
    out: dict[str, Any] = {}
    if not done:
        out["backfill"] = backfill()
    out["headlines"] = scan_headlines(alert=done)
    return out


def view(s: Session) -> dict[str, Any]:
    """The latest foreign-currency rating per agency, and the history (newest first)."""
    rows = list(s.scalars(select(CreditRating).where(CreditRating.hidden.is_(False)).order_by(CreditRating.date.desc(), CreditRating.id.desc())))
    latest: dict[str, CreditRating] = {}
    for r in rows:
        if r.scale == "fc" and r.agency not in latest:
            latest[r.agency] = r

    def js(r: CreditRating) -> dict[str, Any]:
        return {"id": r.id, "agency": r.agency, "date": str(r.date), "rating": r.rating, "scale": r.scale, "outlook": r.outlook,
                "action": r.action, "title": r.title, "url": r.url, "source": r.source}
    return {"latest": [js(latest[a]) for a, _ in AGENCIES if a in latest], "history": [js(r) for r in rows[:40]]}


def add_manual(agency: str, rating: str, on: date, outlook: str | None = None, action: str | None = None, scale: str = "fc",
               url: str | None = None) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        row = s.scalar(select(CreditRating).where(CreditRating.agency == agency, CreditRating.date == on, CreditRating.scale == scale))
        if row is None:
            row = CreditRating(agency=agency, date=on, scale=scale, rating=rating)
            s.add(row)
        row.rating, row.outlook, row.action, row.url, row.source, row.hidden = rating, outlook, action, url, "manual", False
        row.title = row.title or f"Entered by hand ({datetime.now(timezone.utc):%d %b %Y})"
    return {"ok": True}


def hide(rid: int) -> dict[str, Any]:
    with SessionLocal.begin() as s:
        row = s.get(CreditRating, rid)
        if row is not None:
            row.hidden = True
    return {"ok": row is not None}
