"""The results watcher: every few minutes (06:00-23:00, every day) it reads cse.lk's market-wide list of new financial
statements, reads each new quarterly statement's EPS (earnings_data), builds the earnings card and signal, and alerts:
the inbox of every account whose "results" rule matches, and the Telegram owner straight away (one grouped message per poll).

Each statement alerts once (inbox key res:<report id>), so a restart or a second pass never repeats it. A statement read
long after it went up (the app was off) says so. Display and alerts only: no engine verdict changes."""
from __future__ import annotations

import html
import logging
import threading
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select

from .config import settings
from .db import EarningsQuarter, FinancialReport, Preference, SessionLocal, UserAlert

log = logging.getLogger(__name__)
WATCH_KEY = "results_watch_at"
DEFAULT_KEY = "results_default_rule_made"
_lock = threading.Lock()
GRADE_ICON = {"STRONG BEAT": "🟢", "TURNAROUND": "🟢", "BEAT": "🟢", "IN LINE": "⚪", "MISS": "🔴", "LOSS": "🔴"}


def cfg() -> dict[str, Any]:
    return (settings().get("earnings") or {}).get("watch") or {}


def in_window(now: datetime) -> bool:
    c = cfg()
    return int(c.get("from_hour", 6)) <= now.hour < int(c.get("to_hour", 23))


# ---------------------------------------------------------------- polling
def poll(force: bool = False) -> dict[str, Any]:
    """One look at cse.lk's statement list. Called by the scheduler; skipped outside the hours unless forced."""
    from .cse_client import now_local
    now = now_local().replace(tzinfo=None)
    if not force and not in_window(now):
        return {"skipped": "outside the watch hours"}
    if not _lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        from . import earnings_data
        results = earnings_data.read_new()
        with SessionLocal.begin() as s:
            p = s.get(Preference, WATCH_KEY) or Preference(key=WATCH_KEY, value=None)
            p.value = datetime.utcnow().isoformat()
            s.add(p)
        sent = notify(results, now)
        if results:
            log.info("results watcher: %d statement(s) read, %d alert(s)", len(results), sent["events"])
        return {"read": len(results), **sent}
    except Exception as exc:
        log.warning("results watcher failed: %s", exc)
        return {"error": str(exc)[:200]}
    finally:
        _lock.release()


def last_poll(s) -> datetime | None:
    p = s.get(Preference, WATCH_KEY)
    try:
        return datetime.fromisoformat(p.value) if p and p.value else None
    except ValueError:
        return None


# ---------------------------------------------------------------- who wants what
def ensure_default_rule() -> None:
    """The Telegram owner gets "every result, whole market" once (the user's choice, 11 Nov 2026). Deleting it is respected."""
    from . import accounts
    with SessionLocal.begin() as s:
        if s.get(Preference, DEFAULT_KEY) is not None:
            return
        owner = accounts.telegram_owner(s)
        have = s.scalar(select(UserAlert.id).where(UserAlert.user_id == owner, UserAlert.kind == "results"))
        if have is None:
            s.add(UserAlert(user_id=owner, symbol="*", kind="results", params={"min_grade": "any"}))
        s.add(Preference(key=DEFAULT_KEY, value=True))


def _wants(rule: UserAlert, symbol: str, grade: str | None, lists: dict[str, set[str]]) -> bool:
    from .alerts import GRADE_MIN, MARKET, MY_LISTS
    if rule.symbol == MY_LISTS:
        if symbol not in lists.setdefault(rule.user_id, _user_symbols(rule.user_id)):
            return False
    elif rule.symbol != MARKET and rule.symbol != symbol:
        return False
    need = GRADE_MIN.get((rule.params or {}).get("min_grade", "any"))
    return need is None or grade in need


def _user_symbols(uid: str) -> set[str]:
    from . import accounts
    with SessionLocal() as s:
        return set(accounts.user_symbols(s, uid))


# ---------------------------------------------------------------- the message
def _f2(v: float | None) -> str:
    return "–" if v is None else f"{v:,.2f}"


def _f4(v: float | None) -> str:
    """EPS and the ratios worked out from it: four decimals, so the figures can be checked by hand."""
    return "–" if v is None else f"{v:,.4f}"


def _pct(v: float | None) -> str:
    from .analysis.earnings import pct_text
    return pct_text(v)


def describe(r: dict[str, Any], snap: dict[str, Any] | None, now: datetime) -> dict[str, Any]:
    """One statement as inbox text and a Telegram block. `r` is earnings_data.read_report's result."""
    sym = r["symbol"]
    short = sym.split(".")[0]
    released = datetime.fromisoformat(r["released_at"]) if r.get("released_at") else None
    late_min = int(cfg().get("late_minutes", 30))
    late = released is not None and (now - released) > timedelta(minutes=late_min)
    when = released.strftime("%a %d %b %H:%M") if released else "?"
    lat = (snap or {}).get("latest") or {}
    label = lat.get("label") if lat.get("period") == r.get("period") else None
    if label is None and r.get("period"):
        from .analysis.earnings import quarter_label
        label = quarter_label(date.fromisoformat(r["period"]))["label"]
    sig = (snap or {}).get("signal") or {}
    c = (snap or {}).get("card") or {}
    ok = r.get("status") == "verified" and snap and snap.get("available") and lat.get("period") == r.get("period")
    link = f'<a href="{html.escape(r["url"])}">statement</a>' if r.get("url") else ""
    late_txt = f" (caught up late: posted {when})" if late else ""
    head = f"<b>{html.escape(short)}</b> {html.escape(label or '')} results · posted {when}"
    if not ok:
        why = {"unreadable": "the statement is a scanned image", "no_eps": "its EPS line could not be read",
               "unverified": f"EPS read as {_f4(r.get('eps_read'))} but not confirmed", "skipped": "no quarter-end in its title",
               "error": "it could not be downloaded"}.get(r.get("status") or "", "it could not be read")
        tg = f"⚠️ {head}\nFigures need a check: {why}. {link}"
        data = {"label": label, "period": r.get("period"), "needs_check": True, "why": why, "eps_read": r.get("eps_read"),
                "url": r.get("url"), "late": late}
        return {"symbol": sym, "rank": -1, "telegram": tg, "inbox": f"{label or ''} results out{late_txt}: figures need a check ({why}).",
                "grade": None, "late": late, "data": data}
    rows = [f"{GRADE_ICON.get(sig.get('grade') or '', '📊')} {head}",
            f"EPS (LKR) {_f4(lat.get('eps'))} (YoY {_pct(c.get('yoy_q'))}, QoQ {_pct(c.get('qoq'))})"]
    if c.get("complete"):
        rows.append(f"TTM {_f4(c['ttm'])} → fwd {_f4(c['fwd_ttm'])} · CMP {_f2((snap.get('price') or {}).get('price'))} · P/E {_f4(c.get('pe'))}"
                    + (f" (fwd {_f4(c.get('fwd_pe'))})" if c.get("fwd_pe") else ""))
        grid = snap.get("grid") or []
        if grid:
            rows.append("Value " + " · ".join(f"@{g['per']:.4f} {_f2(g['value'])} ({g['increase']:+.0%})" for g in grid[1:4]))
    if sig.get("gradable"):
        rows.append(f"<b>{html.escape(sig['label'])}</b>")
        for n in sig.get("notes") or []:
            rows.append("⚠️ " + html.escape(n))
    else:
        rows.append(html.escape(f"Not graded: {sig.get('why')}"))
    if (snap.get("extras") or {}).get("seasonality", {}) and snap["extras"]["seasonality"].get("warning"):
        rows.append("⚠️ seasonal quarter: the forward TTM may be too rosy")
    if late:
        rows.append(f"(caught up late: the app was not watching when it was posted)")
    rows.append(link)
    inbox = (f"{label} results{late_txt}: EPS (LKR) {_f4(lat.get('eps'))} (YoY {_pct(c.get('yoy_q'))}, QoQ {_pct(c.get('qoq'))})"
             + (f", P/E {_f4(c.get('pe'))}" if c.get("pe") else "") + (f" · {sig['label']}" if sig.get("label") else " · not graded"))
    data = {"label": label, "period": r.get("period"), "needs_check": False, "eps": lat.get("eps"), "yoy_q": c.get("yoy_q"),
            "qoq": c.get("qoq"), "pe": c.get("pe"), "grade": sig.get("grade"), "valuation": sig.get("valuation"),
            "reaction": sig.get("reaction"), "rank": sig.get("rank"), "signal": sig.get("label"), "url": r.get("url"), "late": late}
    return {"symbol": sym, "rank": sig.get("rank") if sig.get("rank") is not None else 0, "telegram": "\n".join(x for x in rows if x),
            "inbox": inbox, "grade": sig.get("grade"), "late": late, "data": data}


# ---------------------------------------------------------------- alerting
def notify(results: list[dict[str, Any]], now: datetime | None = None) -> dict[str, Any]:
    """Inbox events for every matching rule, then one grouped Telegram message to the owner for what was new to them."""
    from . import accounts, alerts, telegram_bot
    from .analysis import earnings
    from .cse_client import now_local
    now = now or now_local().replace(tzinfo=None)
    keep = timedelta(days=int(cfg().get("catch_up_days", 3)))
    todo = [r for r in results if r.get("symbol") and r.get("report_id") and r.get("status") != "skipped"
            and r.get("released_at") and now - datetime.fromisoformat(r["released_at"]) <= keep]
    if not todo:
        return {"events": 0, "telegram": 0}
    ensure_default_rule()
    with SessionLocal() as s:
        rules = list(s.scalars(select(UserAlert).where(UserAlert.kind == "results", UserAlert.active.is_(True))))
        owner = accounts.telegram_owner(s)
    lists: dict[str, set[str]] = {}
    items, events = [], []
    for r in todo:
        try:
            with SessionLocal() as s:
                snap = earnings.snapshot(s, r["symbol"])
        except Exception as exc:
            log.warning("earnings card for %s failed: %s", r["symbol"], exc)
            snap = None
        d = describe(r, snap, now)
        to_owner = False
        with SessionLocal.begin() as s:
            for rule in rules:
                if not _wants(rule, r["symbol"], d["grade"], lists):
                    continue
                ev = alerts._emit(s, rule.user_id, r["symbol"], "results", d["inbox"], f"res:{r['report_id']}", rule.id, data=d.get("data"))
                if ev:
                    events.append(ev)
                    to_owner |= rule.user_id == owner
                    rr = s.get(UserAlert, rule.id)
                    rr.last_fired, rr.fired_count = datetime.utcnow(), (rr.fired_count or 0) + 1
        if to_owner:
            items.append(d)
    sent = 0
    if items and telegram_bot.enabled():
        items.sort(key=lambda x: -x["rank"])
        head = f"📊 <b>{len(items)} new result{'s' if len(items) > 1 else ''}</b>\n\n" if len(items) > 1 else ""
        telegram_bot.send_text(head + "\n\n".join(x["telegram"] for x in items))
        sent = len(items)
    return {"events": len(events), "telegram": sent}


# ---------------------------------------------------------------- older inbox entries
_NUM = r"(-?[\d,]+(?:\.\d+)?)"


def _read_pct(s: str | None) -> float | None:
    import re
    m = re.match(r"\s*([+-]?\d+(?:\.\d+)?)%", s or "")
    return float(m.group(1)) / 100 if m else None


def parse_inbox_text(text: str) -> dict[str, Any] | None:
    """The details of a results alert written before entries carried them, read back from its own text (what was sent,
    not today's figures). None when the text is not a results line this app writes."""
    import re
    from .analysis.earnings import GRADE_POINTS, REACTION_POINTS, VALUATION_POINTS, rank_points
    m = re.match(r"^([A-Z]{3}-[A-Z]{3} \d{2}) results", text or "")
    if not m:
        return None
    out: dict[str, Any] = {"label": m.group(1), "late": "caught up late" in text}
    if "need a check" in text:
        why = re.search(r"need a check \((.*)\)\.?$", text)
        read = re.search(r"EPS read as " + _NUM, text)
        out.update(needs_check=True, why=why.group(1) if why else None, eps_read=float(read.group(1).replace(",", "")) if read else None)
        return out
    eps = re.search(r"EPS " + _NUM, text)
    yoy = re.search(r"YoY ([^,)]+)", text)
    qoq = re.search(r"QoQ ([^,)]+)", text)
    pe = re.search(r"P/E " + _NUM, text)
    tail = [x.strip() for x in text.split(" · ")[1:]]
    grade = next((x for x in tail if x in GRADE_POINTS), None)
    val = next((x for x in tail if x in VALUATION_POINTS), None)
    react = next((x for x in tail if x in REACTION_POINTS), None)
    out.update(needs_check=False, eps=float(eps.group(1).replace(",", "")) if eps else None, yoy_q=_read_pct(yoy.group(1) if yoy else None),
               qoq=_read_pct(qoq.group(1) if qoq else None), pe=float(pe.group(1).replace(",", "")) if pe else None,
               grade=grade, valuation=val, reaction=react, rank=rank_points(grade, val, react),
               signal=" · ".join(x for x in (grade, val, react) if x) or None)
    return out


def backfill_event_data(days: int = 14) -> int:
    """Give recent results entries made before 12 Nov 2026 their details (so the inbox can rank, chip and fold them)."""
    from .db import AlertEvent
    from .earnings_data import report_url
    n = 0
    with SessionLocal.begin() as s:
        for e in s.scalars(select(AlertEvent).where(AlertEvent.kind == "results", AlertEvent.data.is_(None),
                                                    AlertEvent.at >= datetime.utcnow() - timedelta(days=days))):
            d = parse_inbox_text(e.text)
            if d is None:
                continue
            rid = (e.key or "").removeprefix("res:")
            rep = s.get(FinancialReport, int(rid)) if rid.isdigit() else None
            d["url"] = report_url(rep) if rep else None
            e.data = d
            n += 1
    return n


# ---------------------------------------------------------------- results due
def next_due(s, symbol: str, today: date) -> dict[str, Any] | None:
    """When the next quarter's statement is expected: the same quarter's release date last year + one year, capped at the
    CSE deadline (45 days after the quarter; 60 for the financial year's last quarter, whose interim also comes later)."""
    from .analysis.earnings import fy_end_month, quarter_label
    from .analysis.eps_reader import q_back
    last = s.scalar(select(EarningsQuarter.period_end).where(EarningsQuarter.symbol == symbol, EarningsQuarter.eps.is_not(None))
                    .order_by(EarningsQuarter.period_end.desc()))
    if last is None:
        return None
    nxt = q_back(last, -1)
    if nxt >= today:
        return None                                              # that quarter has not ended yet
    from .earnings_data import report_period
    out_already = any(report_period(r) == nxt for r in s.scalars(select(FinancialReport).where(
        FinancialReport.symbol == symbol, FinancialReport.kind == "quarterly", FinancialReport.uploaded >= datetime.combine(nxt, datetime.min.time()))))
    if out_already:
        return None                                              # posted already (perhaps not readable): not "due"
    fy_m, _ = fy_end_month(s, symbol)
    lbl = quarter_label(nxt, fy_m)
    deadline = nxt + timedelta(days=60 if nxt.month == fy_m else 45)
    prev = s.scalar(select(EarningsQuarter.released_at).where(EarningsQuarter.symbol == symbol, EarningsQuarter.period_end == q_back(nxt, 4)))
    expected = min(prev.date() + timedelta(days=365), deadline) if prev else deadline
    return {"symbol": symbol, "period": str(nxt), **lbl, "expected": str(expected), "deadline": str(deadline),
            "basis": "same quarter last year" if prev else "CSE deadline", "days": (expected - today).days, "overdue": today > deadline}


def due_heads_up(today: date | None = None, days: int = 7) -> dict[str, Any]:
    """Morning note: each account's stocks whose results are expected within `days` (inbox; Telegram for the owner)."""
    from . import accounts, alerts, telegram_bot
    from .cse_client import now_local
    today = today or now_local().date()
    with SessionLocal() as s:
        owner = accounts.telegram_owner(s)
        users = {r.user_id for r in s.scalars(select(UserAlert).where(UserAlert.kind == "results", UserAlert.active.is_(True)))} | {owner}
    out = {}
    for uid in users:
        syms = sorted(_user_symbols(uid))
        with SessionLocal() as s:
            due = [d for d in (next_due(s, x, today) for x in syms) if d and (d["days"] <= days)]
        if not due:
            continue
        due.sort(key=lambda d: d["expected"])
        text = "Results due: " + "; ".join(f"{d['symbol'].split('.')[0]} {d['label']} ~{d['expected']}" + (" (OVERDUE)" if d["overdue"] else "") for d in due)
        with SessionLocal.begin() as s:
            ev = alerts._emit(s, uid, None, "results_due", text, f"due:{today}")
        if ev and uid == owner and telegram_bot.enabled():
            telegram_bot.send_text("📅 <b>Results due this week</b>\n" + "\n".join(
                f"{html.escape(d['symbol'].split('.')[0])} {d['label']}: ~{d['expected']} ({d['basis']})" + (" ⚠️ overdue" if d["overdue"] else "")
                for d in due))
        out[uid] = len(due)
    return out


def market_due(s, today: date, days: int = 14) -> list[dict[str, Any]]:
    """Every listed company's expected results date within `days` (for the calendar and the Results page)."""
    from .db import EarningsCompany
    syms = [c.symbol for c in s.scalars(select(EarningsCompany).where(EarningsCompany.tv_latest.is_not(None)))]
    out = [d for d in (next_due(s, x, today) for x in syms) if d and -3 <= d["days"] <= days]
    return sorted(out, key=lambda d: d["expected"])
