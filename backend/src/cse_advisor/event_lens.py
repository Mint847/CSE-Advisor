"""The event layer: the dated events that concern one stock, for its chart (28 Nov 2026).

A fourth "lens" beside the three engines. The company's own events (results with their grade, dividends, ex-dates,
director dealings, material announcements, headlines) and, from phase E2 on, market-wide events routed to the stock
with the reason it is linked (rates, world shocks, monthly drivers, laws). Each carries what the price did afterwards
against the ASPI and, where there is evidence, what usually follows.

Display only: nothing here is scored into the engines or the BUY rules (the user's choice, 27 Nov 2026).

An EventMark: {id, family, kind, scope, at, session, time, title, detail, url, source, importance 1-5, tone, letter,
link {basis, text}, realized {r0, x0, x5, x20, done} | None, expected {dir, text, n, basis} | None, window, future, others}
"""
from __future__ import annotations

import statistics
import threading
import time as _time
from collections import defaultdict
from datetime import date, datetime, time as dtime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import Announcement, CorpEvent, EarningsQuarter, FinancialReport, Headline, MarketDaily, RateEvent, Security

CLOSE = dtime(14, 30)
OPEN = dtime(9, 30)
INTRADAY = {"1m", "5m", "15m", "1h", "4h"}
MIN_N = 8                                # a stock's own habit for an event kind needs this many complete events
LETTER = {"results": "E", "dividend": "D", "xd": "X", "payment": "P", "insider": "I", "announcement": "A", "news": "N",
          "results_due": "E", "agm": "G", "decision": "R", "inflation": "%", "auction": "T", "shock": "W", "fx": "$",
          "driver": "M", "policy": "L", "imf": "F", "rating": "C"}
MATERIAL = {"mna": 4, "disposal": 3, "investment": 3, "rating": 3, "rights_issue": 4, "bonus_issue": 3, "share_split": 3,
            "buyback": 3, "dilution": 4, "management_exit": 3, "red_flag": 5, "suspension": 5, "litigation": 4, "non_compliance": 4}
NAME = {"results": "results", "news": "headlines about it", "xd": "ex-dividend days", "dividend": "dividend declarations",
        "insider": "director dealings", "announcement": "material announcements"}
GOOD = {"STRONG BEAT": 0.8, "TURNAROUND": 0.6, "BEAT": 0.4, "IN LINE": 0.0, "MISS": -0.5, "LOSS": -0.7}


# ---------------------------------------------------------------- prices and the session rule
def closes_for(s: Session, symbol: str) -> pd.Series:
    from .earnings_data import closes
    df = closes(s, symbol)
    if df.empty:
        return pd.Series(dtype=float)
    c = df["close"].astype(float)
    return c[c > 0][~c.index.duplicated(keep="last")].sort_index()


def aspi_series(s: Session) -> pd.Series:
    rows = s.execute(select(MarketDaily.date, MarketDaily.aspi).where(MarketDaily.aspi.is_not(None))).all()
    return pd.Series({pd.Timestamp(d): float(v) for d, v in rows}).sort_index() if rows else pd.Series(dtype=float)


def first_session(days: pd.DatetimeIndex, when: datetime, timed: bool = True) -> int | None:
    """The first session that could react: an item published at or after 14:30 counts from the next session; a date
    alone (an XD date, a decision day) from that date."""
    d = pd.Timestamp(when.date())
    i = int(days.searchsorted(d))
    if timed and i < len(days) and days[i] == d and when.time() >= CLOSE:
        i += 1
    return i if i < len(days) else None


def realized(closes: pd.Series, aspi: pd.Series, when: datetime, timed: bool = True) -> dict[str, Any] | None:
    """The move from the close before the first reacting session: that session, 5 and 20 sessions, raw and vs the ASPI (%)."""
    if len(closes) < 3:
        return None
    i = first_session(closes.index, when, timed)
    if i is None or i < 1:
        return None
    base = float(closes.iloc[i - 1])
    if not base:
        return None
    a = aspi.reindex(closes.index).ffill() if len(aspi) else None
    out: dict[str, Any] = {"session": str(closes.index[i].date()), "done": 0}
    for key, span in (("0", 1), ("5", 5), ("20", 20)):
        j = i + span - 1
        if j >= len(closes):
            break
        r = float(closes.iloc[j]) / base - 1
        out[f"r{key}"] = round(r * 100, 2)
        if a is not None and pd.notna(a.iloc[i - 1]) and pd.notna(a.iloc[j]) and a.iloc[i - 1]:
            out[f"x{key}"] = round((r - (float(a.iloc[j]) / float(a.iloc[i - 1]) - 1)) * 100, 2)
        out["done"] = span
    if out["done"] < 5 and i < len(closes):                     # still inside the window: so far
        j = len(closes) - 1
        r = float(closes.iloc[j]) / base - 1
        out["so_far"] = {"sessions": j - i + 1, "r": round(r * 100, 2)}
        if a is not None and pd.notna(a.iloc[i - 1]) and pd.notna(a.iloc[j]) and a.iloc[i - 1]:
            out["so_far"]["x"] = round((r - (float(a.iloc[j]) / float(a.iloc[i - 1]) - 1)) * 100, 2)
    return out


def bar_time(at: datetime, session: str | None, tf: str, timed: bool) -> str:
    """Where the pin goes for this timeframe: the reacting session's date (daily / weekly bars snap into their week); on
    intraday charts the exact time inside the session, else that session's 09:30 bar."""
    if tf not in INTRADAY:
        return session or at.date().isoformat()
    if timed and OPEN <= at.time() < CLOSE:
        return at.strftime("%Y-%m-%d %H:%M")
    return f"{session or at.date().isoformat()} 09:30"


# ---------------------------------------------------------------- the company's own events
def _mark(family: str, kind: str, at: datetime, title: str, *, scope: str = "company", detail: str = "", url: str | None = None,
          source: str = "", importance: int = 2, tone: float | None = None, key: str | None = None, timed: bool = True,
          link: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    return {"id": f"ev:{family}:{kind}:{key or at.isoformat(timespec='minutes')}", "family": family, "kind": kind, "scope": scope,
            "at": at.isoformat(timespec="minutes"), "timed": timed, "title": title, "detail": detail, "url": url, "source": source,
            "importance": max(1, min(5, int(importance))), "tone": None if tone is None else round(float(tone), 2),
            "letter": LETTER.get(kind, "•"), "link": link or {"basis": "direct", "text": "the company's own event"}, **extra}


def _results(s: Session, symbol: str) -> list[dict[str, Any]]:
    from .analysis import earnings as E
    from .earnings_data import report_url
    out = []
    qs = list(s.scalars(select(EarningsQuarter).where(EarningsQuarter.symbol == symbol, EarningsQuarter.eps.is_not(None))
                        .order_by(EarningsQuarter.period_end)))
    reports = {r.id: r for r in s.scalars(select(FinancialReport).where(FinancialReport.symbol == symbol))}
    fy_m, _ = E.fy_end_month(s, symbol)
    used_reports = set()
    for q in qs:
        rel = q.released_at
        if rel is None:
            continue
        known = {x.period_end: x.eps for x in qs if x.period_end <= q.period_end
                 and (x.period_end == q.period_end or (x.released_at is not None and x.released_at < rel))}
        c = E.card(known, q.period_end, None)
        sig = E.signal(c, q.status or "", {}, None)
        grade = sig.get("grade") if sig.get("gradable") else None
        yoy = c.get("yoy_q")
        lbl = E.quarter_label(q.period_end, fy_m)
        title = f"Results {lbl.get('label') or q.period_end}: EPS {q.eps:,.2f}" + (f" ({yoy:+.0%} on a year ago)" if yoy is not None else "")
        rep = reports.get(q.report_id) if q.report_id else None
        if q.report_id:
            used_reports.add(q.report_id)
        out.append(_mark("company", "results", rel, title + (f" · {grade}" if grade else ""), detail=sig.get("grade_why") or "",
                         url=report_url(rep) if rep else None, source="CSE statement", importance=4 if grade in ("STRONG BEAT", "MISS", "LOSS", "TURNAROUND") else 3,
                         tone=GOOD.get(grade) if grade else None, key=str(q.period_end), grade=grade))
    for r in reports.values():                                     # statements the EPS reader has not (yet) placed
        if r.kind != "quarterly" or not r.uploaded or r.id in used_reports:
            continue
        if any(abs((datetime.fromisoformat(m["at"]) - r.uploaded).total_seconds()) < 3 * 86400 for m in out):
            continue
        out.append(_mark("company", "results", r.uploaded, f"Results posted: {r.title}", url=report_url(r), source="CSE statement",
                         importance=3, key=f"r{r.id}"))
    return out


def _dividends(s: Session, symbol: str, today: date) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    from .dividends import cash_dividends
    past, future = [], []
    px = closes_for(s, symbol)
    for d in cash_dividends(s, symbol):
        price = float(px[: pd.Timestamp(d["announced"] or d["xd"])].iloc[-1]) if len(px) and len(px[: pd.Timestamp(d["announced"] or d["xd"])]) else None
        y = d["dps"] / price if price else None
        yl = f" ({y:.1%} yield)" if y else ""
        imp = 4 if y and y >= 0.05 else 3 if y and y >= 0.02 else 2
        if d["announced"]:
            past.append(_mark("company", "dividend", datetime.combine(d["announced"], dtime(15, 0)),
                              f"Dividend Rs {d['dps']:,.2f} declared{yl}, XD {d['xd']:%d %b}", detail=d.get("label") or "",
                              source="CSE announcement", importance=imp, tone=0.3, key=f"{d['xd']}:{d['dps']}", timed=False))
        xd_at = datetime.combine(d["xd"], OPEN)
        (past if d["xd"] <= today else future).append(
            _mark("company" if d["xd"] <= today else "future", "xd", xd_at, f"Ex-dividend Rs {d['dps']:,.2f}{yl}",
                  detail="the price usually drops by part of the dividend this morning", source="CSE announcement",
                  importance=max(2, imp - 1), tone=0.0, key=f"{d['xd']}:{d['dps']}", timed=False, future=d["xd"] > today))
        if d.get("payment") and d["payment"] > today:
            future.append(_mark("future", "payment", datetime.combine(d["payment"], OPEN), f"Dividend Rs {d['dps']:,.2f} paid",
                                source="CSE announcement", importance=1, tone=0.0, key=f"{d['payment']}:{d['dps']}", timed=False, future=True))
    return past, future


def _insiders(s: Session, symbol: str) -> list[dict[str, Any]]:
    from .insiders import trades
    by: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for t in trades(s, symbol=symbol):
        by[t["announcement_id"]].append(t)
    out = []
    for aid, ts in by.items():
        net = sum((1 if t["side"] == "buy" else -1) * (t["value"] or t["qty"] * t["price"]) for t in ts)
        if not net:
            continue
        who = ts[0]["director"] or "a director"
        imp = 4 if abs(net) >= 10e6 else 3 if abs(net) >= 1e6 else 2
        out.append(_mark("company", "insider", datetime.combine(ts[0]["announced"], dtime(15, 0)),
                         f"Director {'buy' if net > 0 else 'sell'}: net Rs {abs(net) / 1e6:,.1f}M ({who})",
                         detail=f"{len(ts)} trade(s)" + (f", {ts[0]['role']}" if ts[0].get("role") else ""), source="CSE announcement",
                         importance=imp, tone=0.5 if net > 0 else -0.5, key=str(aid), timed=False))
    return out


def _announcements(s: Session, symbol: str) -> list[dict[str, Any]]:
    out, seen = [], set()
    for a in s.scalars(select(Announcement).where(Announcement.symbol == symbol, Announcement.category.in_(list(MATERIAL)))):
        if not a.date:
            continue
        title = a.attachment if a.attachment and " " in a.attachment.strip() else a.title    # a file code like "CW2WTU~S" says nothing
        if (a.date.date(), title) in seen:
            continue
        seen.add((a.date.date(), title))
        out.append(_mark("company", "announcement", a.date, title, detail=(a.category or "").replace("_", " "),
                         source="CSE announcement", importance=max(MATERIAL.get(a.category or "", 3), int(a.materiality or 0)),
                         tone=a.sentiment, key=str(a.id), category=a.category))
    return out


def _headlines(s: Session, symbol: str, since: datetime) -> list[dict[str, Any]]:
    from .news_feeds import matchers, stock_reading
    sec = s.get(Security, symbol)
    pats = matchers([(symbol, sec.name if sec else symbol)])
    out, seen = [], set()
    for h in s.scalars(select(Headline).where(Headline.published >= since).order_by(Headline.published)):
        llm_syms = {c.get("symbol") for c in (h.llm or {}).get("companies") or []}
        if not h.published or (symbol not in (h.symbols or []) and symbol not in llm_syms):
            continue
        key = h.cluster or h.id
        if key in seen:                                          # the same story from several outlets: once
            continue
        seen.add(key)
        v = stock_reading(h, symbol, pats)
        if v is None:                                            # only a mention (a market wrap, a sports fixture): not its news
            continue
        words = set(_words(h.title))
        if any(m["at"][:10] == h.published.date().isoformat() and _overlap(words, set(_words(m["title"]))) >= 0.6 for m in out):
            continue                                             # a near-copy of a story already pinned that day
        mat = next((int(c.get("materiality") or 1) for c in (h.llm or {}).get("companies") or [] if c.get("symbol") == symbol), 1)
        out.append(_mark("company", "news", h.published, h.title, url=h.link, source=h.outlet or h.source,
                         importance=max(1, min(4, mat + 1)), tone=v, key=str(h.id)))
    return out


def _words(t: str) -> list[str]:
    import re
    return [w for w in re.findall(r"[a-z0-9]+", (t or "").lower()) if len(w) > 2]


def _overlap(a: set[str], b: set[str]) -> float:
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0


def _future_company(s: Session, symbol: str, today: date) -> list[dict[str, Any]]:
    from .results_watch import next_due
    out = []
    nd = next_due(s, symbol, today)
    if nd:
        exp = date.fromisoformat(nd["expected"])
        dl = date.fromisoformat(nd["deadline"])
        start = max(today, exp - timedelta(days=7))
        out.append(_mark("future", "results_due", datetime.combine(exp, OPEN), f"Results due: {nd.get('label') or nd['period']}",
                         detail=f"expected about {exp:%d %b} ({nd['basis']}), CSE deadline {dl:%d %b}" + (" · overdue" if nd.get("overdue") else ""),
                         source="app estimate", importance=3, key=nd["period"], timed=False, future=True,
                         window={"from": start.isoformat(), "to": max(dl, start).isoformat()}))
    for a in s.scalars(select(Announcement).where(Announcement.symbol == symbol)):
        ev = a.event or {}
        if ev.get("kind") == "agm" and ev.get("date"):
            try:
                d = date.fromisoformat(str(ev["date"])[:10])
            except ValueError:
                continue
            if d >= today:
                out.append(_mark("future", "agm", datetime.combine(d, OPEN), "Annual general meeting", detail=ev.get("venue") or "",
                                 source="CSE announcement", importance=1, key=str(d), timed=False, future=True))
    return out


# ---------------------------------------------------------------- what usually follows
def _expect(marks: list[dict[str, Any]]) -> None:
    """Fill `expected` from this stock's own history of the same kind (n >= 8 complete), else a pooled study."""
    by: dict[str, list[float]] = defaultdict(list)
    for m in marks:
        x = (m.get("realized") or {}).get("x5")
        if x is not None and (m.get("realized") or {}).get("done", 0) >= 5:
            by[m["kind"] + (":" + m["grade"] if m.get("grade") else "")].append(x)
            by[m["kind"]].append(x)
    pooled = _pooled_results()
    for m in marks:
        if m["family"] not in ("company", "future") or m.get("expected"):
            continue
        k = m["kind"] + (":" + m["grade"] if m.get("grade") else "")
        own = by.get(k) if len(by.get(k) or []) >= MIN_N else by.get(m["kind"]) if len(by.get(m["kind"]) or []) >= MIN_N else None
        if own:
            med = statistics.median(own)
            up = sum(1 for x in own if x > 0) / len(own)
            what = NAME.get(m["kind"], m["kind"]) + (f" ({m['grade']})" if m.get("grade") and len(by.get(k) or []) >= MIN_N else "")
            m["expected"] = {"dir": "up" if med > 0.5 else "down" if med < -0.5 else "none", "basis": "this_stock", "n": len(own),
                             "text": f"after its past {what} this stock moved {med:+.1f}% vs the ASPI in 5 sessions (median; up {up:.0%} of the time, n {len(own)})"}
        elif m["kind"] == "results" and m.get("grade") and pooled.get(m["grade"]):
            p = pooled[m["grade"]]
            m["expected"] = {"dir": "up" if p["mean"] > 0.5 and abs(p["t"]) >= 2 else "down" if p["mean"] < -0.5 and abs(p["t"]) >= 2 else "none",
                             "basis": "pooled", "n": p["n"],
                             "text": f"all CSE {m['grade']} results since 2018: {p['mean']:+.1f}% vs the ASPI in 5 sessions on average (t {p['t']:.1f}, n {p['n']})"}
        elif m["family"] == "company":
            m["expected"] = {"dir": "unknown", "basis": "none", "n": len(by.get(m["kind"]) or []),
                             "text": f"too few past {NAME.get(m['kind'], m['kind'])} for this stock to read a habit (n {len(by.get(m['kind']) or [])}, needs {MIN_N})"}


_pooled_cache: dict[str, Any] = {}


def _pooled_results() -> dict[str, dict[str, Any]]:
    if "v" in _pooled_cache and _time.time() - _pooled_cache["t"] < 3600:
        return _pooled_cache["v"]
    out = {}
    try:
        from .earnings_study import saved
        for g in (saved() or {}).get("by_grade") or []:
            h = g.get("h5") or {}
            if h.get("n"):
                out[g["group"]] = {"mean": h["mean"] * 100, "t": h.get("t") or 0, "n": h["n"]}
    except Exception:  # noqa: BLE001
        pass
    _pooled_cache.update(v=out, t=_time.time())
    return out


# ---------------------------------------------------------------- the whole layer for one stock
_memo: dict[str, tuple[float, Any, list[dict[str, Any]]]] = {}
_memo_lock = threading.Lock()
TTL = 120.0


def _fingerprint(s: Session, symbol: str) -> tuple:
    return (s.scalar(select(func.max(EarningsQuarter.released_at)).where(EarningsQuarter.symbol == symbol)),
            s.scalar(select(func.max(CorpEvent.id)).where(CorpEvent.symbol == symbol)),
            s.scalar(select(func.max(Announcement.id)).where(Announcement.symbol == symbol)),
            s.scalar(select(func.max(Headline.id))), s.scalar(select(func.max(MarketDaily.date))),
            s.scalar(select(func.max(RateEvent.updated_at))))


def base_marks(s: Session, symbol: str, today: date | None = None, years: int = 6) -> list[dict[str, Any]]:
    """Every mark for the stock (timeframe-free), with realized and expected. Memoised for TTL seconds per fingerprint."""
    today = today or date.today()
    fp = _fingerprint(s, symbol)
    with _memo_lock:
        hit = _memo.get(symbol)
        if hit and hit[1] == fp and _time.time() - hit[0] < TTL:
            return hit[2]
    since = datetime.combine(today - timedelta(days=365 * years), dtime())
    closes, aspi = closes_for(s, symbol), aspi_series(s)
    marks: list[dict[str, Any]] = []
    marks += _results(s, symbol)
    div_past, div_future = _dividends(s, symbol, today)
    marks += div_past
    marks += _insiders(s, symbol)
    marks += _announcements(s, symbol)
    marks += _headlines(s, symbol, since)
    marks = [m for m in marks if m["at"] >= since.isoformat()]
    for m in marks:
        m["future"] = False
        r = realized(closes, aspi, datetime.fromisoformat(m["at"]), m["timed"])
        m["realized"] = r
        m["session"] = r["session"] if r else None
    try:
        from . import event_routes
        marks += event_routes.routed(s, symbol, closes, aspi, today, since)
    except ImportError:
        pass
    future = div_future + _future_company(s, symbol, today)
    try:
        from . import event_routes
        future += event_routes.routed_future(s, symbol, today)
    except ImportError:
        pass
    for m in future:
        m["future"], m["realized"], m["session"] = True, None, m["at"][:10]
    marks += future
    _expect(marks)
    marks.sort(key=lambda m: m["at"])
    with _memo_lock:
        _memo[symbol] = (_time.time(), fp, marks)
    return marks


def marks(s: Session, symbol: str, tf: str = "1D", today: date | None = None) -> dict[str, Any]:
    """The marks for one chart timeframe: each gets the bar label it sits on."""
    base = base_marks(s, symbol, today)
    out = []
    for m in base:
        x = dict(m)
        x["time"] = bar_time(datetime.fromisoformat(m["at"]), m.get("session"), tf, m["timed"])
        if m.get("window"):
            w = m["window"]
            x["window"] = {"from": bar_time(datetime.fromisoformat(w["from"]), w["from"][:10], tf, False),
                           "to": bar_time(datetime.fromisoformat(w["to"]), w["to"][:10], tf, False)}
        out.append(x)
    fams: dict[str, int] = defaultdict(int)
    for m in out:
        fams[m["family"]] += 1
    return {"symbol": symbol, "tf": tf, "events": out, "families": dict(fams), "asof": (today or date.today()).isoformat()}


def forget(symbol: str | None = None) -> None:
    with _memo_lock:
        if symbol:
            _memo.pop(symbol, None)
        else:
            _memo.clear()
