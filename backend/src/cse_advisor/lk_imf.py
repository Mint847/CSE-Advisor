"""Sri Lanka's IMF programme, read from news headlines (display + alerts).

The IMF has no feed for country news, so the app reads the programme the way it reads rating actions (lk_ratings): from
headlines in the EconomyNext feed (every 5 minutes, lk_rates.poll_feed), the stored news headlines, and once, EconomyNext's
search feed for the history. Five kinds of event, stored as RateEvent rows `imf:{kind}:{date}`:

- imf_mission  an IMF review mission or staff visit starts, or ends ("IMF team in Sri Lanka for two reviews")
- imf_sla      a staff-level agreement on a review ("Sri Lanka reaches staff-level agreement with IMF on 7th review")
- imf_board    the IMF board approves a review and the money ("IMF approves $340mn for Sri Lanka"): `actual` = USD mn
- imf_setback  a target missed, a benchmark breached, a review delayed ("Sri Lanka breaches IMF benchmark ...")
- imf_sched    a board meeting date announced ("IMF to review Sri Lanka program on December 15"): dated on the meeting day

Hedged headlines ("likely", "expects", "on track", "soon"), reaction stories ("stocks rise after ..."), opinion pieces and
other countries are ignored. The next review is the announced board date if there is one, else an estimate: about six
months after the last approval (labelled so). The admin can set it by hand. Display and alerts only.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Headline, Preference, RateEvent, SessionLocal

log = logging.getLogger(__name__)
BACKFILLED = "lk_imf_backfilled"
NEXT_PREF = "imf_next_review"             # admin: {"date": "2027-03-01", "note": "..."}
KINDS = ("imf_mission", "imf_sla", "imf_board", "imf_setback", "imf_sched")
DONE_KINDS = KINDS[:4]                    # news of something that happened (no figure to wait for): never "upcoming"
LABEL = {"imf_mission": "Mission", "imf_sla": "Staff-level agreement", "imf_board": "Board approval", "imf_setback": "Setback",
         "imf_sched": "Board date set"}
DEDUP_DAYS = 6                            # several outlets, several days: one event of a kind
REVIEW_GAP_DAYS = 182                     # the EFF's reviews are about six months apart
# the current programme (IMF press release 20 Mar 2023: 48-month EFF, SDR 2.286bn, about US$3bn)
PROGRAMME = {"name": "Extended Fund Facility (EFF)", "approved": "2023-03-20", "months": 48, "ends": "2027-03", "size": "about US$3bn"}

ZW = re.compile("[​-‏⁠﻿]")
IMF = re.compile(r"\bIMF\b|International Monetary Fund", re.I)
LANKA = re.compile(r"\b(?:Sri\s+Lanka|Lanka|SL)\b", re.I)
_MONTHS = (r"(January|February|March|April|May|June|July|August|September|October|November|December"
           r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec)")
MONTH_NO = {m.lower()[:3]: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)}
HEDGE = re.compile(r"\b(likely|expects?|expected|expecting|anticipates?|may|might|could|would|should|soon|on\s+track|confident|hopes?|hoping"
                   r"|eyes|eyeing|seeks?|seeking|wants?|plans?|planning|considers?|mulls?|if|whether|to\s+take\s+time|nears?|nearing|awaits?"
                   r"|urges?|calls?\s+for|explainer|preview|analysis|opinion|what|why|how|never|will|ongoing|talks|to\s+reach|to\s+strike)\b|\?", re.I)
BOARD_HEDGE = re.compile(r"\b(likely|expects?|expected|anticipates?|may|might|could|would|soon|on\s+track|if|whether|eyes|seeks?|seeking|to\s+get|to\s+receive"
                         r"|to\s+seek|nears?|nearing|awaits?|explainer|preview)\b|\?", re.I)
# a story about the reaction, or someone's view: not the event itself
NOT_EVENT = re.compile(r"\b(stocks?|shares?|ASPI|bonds?\s+(?:rise|fall|gain)|rupee\b.*\b(?:firm|gain|rise|fall)|welcomes?|commends?|criticis\w*|slams?"
                       r"|opposition|economist|chamber|full\s+text|speaks|says\s+former)\b", re.I)
FOREIGN = re.compile(r"\b(Pakistan|Maldives|Bangladesh|Egypt|Ghana|Zambia|Argentina|Kenya|Nepal|Ukraine)\b", re.I)
PERSON_VISIT = re.compile(r"\b(Managing\s+Director|MD|Georgieva|Gopinath|Deputy\s+MD|First\s+Deputy|tech\s+chief|Mission\s+Chief)\b", re.I)

SCHED = re.compile(r"\bIMF\b.{0,60}?\b(?:to\s+review|meeting|board\s+meeting|to\s+discuss|to\s+consider|board\s+to\s+meet)\b.{0,70}?\bon\s+"
                   + _MONTHS + r"\.?\s+(\d{1,2})\b", re.I)
BOARD = re.compile(r"\bIMF\b(?:\s+(?:Executive\s+)?board)?.{0,30}?\b(approves?|approved|clears?|cleared|completes?|completed|disburses?|releases?)\b"
                   r"|\b(?:approved|cleared)\s+by\s+(?:the\s+)?IMF\b|\bIMF\b.{0,40}\bloan\s+extension\s+approved\b", re.I)
SLA = re.compile(r"staff[\s-]+level\s+(?:agreement|deal)", re.I)
SLA_VERB = re.compile(r"\b(reach(?:es|ed)?|strikes?|struck|clinch(?:es|ed)?|agree[sd]?|signs?|signed|concluded?)\b|agreement\s+reached|\bdeal\s+reached", re.I)
DEAL = re.compile(r"\b(reach(?:es|ed)?|strikes?|struck|clinch(?:es|ed)?)\b.{0,40}\b(?:deal|agreement)\b.{0,20}\bIMF\b"
                  r"|\bIMF\b.{0,20}\b(reach(?:es|ed)?|strikes?)\b.{0,40}\b(?:deal|agreement)\b", re.I)
MISSION = re.compile(r"\bIMF\b.{0,25}\b(team|mission|staff)\b.{0,45}\b(in\s+(?:Sri\s+Lanka|Colombo)|to\s+visit|visits?|visiting|arrives?|arrived|begins?|starts?"
                     r"|conducting|commences?|concludes?|concluded|ends?|ended|wraps?\s+up)\b"
                     r"|\b(commences?|begins?|starts?|kicks?[\s-]off)\b.{0,30}\bIMF\b.{0,30}\b(review|talks|mission)\b"
                     r"|\bIMF\b.{0,30}\breview\s+talks\s+kick[\s-]?off\b"
                     r"|\bIMF\b.{0,20}\bmission\s+(?:in|to)\s+Sri\s+Lanka\b", re.I)
MISSION_END = re.compile(r"\b(concludes?|concluded|ends?|ended|wraps?\s+up)\b", re.I)
SETBACK = re.compile(r"\b(miss(?:es|ed)?|breach(?:es|ed)?|fail(?:s|ed|ing)?\s+to\s+(?:meet|reach)|delay(?:s|ed)?|postpone[sd]?|deferr?(?:ed|s)?"
                     r"|suspend(?:s|ed)?|stall(?:s|ed)?|on\s+hold|off[\s-]track|derail\w*)\b", re.I)
SETBACK_OBJ = re.compile(r"\b(target|benchmark|review|tranche|programme|program|deal|disbursement|payout|EFF|condition)s?\b", re.I)
AMOUNT_BARE = re.compile(r"(?:US\s?\$|U\$|\$)\s?(\d{2,4})\s+(?:disbursement|payout|tranche|loan|funds?)\b", re.I)   # "US$334 disbursement" (mn)
AMOUNT = re.compile(r"(?:US\s?\$|U\$|\$|USD\s?|US)\s?(\d+(?:\.\d+)?)\s*-?\s*(mn|million|m|bn|bln|billion)\b", re.I)
REVIEW_NO = re.compile(r"\b(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|1st|2nd|3rd|[4-9]th|10th)\b"
                       r"(?:\s*(?:,|and|&)\s*(?:the\s+)?(sixth|seventh|eighth|[5-9]th))?\s+reviews?", re.I)
DOUBLE = re.compile(r"\b(double|two|twin|combined)\s+reviews?\b|\b5th,\s*6th\b", re.I)
WORD_NO = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}


def _clean(t: str | None) -> str:
    return " ".join(ZW.sub("", t or "").replace("’", "'").replace("‘", "'").replace("�", "'").split())


def amount_mn(t: str) -> float | None:
    """'$340mn' -> 340, 'US$3.0bn' -> 3000, '$1.5 bln' -> 1500. 'US$3.0bn program, first tranche $333mn' -> 333: the
    money released now."""
    found = list(AMOUNT.finditer(t))
    tr = re.search(r"\b(tranche|disbursement|payout|installment|instalment)\b", t, re.I)
    m = next((x for x in found if tr and x.start() > tr.start()), None) or (found[0] if found else None)
    if not m:
        b = AMOUNT_BARE.search(t)
        return float(b.group(1)) if b else None
    v = float(m.group(1))
    return round(v * 1000 if m.group(2).lower() in ("bn", "bln", "billion") else v, 1)


def review_no(t: str) -> str | None:
    """'7th review' -> '7', 'fifth review' -> '5', '5th, 6th reviews' -> '5+6'."""
    m = REVIEW_NO.search(t)
    if not m:
        return None

    def n(x: str) -> int:
        return WORD_NO.get(x.lower()) or int(re.sub(r"\D", "", x))
    a = n(m.group(1))
    return f"{a}+{n(m.group(2))}" if m.group(2) else str(a)


def _sched_date(mon: str, day: str, seen: date) -> date | None:
    try:
        d = date(seen.year, MONTH_NO[mon.lower()[:3]], int(day))
    except (KeyError, ValueError):
        return None
    if d < seen - timedelta(days=30):                       # "on January 10", written in December
        d = date(d.year + 1, d.month, d.day)
    return d


def classify(title: str, seen: date | None = None, local: bool = False) -> dict[str, Any] | None:
    """A headline -> {kind, amount (USD mn), review, end, on (the meeting date for imf_sched)}; None when it isn't an IMF
    programme event for Sri Lanka. `local`: a Sri Lanka outlet (EconomyNext), whose headlines sometimes leave the country
    out ("IMF approves US$3.0bn program"); then any IMF headline naming no other country counts."""
    t = _clean(title)
    if not IMF.search(t) or (FOREIGN.search(t) and not re.search(r"Sri\s+Lanka", t, re.I)):
        return None
    if not LANKA.search(t) and not (local and not re.search(r"\b(global|world|central\s+banks|countries|Asia|quota|AI)\b", t, re.I)):
        return None
    if NOT_EVENT.search(t):
        return None
    sched = SCHED.search(t)
    if sched and not re.search(r"\b(likely|expects?|may|might|could)\b|\?", t, re.I):
        on = _sched_date(sched.group(1), sched.group(2), seen or date.today())
        return {"kind": "imf_sched", "on": on, "review": review_no(t)} if on else None
    hedged = HEDGE.search(re.sub(_MONTHS + r"\b", " ", t))
    review = review_no(t) or ("double" if DOUBLE.search(t) else None)
    if BOARD.search(t) and not re.search(r"\bquota\b|\bparliament\b|\bcabinet\b", t, re.I):
        if BOARD_HEDGE.search(re.sub(_MONTHS + r"\b", " ", t)):
            return None
        return {"kind": "imf_board", "amount": amount_mn(t), "review": review, "miss": bool(SETBACK.search(t))}
    if (SLA.search(t) and SLA_VERB.search(t) or DEAL.search(t)) and not hedged:
        return {"kind": "imf_sla", "review": review}
    if SETBACK.search(t) and SETBACK_OBJ.search(t) and not hedged and not re.search(r"\bbeats?\b", t, re.I):
        return {"kind": "imf_setback", "review": review}
    if MISSION.search(t) and not PERSON_VISIT.search(t) and not re.search(r"\b(likely|expects?|may|might|could|if)\b|\?", t, re.I):
        return {"kind": "imf_mission", "review": review, "end": bool(MISSION_END.search(t))}
    return None


def _colombo_day(ts: datetime | None) -> date | None:
    from .lk_rates import colombo_date
    return colombo_date(ts) if ts else None


def store(s: Session, found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Upsert events: one per kind within DEDUP_DAYS (imf_sched: one per meeting date). Returns the new ones."""
    new = []
    for a in sorted(found, key=lambda x: x["seen"]):
        kind = a["kind"]
        d = a.get("on") if kind == "imf_sched" else a["seen"]
        if d is None:
            continue
        if kind == "imf_sched":
            near = s.scalar(select(RateEvent.id).where(RateEvent.kind == kind, RateEvent.date == d).limit(1))
        else:
            near = s.scalar(select(RateEvent.id).where(RateEvent.kind == kind, RateEvent.date >= d - timedelta(days=DEDUP_DAYS),
                                                       RateEvent.date <= d + timedelta(days=DEDUP_DAYS)).limit(1))
        if near:
            row = s.get(RateEvent, near)
            if row is not None and kind == "imf_board" and row.actual is None and a.get("amount"):
                row.actual = a["amount"]                         # a later headline names the amount
            continue
        rid = f"imf:{kind}:{d.isoformat()}"
        if s.get(RateEvent, rid) is not None:
            continue
        s.add(RateEvent(id=rid, kind=kind, date=d, at=None, title=_clean(a["title"])[:120], actual=a.get("amount"), previous=None,
                        forecast=None, source=(a.get("source") or "economynext")[:20]))
        s.flush()
        new.append({**a, "id": rid, "date": d})
    return new


def scan_items(items: list[dict[str, Any]], alert: bool = True, source: str = "economynext") -> int:
    """Feed items (title, url, published) -> stored IMF events, alerted when new."""
    found = []
    for it in items:
        seen = _colombo_day(it.get("published"))
        if not seen:
            continue
        c = classify(it.get("title") or "", seen, local=source == "economynext")
        if c:
            found.append({**c, "seen": seen, "title": it.get("title") or "", "url": it.get("url"), "source": it.get("source") or source})
    if not found:
        return 0
    from .lk_curve import retry_locked

    def write() -> list[dict[str, Any]]:
        with SessionLocal.begin() as s:
            return store(s, found)
    new = retry_locked(write)
    if new and alert:
        alert_new(new)
    return len(new)


def scan_headlines(days: int = 3, alert: bool = True) -> int:
    with SessionLocal() as s:
        rows = [{"title": h.title, "url": h.link, "published": h.published, "source": h.source} for h in
                s.scalars(select(Headline).where(Headline.published >= datetime.utcnow() - timedelta(days=days)))]
    return scan_items(rows, alert=alert, source="news")


QUERIES = ("IMF Sri Lanka review", "IMF approves Sri Lanka", "IMF clears Sri Lanka", "IMF staff level agreement Sri Lanka", "IMF mission Sri Lanka",
           "IMF board Sri Lanka", "IMF Sri Lanka target", "IMF Sri Lanka tranche")


def backfill(pages: int = 5, get: Any = None, sleep: float = 1.5) -> dict[str, Any]:
    """Once: EconomyNext's search feed for the IMF programme's history (no alerts)."""
    from .lk_rates import feed_items, fetch_feed
    get = get or fetch_feed
    out: dict[str, Any] = {"found": 0}
    for query in QUERIES:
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
    out["headlines"] = scan_headlines(days=30, alert=done)
    return out


# ---------------------------------------------------------------- alerts
def words(e: dict[str, Any]) -> str:
    k = e["kind"]
    rv = e.get("review")
    rtxt = (" (double review)" if rv == "double" else f" (review {rv})") if rv else ""
    if k == "imf_board":
        amt = f" US${e['amount']:,.0f}mn" if e.get("amount") else ""
        return f"IMF board approved{amt}{rtxt}" + (" despite a missed target" if e.get("miss") else "") + f": “{_clean(e['title'])[:140]}”"
    if k == "imf_sched":
        return f"IMF board meeting on Sri Lanka set for {e['on']:%d %b %Y}{rtxt}: “{_clean(e['title'])[:140]}”"
    return f"IMF {LABEL[k].lower()}{rtxt}: “{_clean(e['title'])[:140]}”"


TG = {"imf_board": "decision", "imf_sla": "decision", "imf_setback": "big", "imf_mission": "routine", "imf_sched": "routine"}
ICON = {"imf_board": "✅", "imf_sla": "\U0001f91d", "imf_setback": "⚠️", "imf_mission": "\U0001f9f3", "imf_sched": "\U0001f4c5"}


def alert_new(new: list[dict[str, Any]], today: date | None = None) -> dict[str, Any]:
    """Under the Sri Lanka rates & economy alert. Approvals and staff-level agreements reach Telegram like a rate decision;
    setbacks when big moves do; missions and dates go to the inbox. Only events seen in the last 3 days."""
    from . import rates_alerts
    today = today or date.today()
    items = []
    for e in new:
        if e["seen"] < today - timedelta(days=3):
            continue
        text = words(e)
        items.append({"kind": "rates", "symbol": None, "inbox": text, "key": f"rates:{e['id']}", "tg_level": TG[e["kind"]],
                      "rank": {"imf_board": 80, "imf_sla": 75, "imf_setback": 70}.get(e["kind"], 35),
                      "data": {"type": "imf", "event": e["kind"], "amount": e.get("amount"), "url": e.get("url"), "date": str(e["seen"])},
                      "telegram": f"{ICON[e['kind']]} <b>IMF</b> {text}" + (f"\n{e['url']}" if e.get("url") else "")})
    return rates_alerts.send(items) if items else {"events": 0, "telegram": 0}


# ---------------------------------------------------------------- reading
def _js(r: RateEvent) -> dict[str, Any]:
    return {"id": r.id, "kind": r.kind, "label": LABEL.get(r.kind, r.kind), "date": r.date.isoformat(), "title": r.title,
            "amount": r.actual, "review": review_no(r.title) or ("double" if DOUBLE.search(r.title) else None),
            "end": r.kind == "imf_mission" and bool(MISSION_END.search(r.title)), "source": r.source}


def next_review(s: Session, today: date | None = None) -> dict[str, Any] | None:
    """The admin's date if set; else the next announced board date; else ~6 months after the last approval (an estimate)."""
    import json
    today = today or date.today()
    p = s.get(Preference, NEXT_PREF)
    if p and p.value:
        try:
            v = json.loads(p.value)
            if v.get("date") and date.fromisoformat(v["date"]) >= today:
                return {"date": v["date"], "basis": "set", "note": v.get("note") or "entered by the admin"}
        except (ValueError, TypeError):
            pass
    sched = s.scalar(select(RateEvent).where(RateEvent.kind == "imf_sched", RateEvent.date >= today).order_by(RateEvent.date).limit(1))
    if sched:
        return {"date": sched.date.isoformat(), "basis": "announced", "note": sched.title}
    last = s.scalar(select(RateEvent).where(RateEvent.kind == "imf_board").order_by(RateEvent.date.desc()).limit(1))
    if not last:
        return None
    est = last.date + timedelta(days=REVIEW_GAP_DAYS)
    while est < today:
        est += timedelta(days=REVIEW_GAP_DAYS)
    approved = date.fromisoformat(PROGRAMME["approved"])
    end = date(approved.year + PROGRAMME["months"] // 12, approved.month, approved.day)
    if est > end >= today:                                   # the last review has to come before the programme ends
        return {"date": end.isoformat(), "basis": "estimate",
                "note": f"the programme ends on {end:%d %b %Y}, so its last review is due by then (the last approval was {last.date:%d %b %Y})"}
    if est > end:
        return None                                          # the programme is over: nothing scheduled
    return {"date": est.isoformat(), "basis": "estimate", "note": f"about six months after the last approval ({last.date:%d %b %Y})"}


def status(s: Session, today: date | None = None) -> dict[str, Any]:
    """Where the programme stands: the latest event of each kind, the timeline (newest first), the next review."""
    today = today or date.today()
    rows = list(s.scalars(select(RateEvent).where(RateEvent.kind.in_(KINDS)).order_by(RateEvent.date.desc())))
    past = [r for r in rows if r.date <= today]
    last = {k: next((_js(r) for r in past if r.kind == k), None) for k in KINDS if k != "imf_sched"}
    stage = None
    if past:
        newest = past[0]
        stage = {"imf_board": "approved", "imf_sla": "staff-level agreement, waiting for the board",
                 "imf_mission": "mission " + ("ended, no agreement yet" if MISSION_END.search(newest.title) else "under way"),
                 "imf_setback": "setback reported", "imf_sched": "board date set"}.get(newest.kind)
    return {"programme": PROGRAMME, "stage": stage, "last": last, "next": next_review(s, today),
            "timeline": [_js(r) for r in rows[:40]], "count": len(rows)}


def set_next(on: date | None, note: str | None = None) -> dict[str, Any]:
    import json
    with SessionLocal.begin() as s:
        if on is None:
            row = s.get(Preference, NEXT_PREF)
            if row is not None:
                s.delete(row)
        else:
            s.merge(Preference(key=NEXT_PREF, value=json.dumps({"date": on.isoformat(), "note": (note or "")[:200]})))
    return {"ok": True}


def hide(rid: str) -> dict[str, Any]:
    """The admin removes a wrongly read event."""
    if not rid.startswith("imf:"):
        return {"ok": False}
    with SessionLocal.begin() as s:
        row = s.get(RateEvent, rid)
        if row is not None:
            s.delete(row)
    return {"ok": row is not None}
