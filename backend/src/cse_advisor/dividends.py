"""Dividends and corporate actions for every listed company (DVD page, the CAL page, PORT income, dividend alerts).

Where it comes from (cse.lk's own JSON, the same endpoints its pages use; found in its site code 24 Nov 2026):
- approvedAnnouncement: every company's announcements of the last 7 days (read each evening and at start-up);
- getAnnouncementByCompany: one company's whole list back to 2012 (a one-time, resumable backfill);
- getAnnouncementById: the typed record of one announcement: symbol, dividend per share, XD and payment dates, interim /
  final, financial year; or a director's trades (analysis.news.parse_typed reads both).
Only corporate actions are kept (cash / scrip dividends, director dealings, rights, sub-divisions, capitalisations); no
announcement text is stored for companies the app doesn't track. One request a second, as everywhere else.

Studied: how far a price falls on its XD day against the dividend (the CSE's raw closes, so the drop is the real one).
Display and alerts only: no engine score uses any of it.
"""
from __future__ import annotations

import logging
import re
import statistics
import threading
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import settings
from .db import CorpEvent, ListedMeta, MarketClose, Preference, SessionLocal, UserAlert

log = logging.getLogger(__name__)
BACKFILL_KEY = "corp_events_backfill"
DEFAULT_KEY = "dividend_default_rule_made"
# the CSE's categories kept, and what each becomes (first match; "(DATES TO BE NOTIFIED)" variants included)
CATEGORIES: list[tuple[str, str]] = [("CASH DIVIDEND", "cash_dividend"), ("SCRIP DIVIDEND", "scrip_dividend"),
                                     ("DEALINGS BY DIRECTORS", "dealing"), ("RIGHTS ISSUE", "rights"),
                                     ("SUB-DIVISION", "subdivision"), ("CAPITALIZATION OF RESERVES", "capitalisation"),
                                     ("REPURCHASE OF SHARES", "buyback"), ("PRIVATE PLACEMENT", "placement"), ("SHARE SWAP", "share_swap"),
                                     ("MANDATORY OFFER", "mandatory_offer"), ("CORPORATE DISCLOSURE", "disclosure")]
# a generic "Corporate Disclosure" is kept only when its document is about who owns the company (its file name says so)
OWNERSHIP = re.compile(r"MANDATORY OFFER|TAKE-?OVER|SHARE ?HOLDING|\bSTAKE\b|PUBLIC HOLDING|SUBSTANTIAL|MAJOR SHAREHOLDER|CONTROLLING|"
                       r"ACQUISITION OF (?:\d|SHARES|A STAKE|ORDINARY)|DISPOSAL OF (?:\d|SHARES|ORDINARY|A STAKE)|SALE OF (?:\d|SHARES)|"
                       r"BLOCK (?:SALE|TRADE)|CROSSING|PRIVATE PLACEMENT|SHARE SWAP", re.I)
OWNERSHIP_KINDS = ("placement", "share_swap", "mandatory_offer", "disclosure")
_lock = threading.Lock()


def cfg() -> dict[str, Any]:
    return {"enabled": True, "backfill_years": 3, "backfill_years_dealings": 1, "heads_up_sessions": 3, "dividend_tax_pct": 15.0,
            **(settings().get("dividends") or {})}


def short(symbol: str) -> str:
    """'COMB.N0000' -> 'COMB'; a non-voting share keeps its class: 'COMB.X0000' -> 'COMB.X'."""
    root, _, cls = symbol.partition(".")
    return f"{root}.X" if cls.startswith("X") else root


def kind_of(category: str | None) -> str | None:
    c = (category or "").upper()
    return next((k for pat, k in CATEGORIES if pat in c), None)


def _day(v: Any) -> date | None:
    if not v:
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        pass
    for fmt in ("%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(str(v).strip(), fmt).date()
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------- the typed record -> rows (pure)
def label_of(base: dict[str, Any]) -> str | None:
    """'First interim 2026/27', 'Final 2025/26', 'First and final 2025/26'."""
    word = ("First and final" if base.get("firstAndFinal") else "Final" if base.get("typeFinalInt") or base.get("finalDividend")
            else "First interim" if base.get("typeFirstInt") else "Second interim" if base.get("typeSecondInt")
            else "Third interim" if base.get("typeThirdInt") else "Fourth interim" if base.get("typeFourthInt") else None)
    fy = base.get("financialYear")
    if word is None:
        r = re.sub(r"\s+", " ", str(base.get("remarks") or "")).strip()
        return (r[:100] or None) if r else (f"Dividend {fy}" if fy else None)
    return f"{word} {fy}" if fy else word


def symbol_map(symbols: list[str]) -> dict[str, dict[str, str]]:
    """'MELS' -> {'N': 'MELS.N0000', 'X': 'MELS.X0000'} (voting and non-voting shares)."""
    out: dict[str, dict[str, str]] = {}
    for s in symbols:
        m = re.match(r"^([A-Z0-9&]+)\.([NX])0000$", s or "")
        if m:
            out.setdefault(m.group(1), {})[m.group(2)] = s
    return out


def rows_from_typed(ann: dict[str, Any], typed: dict[str, Any], smap: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    """One announcement (list row + typed record) -> corp_events rows, one per listed share it concerns."""
    from .analysis.news import parse_typed
    base = (typed or {}).get("reqBaseAnnouncement") or {}
    cat = ann.get("announcementCategory") or ann.get("category") or ""
    kind = kind_of(cat)
    root = str(base.get("symbol") or "").strip().upper().split(".")[0]
    shares = smap.get(root) or {}
    if not kind or not shares:
        return []
    if kind == "disclosure":                              # typed = the detail record (announcement_detail): its document's name
        from .analysis.news import attachment_subject
        docs = (typed or {}).get("reqAnnouncementDocs") or []
        subject = next((x for x in (attachment_subject(d.get("fileUrl") or d.get("fileName")) for d in docs) if x), None)
        text = f"{subject or ''} {base.get('remarks') or ''}"
        if not OWNERSHIP.search(text):
            return []
        url = next((d.get("fileUrl") for d in docs if d.get("fileUrl")), None)
        return [{"announcement_id": int(ann.get("announcementId") or base.get("id")), "category": cat[:120], "kind": "ownership",
                 "announced": _day(base.get("dateOfAnnouncement") or ann.get("dateOfAnnouncement")), "symbol": shares.get("N") or shares.get("X"),
                 "xd": None, "payment": None, "dps": None, "label": (subject or str(base.get("remarks") or ""))[:120] or None,
                 "event": {"kind": "ownership", "subject": subject, "remarks": base.get("remarks"), "url": url}}]
    ev = parse_typed(base) if base else {"kind": "general"}
    announced = _day(base.get("dateOfAnnouncement") or ann.get("dateOfAnnouncement"))
    aid = int(ann.get("announcementId") or base.get("id"))
    common = {"announcement_id": aid, "category": cat[:120], "kind": kind, "announced": announced, "event": ev}
    if kind == "cash_dividend":
        out = []
        xd, pay, lab = _day(ev.get("xd")), _day(ev.get("payment")), label_of(base)
        voting, non = ev.get("dps"), ev.get("dps_non_voting")
        if "N" in shares and (voting or not non):
            out.append({**common, "symbol": shares["N"], "xd": xd, "payment": pay, "dps": float(voting) if voting else None, "label": lab})
        if "X" in shares and non:
            out.append({**common, "symbol": shares["X"], "xd": xd, "payment": pay, "dps": float(non), "label": lab})
        return out
    sym = shares.get("N") or shares.get("X")
    xd = _day(ev.get("xd")) if kind == "scrip_dividend" else None
    return [{**common, "symbol": sym, "xd": xd, "payment": _day(ev.get("payment")), "dps": None,
             "label": label_of(base) if kind == "scrip_dividend" else None}]


def store(s: Session, rows: list[dict[str, Any]]) -> int:
    n = 0
    for r in rows:
        have = s.scalar(select(CorpEvent).where(CorpEvent.announcement_id == r["announcement_id"], CorpEvent.symbol == r["symbol"]))
        if have is None:
            s.add(CorpEvent(**r))
            n += 1
        else:
            for k, v in r.items():
                setattr(have, k, v)
    return n


# ---------------------------------------------------------------- fetching
def listed_symbols(s: Session) -> list[str]:
    syms = set(s.scalars(select(ListedMeta.symbol)))
    syms |= set(s.scalars(select(MarketClose.symbol).where(MarketClose.date >= date.today() - timedelta(days=30)).distinct()))
    return sorted(syms)


SEEN_KEY = "corp_events_seen"


def _known_ids(s: Session) -> set[int]:
    """Announcements already read: those stored, and those read that concerned no listed share (kept, newest 3000)."""
    p = s.get(Preference, SEEN_KEY)
    return set(s.scalars(select(CorpEvent.announcement_id).distinct())) | set((p.value if p and isinstance(p.value, list) else []))


def _mark_seen(s: Session, ids: set[int]) -> None:
    p = s.get(Preference, SEEN_KEY)
    old = p.value if p and isinstance(p.value, list) else []
    s.merge(Preference(key=SEEN_KEY, value=sorted(set(old) | ids)[-3000:]))


def poll_recent(client: Any = None) -> dict[str, Any]:
    """The last 7 days, whole market: each new corporate action read once (evening run, start-up, Update now)."""
    if not cfg()["enabled"]:
        return {"skipped": "off"}
    if not _lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        from .cse_client import client as cse
        c = client or cse()
        listing = [a for a in c.approved_announcements() if kind_of(a.get("announcementCategory"))]
        with SessionLocal() as s:
            known, smap = _known_ids(s), symbol_map(listed_symbols(s))
        todo = [a for a in listing if int(a.get("announcementId") or 0) not in known]
        rows, read = [], set()
        for a in todo:                                      # network first ...
            aid = int(a["announcementId"])
            t = c.announcement_detail(aid) if kind_of(a.get("announcementCategory")) == "disclosure" else c.announcement_typed(aid)
            if t:                                           # an empty answer (an error) is tried again next time
                read.add(int(a["announcementId"]))
                rows += rows_from_typed(a, t, smap)
        with SessionLocal.begin() as s:                     # ... then one short write
            n = store(s, rows)
            _mark_seen(s, read)
            s.merge(Preference(key="corp_events_polled", value=datetime.utcnow().isoformat(timespec="seconds")))
        return {"listed": len(listing), "read": len(todo), "new_rows": n}
    except Exception as exc:  # noqa: BLE001
        log.warning("corporate actions: %s", exc)
        return {"error": str(exc)[:200]}
    finally:
        _lock.release()


def backfill_state(s: Session) -> dict[str, Any]:
    p = s.get(Preference, BACKFILL_KEY)
    return dict(p.value) if p and isinstance(p.value, dict) else {"done": [], "finished": False}


def backfill(client: Any = None, limit: int | None = None, today: date | None = None) -> dict[str, Any]:
    """Once, resumable: each listed company's own list, its corporate actions of the last few years (dividends 3,
    dealings 1; settings dividends.backfill_years*). Each company is saved as it finishes, so a restart carries on."""
    if not _lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        from .cse_client import client as cse
        c = client or cse()
        today = today or date.today()
        k = cfg()
        since = {"dealing": today - timedelta(days=int(365 * float(k["backfill_years_dealings"]))),
                 "disclosure": today - timedelta(days=60)}             # generic disclosures: only the last two months
        other = today - timedelta(days=int(365 * float(k["backfill_years"])))
        with SessionLocal() as s:
            st = backfill_state(s)
            syms, known = listed_symbols(s), _known_ids(s)
        smap = symbol_map(syms)
        done = set(st.get("done") or [])
        roots = [r for r in sorted(smap) if r not in done]
        out = {"companies": 0, "rows": 0, "left": len(roots)}
        for root in roots[:limit] if limit else roots:
            sym = smap[root].get("N") or smap[root].get("X")
            try:
                listing = c.announcements(sym)
            except Exception as exc:  # noqa: BLE001
                log.warning("backfill %s: %s", sym, exc)
                continue
            rows, read = [], set()
            for a in listing:
                kd = kind_of(a.get("announcementCategory"))
                d = _day(a.get("dateOfAnnouncement"))
                if not kd or d is None or d < since.get(kd, other) or int(a.get("announcementId") or 0) in known:
                    continue
                aid = int(a["announcementId"])
                t = c.announcement_detail(aid) if kd == "disclosure" else c.announcement_typed(aid)
                if t:
                    read.add(aid)
                    rows += rows_from_typed(a, t, smap)
            with SessionLocal.begin() as s:
                out["rows"] += store(s, rows)
                _mark_seen(s, read)
                st = backfill_state(s)
                st["done"] = sorted(set(st.get("done") or []) | {root})
                st["finished"] = len(st["done"]) >= len(smap)
                s.merge(Preference(key=BACKFILL_KEY, value=st))
            known |= read
            out["companies"] += 1
        out["left"] -= out["companies"]
        return out
    finally:
        _lock.release()


def catch_up() -> None:
    """At start-up: the last week, then the backfill if it hasn't finished (in this background thread)."""
    try:
        log.info("corporate actions: %s", poll_recent())
        with SessionLocal() as s:
            finished = backfill_state(s).get("finished")
        if not finished:
            log.info("corporate actions backfill: %s", backfill())
        ensure_default_rule()
        from . import flows, insiders
        insiders.ensure_default_rule()
        flows.ensure_default_rule()
    except Exception as exc:  # noqa: BLE001
        log.warning("corporate actions catch-up: %s", exc)


# ---------------------------------------------------------------- reading
def cash_dividends(s: Session, symbol: str | None = None, since: date | None = None) -> list[dict[str, Any]]:
    """Cash dividends with an XD date, one per (symbol, XD, amount): a dividend first announced without dates and then
    with them, or announced twice, counts once."""
    q = select(CorpEvent).where(CorpEvent.kind == "cash_dividend", CorpEvent.xd.is_not(None), CorpEvent.dps.is_not(None), CorpEvent.dps > 0)
    if symbol:
        q = q.where(CorpEvent.symbol == symbol)
    if since:
        q = q.where(CorpEvent.xd >= since)
    seen: dict[tuple[str, date, float], dict[str, Any]] = {}
    for e in s.scalars(q.order_by(CorpEvent.announced)):
        seen[(e.symbol, e.xd, round(e.dps, 4))] = {"symbol": e.symbol, "xd": e.xd, "payment": e.payment, "dps": e.dps, "label": e.label,
                                                   "announced": e.announced, "announcement_id": e.announcement_id}
    return sorted(seen.values(), key=lambda x: (x["xd"], x["symbol"]))


def last_closes(s: Session, symbols: list[str] | None = None) -> dict[str, tuple[date, float]]:
    sub = select(MarketClose.symbol, func.max(MarketClose.date).label("d")).group_by(MarketClose.symbol)
    if symbols is not None:
        sub = sub.where(MarketClose.symbol.in_(symbols))
    sub = sub.subquery()
    rows = s.execute(select(MarketClose.symbol, MarketClose.date, MarketClose.close)
                     .join(sub, (MarketClose.symbol == sub.c.symbol) & (MarketClose.date == sub.c.d)))
    return {sym: (d, c) for sym, d, c in rows if c}


def sessions_until(today: date, d: date) -> int:
    """Weekdays from today to d (the CSE's future holidays aren't known, so approximate)."""
    return int(np.busday_count(today, d))


def upcoming(s: Session, today: date | None = None, days: int = 60, mine: set[str] | None = None) -> list[dict[str, Any]]:
    """Cash dividends whose XD or payment date is from today to `days` ahead, with the yield of this one dividend."""
    today = today or date.today()
    end = today + timedelta(days=days)
    rows = [d for d in cash_dividends(s, since=today - timedelta(days=45))
            if today <= d["xd"] <= end or (d["payment"] and today <= d["payment"] <= end)]
    px = last_closes(s, sorted({r["symbol"] for r in rows}))
    meta = {m.symbol: m for m in s.scalars(select(ListedMeta).where(ListedMeta.symbol.in_([r["symbol"] for r in rows])))}
    out = []
    for r in rows:
        p = px.get(r["symbol"])
        m = meta.get(r["symbol"])
        xd_ahead = r["xd"] >= today
        out.append({**r, "name": m.name if m else None, "sector": m.sector if m else None, "price": p[1] if p else None,
                    "yield": (r["dps"] / p[1]) if p and p[1] else None, "mine": bool(mine and r["symbol"] in mine),
                    "sessions_to_xd": sessions_until(today, r["xd"]) if xd_ahead else None,
                    "last_cum_day": str(np.busday_offset(r["xd"], -1, roll="backward")) if xd_ahead else None,
                    "stage": "xd" if xd_ahead else "payment"})
    return sorted(out, key=lambda x: (x["xd"] if x["stage"] == "xd" else x["payment"], x["symbol"]))


def ranking(s: Session, today: date | None = None) -> list[dict[str, Any]]:
    """Every company by the cash dividends with an XD date in the last 12 months, against its latest close."""
    today = today or date.today()
    ttm: dict[str, dict[str, Any]] = {}
    for d in cash_dividends(s, since=today - timedelta(days=365)):
        if d["xd"] > today:
            continue
        t = ttm.setdefault(d["symbol"], {"dps": 0.0, "n": 0, "last_xd": None})
        t["dps"] += d["dps"]
        t["n"] += 1
        t["last_xd"] = d["xd"]
    nxt: dict[str, date] = {}
    for d in cash_dividends(s, since=today):
        nxt.setdefault(d["symbol"], d["xd"])
    syms = sorted(set(ttm) | set(nxt))
    px = last_closes(s, syms)
    meta = {m.symbol: m for m in s.scalars(select(ListedMeta).where(ListedMeta.symbol.in_(syms)))}
    out = []
    for sym in syms:
        t, p, m = ttm.get(sym), px.get(sym), meta.get(sym)
        out.append({"symbol": sym, "name": m.name if m else None, "sector": m.sector if m else None, "industry": m.industry if m else None,
                    "price": p[1] if p else None, "ttm_dps": round(t["dps"], 4) if t else None, "count": t["n"] if t else 0,
                    "yield": (t["dps"] / p[1]) if t and p and p[1] else None, "last_xd": t["last_xd"] if t else None, "next_xd": nxt.get(sym)})
    return sorted(out, key=lambda r: -(r["yield"] or 0))


# ---------------------------------------------------------------- the XD-day study (raw closes)
def xd_drop(closes: list[tuple[date, float]], xd: date, dps: float) -> dict[str, Any] | None:
    """The close before XD against the XD day's close: how much of the dividend came off the price. None when either
    close is missing nearby or the move looks like a split (beyond ±30%)."""
    before = [c for c in closes if c[0] < xd]
    after = [c for c in closes if c[0] >= xd]
    if not before or not after or (xd - before[-1][0]).days > 7 or (after[0][0] - xd).days > 5 or not before[-1][1] or not dps:
        return None
    p0, p1 = before[-1][1], after[0][1]
    if abs(p1 / p0 - 1) > 0.3:
        return None
    return {"xd": xd, "dps": dps, "before": p0, "after": p1, "drop": p0 - p1, "ratio": (p0 - p1) / dps, "div_pct": dps / p0}


def xd_study(s: Session, symbol: str | None = None, today: date | None = None) -> dict[str, Any]:
    """Median share of the dividend that came off the price on XD day: one stock, or the whole market. Dividends under
    1% of the price are left out (the price tick swamps them), as on the stock's CN tab (analysis.reactions.xd_drop)."""
    today = today or date.today()
    divs = [d for d in cash_dividends(s, symbol) if d["xd"] <= today]
    by: dict[str, list[dict[str, Any]]] = {}
    for d in divs:
        by.setdefault(d["symbol"], []).append(d)
    each = []
    for sym, ds in by.items():
        lo, hi = min(d["xd"] for d in ds) - timedelta(days=10), max(d["xd"] for d in ds) + timedelta(days=7)
        closes = [(dd, c) for dd, c in s.execute(select(MarketClose.date, MarketClose.close).where(
            MarketClose.symbol == sym, MarketClose.date >= lo, MarketClose.date <= hi).order_by(MarketClose.date)) if c]
        for d in ds:
            x = xd_drop(closes, d["xd"], d["dps"])
            if x and x["div_pct"] >= 0.01:
                each.append({"symbol": sym, **x})
    ratios = [e["ratio"] for e in each]
    out: dict[str, Any] = {"n": len(each), "median_ratio": statistics.median(ratios) if ratios else None,
                           "share_full": (sum(r >= 0.9 for r in ratios) / len(ratios)) if ratios else None}
    if symbol:
        out["each"] = sorted(each, key=lambda e: e["xd"], reverse=True)[:12]
    return out


# ---------------------------------------------------------------- alerts: XD coming, payment day
def ensure_default_rule() -> None:
    """The Telegram owner gets dividend alerts for their lists and portfolio once (deleting it is respected)."""
    from . import accounts
    from .alerts import MY_LISTS
    with SessionLocal.begin() as s:
        if s.get(Preference, DEFAULT_KEY) is not None:
            return
        owner = accounts.telegram_owner(s)
        if s.scalar(select(UserAlert.id).where(UserAlert.user_id == owner, UserAlert.kind == "dividend")) is None:
            s.add(UserAlert(user_id=owner, symbol=MY_LISTS, kind="dividend", params={"telegram": True}))
        s.add(Preference(key=DEFAULT_KEY, value=True))


def due_items(s: Session, today: date, symbols: set[str], held: dict[str, dict[date, int]] | None = None) -> list[dict[str, Any]]:
    """Alerts due today for these stocks: XD within heads_up_sessions trading days, and payment day (with what you get)."""
    k = cfg()
    n = int(k["heads_up_sessions"])
    tax = float(k["dividend_tax_pct"]) / 100
    out = []
    for d in cash_dividends(s, since=today - timedelta(days=60)):
        if d["symbol"] not in symbols:
            continue
        name = short(d["symbol"])
        if d["xd"] > today and 1 <= sessions_until(today, d["xd"]) <= n:
            cum = np.busday_offset(d["xd"], -1, roll="backward")
            text = (f"{name} goes ex-dividend on {d['xd']:%a %d %b} (LKR {d['dps']:g} a share{', ' + d['label'] if d['label'] else ''}): "
                    f"buy by {date.fromisoformat(str(cum)):%a %d %b} to get it" + (f"; paid {d['payment']:%d %b}" if d["payment"] else "") + ".")
            out.append({"symbol": d["symbol"], "key": f"dvd:xd:{d['symbol']}:{d['xd']}", "text": text, "data": {"type": "xd", **_j(d)}})
        if d["payment"] == today:
            q = (held or {}).get(d["symbol"], {}).get(d["xd"], 0)
            if not q:
                continue
            gross = q * d["dps"]
            text = (f"{name} dividend paid today: {q:,} shares × LKR {d['dps']:g} = LKR {gross:,.2f}, "
                    f"LKR {gross * (1 - tax):,.2f} after {tax * 100:g}% tax.")
            out.append({"symbol": d["symbol"], "key": f"dvd:pay:{d['symbol']}:{d['xd']}", "text": text,
                        "data": {"type": "payment", "shares": q, "net": round(gross * (1 - tax), 2), **_j(d)}})
    return out


def _j(d: dict[str, Any]) -> dict[str, Any]:
    return {k: (str(v) if isinstance(v, date) else v) for k, v in d.items() if k in ("xd", "payment", "dps", "label")}


def alert_due(today: date | None = None) -> dict[str, Any]:
    """Each morning: every active dividend rule's stocks; inbox for all, Telegram for the owner's rules that want it."""
    import html
    from . import accounts, alerts, income, telegram_bot
    from .alerts import MARKET, MY_LISTS
    today = today or date.today()
    ensure_default_rule()
    events, tg = 0, []
    with SessionLocal() as s:
        rules = list(s.scalars(select(UserAlert).where(UserAlert.kind == "dividend", UserAlert.active.is_(True))))
        owner = accounts.telegram_owner(s)
        every = set(listed_symbols(s))
        plans = []
        for r in rules:
            syms = accounts.user_symbols(s, r.user_id) if r.symbol == MY_LISTS else every if r.symbol == MARKET else {r.symbol}
            plans.append((r, due_items(s, today, set(syms), income.shares_on_xd(s, r.user_id))))
    for r, items in plans:
        with SessionLocal.begin() as s:
            for it in items:
                if alerts._emit(s, r.user_id, it["symbol"], "dividend", it["text"], it["key"], r.id, data=it["data"]) is None:
                    continue
                events += 1
                if r.user_id == owner and (r.params or {}).get("telegram", True):
                    tg.append(it["text"])
    if tg and telegram_bot.enabled():
        telegram_bot.send_text("💰 <b>Dividends</b>\n" + "\n".join(f"• {html.escape(t)}" for t in tg[:15]))
    return {"events": events, "telegram": len(tg)}
