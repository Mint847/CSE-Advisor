"""Sri Lanka rates: the CBSL policy rate, T-bill auction yields, government bond yields and inflation.

Sources (CBSL's own site refuses scripted requests since Nov 2026, so none of this comes from it):
- TradingView ECONOMICS:LKINTR: the policy rate (OPR) at every decision since 2003, through the existing bar client.
- TradingView's economic calendar (country LK): scheduled rate decisions with the consensus forecast and the actual,
  CCPI / NCPI inflation, GDP.
- EconomyNext's market reports (RSS, full text): bond yields quoted by dealers twice each trading day ("A bond maturing on
  01.08.2030 was quoted at 11.30/35 percent, up from 11.10/20 percent") and the weekly T-bill auction ("The 3-month bill
  was up 2 basis points at 9.34 percent").

Stored: rate_events (decisions, inflation), bond_quotes, rate_articles (each report read once) and MacroDaily series:
lk_opr, lk_cpi_yy, lk_tb3m / lk_tb6m / lk_tb12m (auction yields), lk_blr / lk_psc / lk_m2 / lk_fer (monthly: bank lending
rate, private-sector credit, M2, foreign reserves; TradingView economics), lk_y5 / lk_y7 (the day's quoted curve
interpolated at 5 and 7 years; never extrapolated: no 10-year bond is quoted in these reports). The 3-month auction yield also refreshes lk_tbill_3m, the app's
risk-free rate. Quoted yields are dealer quotes as reported, not official CBSL figures. Display and alerts only.
"""
from __future__ import annotations

import html
import logging
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import BillAuction, BondQuote, MacroDaily, Preference, RateArticle, RateEvent, SessionLocal

log = logging.getLogger(__name__)
COLOMBO = ZoneInfo("Asia/Colombo")
UA = {"User-Agent": "Mozilla/5.0 (CSE Advisor personal tool)"}
FEED = "https://economynext.com/feed/"
SEARCH = "https://economynext.com/"
CAL_URL = "https://economic-calendar.tradingview.com/events"
TV_HEADERS = {**UA, "Origin": "https://www.tradingview.com", "Referer": "https://www.tradingview.com/"}
OPR, CPI = "lk_opr", "lk_cpi_yy"
BILLS = {3: "lk_tb3m", 6: "lk_tb6m", 12: "lk_tb12m"}
MONTHLY = {"LKBLR": "lk_blr", "LKPSC": "lk_psc", "LKM2": "lk_m2", "LKFER": "lk_fer"}   # TradingView ECONOMICS, monthly
BENCH = {5: "lk_y5", 7: "lk_y7"}         # quoted bonds run about 1.5-9.8 years out: 5 and 7 years are inside the range almost every day
CAL_KINDS = {"Interest Rate Decision": "decision", "Inflation Rate YoY": "cpi", "NCPI Inflation Rate YoY": "ncpi",
             "GDP Growth Rate YoY": "gdp", "Cash Reserve Ratio": "crr"}
KIND_LABEL = {"decision": "CBSL policy rate decision", "cpi": "CCPI inflation (Colombo)", "ncpi": "NCPI inflation (national)",
              "gdp": "GDP growth", "crr": "Cash reserve ratio"}
_lock = threading.Lock()


def cfg() -> dict[str, Any]:
    return {"enabled": True, "feed_every_minutes": 30, "from_hour": 8, "to_hour": 19, "alert_bill_bp": 15, "alert_bill_4w_bp": 30,
            "alert_bond_bp": 20, "alert_bond_5d_bp": 40, "backfill_pages": 25, **(settings().get("rates") or {})}


# ---------------------------------------------------------------- parsing (pure, tested on saved responses)
def _clean(s: str) -> str:
    s = re.sub(r"<!\[CDATA\[|\]\]>", "", s or "")
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def feed_items(xml: str) -> list[dict[str, Any]]:
    """RSS items: title, url, published (UTC), body (full text when the feed carries it)."""
    out = []
    for it in re.findall(r"<item>(.*?)</item>", xml or "", re.S):
        t = re.search(r"<title>(.*?)</title>", it, re.S)
        u = re.search(r"<link>(.*?)</link>", it, re.S)
        p = re.search(r"<pubDate>(.*?)</pubDate>", it, re.S)
        b = re.search(r"<content:encoded>(.*?)</content:encoded>", it, re.S) or re.search(r"<description>(.*?)</description>", it, re.S)
        if not (t and u):
            continue
        try:
            pub = parsedate_to_datetime(p.group(1).strip()).astimezone(timezone.utc).replace(tzinfo=None) if p else None
        except (TypeError, ValueError):
            pub = None
        out.append({"title": _clean(t.group(1)), "url": _clean(u.group(1)), "published": pub, "body": _clean(b.group(1)) if b else ""})
    return out


def kind_of(title: str) -> str:
    if re.search(r"\bbond yields?\b", title, re.I) and re.search(r"\brupee\b", title, re.I):
        return "bonds"
    if re.search(r"treasury bill yields?", title, re.I):
        return "bills"
    return "other"


def _pair(a: str, b: str) -> tuple[float, float]:
    """'11.30', '35' -> (11.30, 11.35); '11.95', '12.05' -> (11.95, 12.05); '11.95', '05' -> (11.95, 12.05)."""
    lo = float(a)
    if "." in b:
        hi = float(b)
    else:
        whole, _, dec = a.partition(".")
        hi = float(f"{whole}.{b.zfill(len(dec) or 2)}")
        if hi < lo:
            hi += 1
    return lo, hi


BOND = re.compile(r"bond maturing on (\d{1,2})\.(\d{1,2})\.(\d{4}) (?:was quoted|were quoted|closed|was)( (?:flat|steady|unchanged))? at "
                  r"(\d{1,2}\.\d{1,2})/(\d{1,2}(?:\.\d{1,2})?) percent"
                  r"(?:,? (?:up|down) from (\d{1,2}\.\d{1,2})/(\d{1,2}(?:\.\d{1,2})?) percent)?", re.I)


def colombo_date(t: datetime | None) -> date | None:
    return t.replace(tzinfo=timezone.utc).astimezone(COLOMBO).date() if t else None


def parse_bonds(item: dict[str, Any]) -> dict[str, Any] | None:
    """A rupee / bond market report -> {date, session, quotes: [{maturity, years, bid, ask, mid, prev_mid}]}."""
    d = colombo_date(item.get("published"))
    if d is None:
        return None
    quotes = []
    for m in BOND.finditer(item.get("body") or ""):
        try:
            mat = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            continue
        bid, ask = _pair(m.group(5), m.group(6))
        prev = _pair(m.group(7), m.group(8)) if m.group(7) else ((bid, ask) if m.group(4) else None)   # "closed flat at": unchanged
        years = (mat - d).days / 365.25
        if years <= 0 or not 0 < bid < 60:
            continue
        quotes.append({"maturity": mat, "years": round(years, 3), "bid": bid, "ask": ask, "mid": round((bid + ask) / 2, 4),
                       "prev_mid": round(sum(prev) / 2, 4) if prev else None})
    if not quotes:
        return None
    session = "close" if re.search(r"\bcloses?\b|\bclosed\b|\bends?\b", item.get("title") or "", re.I) else "open"
    return {"date": d, "session": session, "quotes": quotes}


BILL = re.compile(r"(\d{1,2})-month bill(?: yield)? (?:was |were )?(?:(unchanged|steady)|(up|down|rose|fell|edged up|edged down)"
                  r"(?: by)?(?: (\d+(?:\.\d+)?) basis points?)?)?\s*(?:(?:at|to) )?(\d{1,2}\.\d{1,2}) percent", re.I)


# "with 45 billion rupees offered and 63.56 billion rupees sold" / "... and 17.47 billion sold" / "with all 25 billion rupees offered sold"
AMOUNT = re.compile(r"^\s*,?\s*with (all )?(\d+(?:\.\d+)?) billion(?: rupees?)? (?:of bills )?offered(?: (?:were |and )?sold|,? and "
                    r"(\d+(?:\.\d+)?) billion(?: rupees?)? (?:of bills )?(?:were )?(?:sold|accepted))", re.I)
# (sold, offered) / (offered, sold) / all offered sold
TOTALS = ((re.compile(r"(\d+(?:\.\d+)?) billion rupees? of (?:treasury )?bills (?:were )?sold (?:of|against|out of) (?:an |the )?offered (\d+(?:\.\d+)?) billion", re.I), "so"),
          (re.compile(r"(\d+(?:\.\d+)?) billion rupees? of (?:treasury )?bills (?:were )?sold (?:against|out of) (\d+(?:\.\d+)?) billion(?: rupees?)? offered", re.I), "so"),
          (re.compile(r"with all (?:the )?offered (\d+(?:\.\d+)?) billion rupees? of (?:treasury )?bills sold", re.I), "all"))


def parse_bills(item: dict[str, Any]) -> dict[str, Any] | None:
    """A weekly T-bill auction report -> {date, yields: {3: 9.35, ...}, changes_bp: {3: 1, ...}, amounts: {3: (offered,
    sold), ...}, total: (offered, sold) | None}; amounts in LKR billion ("with 45 billion rupees offered and 63.56 billion
    rupees sold"; "80.19 billion rupees of bills sold of an offered 90 billion")."""
    d = colombo_date(item.get("published"))
    body = item.get("body") or ""
    yields, changes, amounts = {}, {}, {}
    for m in BILL.finditer(body):
        tenor = int(m.group(1))
        if tenor not in BILLS or tenor in yields:
            continue
        yields[tenor] = float(m.group(5))
        if m.group(2):
            changes[tenor] = 0.0
        elif m.group(4):
            changes[tenor] = float(m.group(4)) * (-1 if re.search(r"down|fell", m.group(3), re.I) else 1)
        a = AMOUNT.search(body[m.end():m.end() + 160])
        if a:
            off = float(a.group(2))
            amounts[tenor] = (off, float(a.group(3)) if a.group(3) else off)       # "all ... offered sold": sold = offered
    if not yields or d is None:
        return None
    total = None
    for rx, how in TOTALS:
        t = rx.search(body)
        if t:
            total = (float(t.group(1)), float(t.group(1))) if how == "all" else (float(t.group(2)), float(t.group(1)))
            break
    if total is None and amounts and set(amounts) == set(yields):
        total = (round(sum(o for o, _ in amounts.values()), 2), round(sum(x for _, x in amounts.values()), 2))
    return {"date": d, "yields": yields, "changes_bp": changes, "amounts": amounts, "total": total}


def interpolate(quotes: list[dict[str, Any]], years: float) -> float | None:
    """The curve's yield at `years`, linear between the two nearest quoted bonds; None outside the quoted range."""
    pts = sorted((q["years"], q["mid"]) for q in quotes)
    if not pts or years < pts[0][0] or years > pts[-1][0]:
        return None
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= years <= x1:
            return y0 if x1 == x0 else y0 + (y1 - y0) * (years - x0) / (x1 - x0)
    return pts[0][1] if abs(pts[0][0] - years) < 1e-9 else None


def decisions(bars: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """LKINTR bars (one per decision or month) -> every change: {date, rate, prev, change_bp, kind hike|cut}."""
    out, prev = [], None
    for b in bars:
        r = float(b["close"])
        d = b["ts"].date() if hasattr(b["ts"], "date") else date.fromisoformat(str(b["ts"])[:10])
        if prev is not None and abs(r - prev) > 1e-9:
            out.append({"date": d, "rate": r, "prev": prev, "change_bp": round((r - prev) * 100), "kind": "hike" if r > prev else "cut"})
        prev = r
    return out


def calendar_events(js: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for e in (js or {}).get("result") or []:
        kind = CAL_KINDS.get(e.get("title") or "")
        if not kind or not e.get("date"):
            continue
        at = datetime.fromisoformat(e["date"].replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
        out.append({"id": f"{kind}:{at.date()}", "kind": kind, "date": at.date(), "at": at, "title": e["title"],
                    "actual": e.get("actual"), "previous": e.get("previous"), "forecast": e.get("forecast")})
    return out


# ---------------------------------------------------------------- fetching
def _get(url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> httpx.Response:
    r = httpx.get(url, params=params, headers=headers or UA, timeout=30, follow_redirects=True)
    r.raise_for_status()
    return r


def fetch_feed(page: int | None = None, query: str | None = None) -> str:
    if query:
        return _get(SEARCH, {"s": query, "feed": "rss2", **({"paged": page} if page and page > 1 else {})}).text
    return _get(FEED).text


def fetch_calendar(start: date, end: date) -> dict[str, Any]:
    return _get(CAL_URL, {"from": f"{start}T00:00:00.000Z", "to": f"{end}T23:59:59.000Z", "countries": "LK"}, TV_HEADERS).json()


def fetch_policy_bars(n: int = 400) -> list[dict[str, Any]]:
    from .tv_client import fetch_bars
    return fetch_bars("LKINTR", "1D", n, exchange="ECONOMICS")


def fetch_monthly(n: int = 120) -> dict[str, list[dict[str, Any]]]:
    """Bank lending rate, private-sector credit, M2 and foreign reserves: one bar a month each (about 10 years)."""
    from .tv_client import fetch_bars
    out = {}
    for sym in MONTHLY:
        try:
            out[sym] = fetch_bars(sym, "1D", n, exchange="ECONOMICS")
        except Exception as exc:  # noqa: BLE001
            log.warning("rates monthly %s: %s", sym, exc)
    return out


# ---------------------------------------------------------------- storing
def _put(s: Session, code: str, d: date, v: float) -> None:
    row = s.scalar(select(MacroDaily).where(MacroDaily.code == code, MacroDaily.date == d))
    if row is None:
        s.add(MacroDaily(code=code, date=d, close=float(v)))
    else:
        row.close = float(v)


def _mark(s: Session, key: str) -> None:
    s.merge(Preference(key=f"rates_src:{key}", value=datetime.utcnow().isoformat(timespec="seconds")))


def store_items(s: Session, items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Read each new bond / T-bill report once. Returns what was new, for the alerts."""
    have = set(s.scalars(select(RateArticle.url).where(RateArticle.url.in_([i["url"] for i in items]))))
    new: dict[str, list[dict[str, Any]]] = {"bonds": [], "bills": []}
    for it in sorted(items, key=lambda i: i.get("published") or datetime.min):
        k = kind_of(it["title"])
        if k == "other" or it["url"] in have:
            continue
        parsed = parse_bonds(it) if k == "bonds" else parse_bills(it)
        s.add(RateArticle(url=it["url"][:300], kind=k, date=parsed["date"] if parsed else colombo_date(it.get("published")),
                          title=it["title"][:300], ok=parsed is not None))
        have.add(it["url"])
        if parsed is None:
            continue
        if k == "bonds":
            for q in parsed["quotes"]:
                row = s.scalar(select(BondQuote).where(BondQuote.date == parsed["date"], BondQuote.session == parsed["session"],
                                                      BondQuote.maturity == q["maturity"]))
                if row is None:
                    s.add(BondQuote(date=parsed["date"], session=parsed["session"], url=it["url"][:300], **q))
            for yrs, code in BENCH.items():
                v = interpolate(parsed["quotes"], yrs)
                if v is not None:
                    _put(s, code, parsed["date"], round(v, 4))
        else:
            store_bills(s, parsed, it["url"])
        new[k].append({**parsed, "title": it["title"], "url": it["url"]})
        s.flush()
    return new


def store_bills(s: Session, parsed: dict[str, Any], url: str | None = None) -> None:
    """One auction: the yields into the series (and the app's risk-free rate) and a bill_auctions row per tenor + total."""
    from .quant.rates import TBILL
    d = parsed["date"]
    for tenor, v in parsed["yields"].items():
        _put(s, BILLS[tenor], d, v)
    if 3 in parsed["yields"]:
        _put(s, TBILL, d, parsed["yields"][3])                               # the app's risk-free rate stays current
    amounts = parsed.get("amounts") or {}
    rows = {t: (parsed["yields"][t], parsed["changes_bp"].get(t), *amounts.get(t, (None, None))) for t in parsed["yields"]}
    if parsed.get("total"):
        rows[0] = (None, None, *parsed["total"])
    for tenor, (y, ch, off, sold) in rows.items():
        row = s.get(BillAuction, (d, tenor))
        if row is None:
            row = BillAuction(date=d, tenor=tenor)
            s.add(row)
        row.yield_pct, row.change_bp, row.url = y, ch, (url or "")[:300] or None
        if off is not None:
            row.offered_bn, row.sold_bn = off, sold


def store_monthly(s: Session, bars: dict[str, list[dict[str, Any]]]) -> int:
    n = 0
    for sym, rows in bars.items():
        code = MONTHLY.get(sym)
        for b in rows or []:
            if code and b.get("close") is not None:
                d = b["ts"].date() if hasattr(b["ts"], "date") else date.fromisoformat(str(b["ts"])[:10])
                _put(s, code, d, float(b["close"]))
                n += 1
    return n


def store_calendar(s: Session, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Upsert calendar events. Returns those whose actual has just appeared (for the alerts)."""
    released = []
    for e in events:
        row = s.get(RateEvent, e["id"])
        fresh = row is None or (row.actual is None and e["actual"] is not None)
        if row is None:
            row = RateEvent(id=e["id"], kind=e["kind"], date=e["date"], title=e["title"], source="calendar")
            s.add(row)
        row.at, row.actual, row.previous, row.forecast, row.updated_at = e["at"], e["actual"], e["previous"], e["forecast"], datetime.utcnow()
        if fresh and e["actual"] is not None:
            released.append(e)
        if e["kind"] == "decision" and e["actual"] is not None:
            _put(s, OPR, e["date"], e["actual"])
        if e["kind"] == "cpi" and e["actual"] is not None:
            _put(s, CPI, e["date"], e["actual"])
    return released


def store_policy(s: Session, bars: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The policy-rate history: every bar into lk_opr, every change into rate_events. Returns new decisions."""
    new = []
    for b in bars:
        d = b["ts"].date() if hasattr(b["ts"], "date") else date.fromisoformat(str(b["ts"])[:10])
        _put(s, OPR, d, float(b["close"]))
    for c in decisions(bars):
        rid = f"decision:{c['date']}"
        row = s.get(RateEvent, rid)
        if row is None:
            s.add(RateEvent(id=rid, kind="decision", date=c["date"], title="Interest Rate Decision", actual=c["rate"], previous=c["prev"],
                            source="history"))
            new.append(c)
        elif row.actual is None:
            row.actual, row.previous = c["rate"], c["prev"]
            new.append(c)
    return new


# ---------------------------------------------------------------- reading the series
def series(s: Session, code: str, since: date | None = None) -> list[tuple[date, float]]:
    q = select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == code)
    if since:
        q = q.where(MacroDaily.date >= since)
    return [(d, v) for d, v in s.execute(q.order_by(MacroDaily.date)).all()]


def last(s: Session, code: str) -> tuple[date, float] | None:
    r = s.scalar(select(MacroDaily).where(MacroDaily.code == code).order_by(MacroDaily.date.desc()).limit(1))
    return (r.date, r.close) if r else None


def value_on_or_before(s: Session, code: str, d: date) -> tuple[date, float] | None:
    r = s.scalar(select(MacroDaily).where(MacroDaily.code == code, MacroDaily.date <= d).order_by(MacroDaily.date.desc()).limit(1))
    return (r.date, r.close) if r else None


def curve(s: Session, d: date | None = None) -> dict[str, Any] | None:
    """The quoted curve on (or before) a day: the close session when there is one."""
    q = select(BondQuote.date).order_by(BondQuote.date.desc()).limit(1)
    if d is not None:
        q = select(BondQuote.date).where(BondQuote.date <= d).order_by(BondQuote.date.desc()).limit(1)
    day = s.scalar(q)
    if day is None:
        return None
    rows = list(s.scalars(select(BondQuote).where(BondQuote.date == day)))
    sess = "close" if any(r.session == "close" for r in rows) else "open"
    pts = sorted((r for r in rows if r.session == sess), key=lambda r: r.maturity)
    return {"date": str(day), "session": sess, "points": [{"maturity": str(r.maturity), "years": r.years, "mid": r.mid, "bid": r.bid, "ask": r.ask,
                                                            "prev_mid": r.prev_mid} for r in pts]}


def next_decision(s: Session, today: date | None = None) -> RateEvent | None:
    today = today or date.today()
    return s.scalar(select(RateEvent).where(RateEvent.kind == "decision", RateEvent.date >= today, RateEvent.actual.is_(None))
                    .order_by(RateEvent.date).limit(1))


def decisions_since(s: Session, since: date) -> list[dict[str, Any]]:
    """Policy-rate changes (not holds) from `since`, oldest first: [{date, change_bp}]."""
    out = []
    for e in s.scalars(select(RateEvent).where(RateEvent.kind == "decision", RateEvent.actual.is_not(None), RateEvent.date >= since)
                       .order_by(RateEvent.date)):
        ch = round((e.actual - e.previous) * 100) if e.previous is not None else 0
        if ch:
            out.append({"date": e.date, "change_bp": ch})
    return out


def last_decision(s: Session) -> RateEvent | None:
    return s.scalar(select(RateEvent).where(RateEvent.kind == "decision", RateEvent.actual.is_not(None)).order_by(RateEvent.date.desc()).limit(1))


def decision_words(actual: float, previous: float | None, forecast: float | None) -> dict[str, Any]:
    ch = round((actual - previous) * 100) if previous is not None else None
    verb = "held" if not ch else ("raised" if ch > 0 else "cut")
    surprise = None if forecast is None else round((actual - forecast) * 100)
    text = f"CBSL {verb} the policy rate (OPR)" + (f" {abs(ch)} bp" if ch else "") + f" {'at' if not ch else 'to'} {actual:.2f}%"
    if forecast is not None:
        text += (f" (consensus {'hold' if previous is not None and abs(forecast - previous) < 1e-9 else 'move'} at {forecast:.2f}%)"
                 + (": a surprise" if surprise else ", as expected"))
    return {"change_bp": ch, "surprise_bp": surprise, "text": text, "verb": verb}


# ---------------------------------------------------------------- the watchers
def _in_hours(now: datetime) -> bool:
    c = cfg()
    return now.weekday() < 5 and int(c["from_hour"]) <= now.hour < int(c["to_hour"])


def poll_feed(force: bool = False, xml: str | None = None) -> dict[str, Any]:
    """Every 30 minutes in market hours: new bond / T-bill reports -> stored, and alerted."""
    now = datetime.now(COLOMBO).replace(tzinfo=None)
    if not cfg()["enabled"] or (not force and xml is None and not _in_hours(now)):
        return {"skipped": "outside the hours"}
    if not _lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        items = feed_items(xml if xml is not None else fetch_feed())
        with SessionLocal.begin() as s:
            new = store_items(s, items)
            _mark(s, "feed")
        from . import rates_alerts
        sent = rates_alerts.markets(new)
        sig = rates_alerts.signals(new_bills=new["bills"]) if new["bills"] else None
        return {"bonds": len(new["bonds"]), "bills": len(new["bills"]), **sent, **({"signals": sig} if sig else {})}
    except Exception as exc:
        log.warning("rates feed: %s", exc)
        return {"error": str(exc)[:200]}
    finally:
        _lock.release()


def poll_policy(js: dict[str, Any] | None = None, bars: list[dict[str, Any]] | None = None,
                monthly: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """The calendar (decisions, inflation), the policy-rate history and the monthly credit / money / reserves figures;
    alerts what was just released, then any change in the rate signals (rates_alerts.signals)."""
    out: dict[str, Any] = {}
    released: list[dict[str, Any]] = []
    live = bars is None                       # tests pass their own bars and never reach the network for the monthly figures
    try:
        today = date.today()
        js = js if js is not None else fetch_calendar(today - timedelta(days=45), today + timedelta(days=120))
        with SessionLocal.begin() as s:
            released = store_calendar(s, calendar_events(js))
            _mark(s, "calendar")
        out["released"] = len(released)
    except Exception as exc:
        log.warning("rates calendar: %s", exc)
        out["calendar_error"] = str(exc)[:200]
    try:
        bars = bars if bars is not None else fetch_policy_bars(60)
        if bars:
            with SessionLocal.begin() as s:
                hist = store_policy(s, bars)
                _mark(s, "policy")
            out["decisions_new"] = len(hist)
            released += [{"id": f"decision:{c['date']}", "kind": "decision", "date": c["date"], "actual": c["rate"], "previous": c["prev"],
                          "forecast": None} for c in hist if not any(r["id"] == f"decision:{c['date']}" for r in released)]
    except Exception as exc:
        log.warning("rates policy: %s", exc)
        out["policy_error"] = str(exc)[:200]
    try:
        monthly = monthly if monthly is not None else (fetch_monthly() if live else {})
        if monthly:
            with SessionLocal.begin() as s:
                out["monthly"] = store_monthly(s, monthly)
                _mark(s, "monthly")
    except Exception as exc:  # noqa: BLE001
        log.warning("rates monthly: %s", exc)
        out["monthly_error"] = str(exc)[:200]
    from . import rates_alerts
    out.update(rates_alerts.releases(released))
    out["signals"] = rates_alerts.signals()
    return out


def decision_watch(now: datetime | None = None) -> dict[str, Any]:
    """Every 5 minutes: on a decision day, from an hour before the calendar time until the actual is in, read both."""
    now = now or datetime.utcnow()
    with SessionLocal() as s:
        due = s.scalar(select(RateEvent).where(RateEvent.kind == "decision", RateEvent.actual.is_(None),
                                               RateEvent.date >= (now - timedelta(days=1)).date(), RateEvent.date <= (now + timedelta(days=1)).date()))
        due_at = due.at if due is not None else None
    if due is None or (due_at and not (due_at - timedelta(hours=12) <= now <= due_at + timedelta(hours=36))):
        return {"due": False}
    return {"due": True, **poll_policy()}


def heads_up(today: date | None = None) -> dict[str, Any]:
    """08:05 Colombo: a decision or an inflation release due today or tomorrow."""
    from . import rates_alerts
    today = today or date.today()
    with SessionLocal() as s:
        rows = list(s.scalars(select(RateEvent).where(RateEvent.actual.is_(None), RateEvent.kind.in_(("decision", "cpi")),
                                                      RateEvent.date >= today, RateEvent.date <= today + timedelta(days=1))))
        items = [rates_alerts.due_item(s, r, today) for r in rows]
    return rates_alerts.send([i for i in items if i])


def backfill(pages: int | None = None, get: Any = None, sleep: float = 2.0) -> dict[str, Any]:
    """Once: the policy-rate history since 2003, two years of the calendar, and about a year of bond / T-bill reports
    (EconomyNext's search feed, page by page). No alerts for any of it."""
    get = get or fetch_feed
    pages = pages or int(cfg()["backfill_pages"])
    out: dict[str, Any] = {"bonds": 0, "bills": 0}
    try:
        bars = fetch_policy_bars(400)
        with SessionLocal.begin() as s:
            store_policy(s, bars)
            today = date.today()
            store_calendar(s, calendar_events(fetch_calendar(today - timedelta(days=730), today + timedelta(days=120))))
            _mark(s, "policy")
            _mark(s, "calendar")
    except Exception as exc:  # noqa: BLE001
        out["policy_error"] = str(exc)[:200]
    for query in ("bond yields", "Treasury bill yields"):
        for p in range(1, pages + 1):
            try:
                items = feed_items(get(p, query))
            except Exception as exc:  # noqa: BLE001
                out.setdefault("errors", []).append(f"{query} p{p}: {str(exc)[:80]}")
                break
            if not items:
                break
            with SessionLocal.begin() as s:
                new = store_items(s, items)
            out["bonds"] += len(new["bonds"])
            out["bills"] += len(new["bills"])
            time.sleep(sleep)
    with SessionLocal.begin() as s:
        _mark(s, "feed")
        s.merge(Preference(key="rates_backfilled", value=datetime.utcnow().isoformat(timespec="seconds")))
    return out


AUCTIONS_KEY = "rates_auctions_backfilled"


def auction_backfill(pages: int | None = None, get: Any = None, sleep: float = 2.0) -> dict[str, Any]:
    """Once: the past year of T-bill auction reports again, for the amounts offered and sold (and any yields missed)."""
    get = get or fetch_feed
    pages = pages or int(cfg()["backfill_pages"])
    out: dict[str, Any] = {"auctions": 0}
    for p in range(1, pages + 1):
        try:
            items = feed_items(get(p, "Treasury bill yields"))
        except Exception as exc:  # noqa: BLE001
            out.setdefault("errors", []).append(f"p{p}: {str(exc)[:80]}")
            break
        if not items:
            break
        with SessionLocal.begin() as s:
            for it in items:
                if kind_of(it["title"]) != "bills" or not (parsed := parse_bills(it)):
                    continue
                store_bills(s, parsed, it["url"])
                if s.get(RateArticle, it["url"][:300]) is None:
                    s.add(RateArticle(url=it["url"][:300], kind="bills", date=parsed["date"], title=it["title"][:300], ok=True))
                out["auctions"] += 1
        time.sleep(sleep)
    with SessionLocal.begin() as s:
        s.merge(Preference(key=AUCTIONS_KEY, value=datetime.utcnow().isoformat(timespec="seconds")))
    return out


def catch_up() -> None:
    """At start-up: the backfill the first time, then the calendar and the latest reports."""
    with SessionLocal() as s:
        done = s.get(Preference, "rates_backfilled") is not None
        auctions_done = s.get(Preference, AUCTIONS_KEY) is not None
    try:
        if not done:
            log.info("rates backfill: %s", backfill())
        if not auctions_done:
            log.info("rates auction backfill: %s", auction_backfill())
        poll_policy()
        poll_feed(force=True)
    except Exception as exc:  # noqa: BLE001
        log.warning("rates catch-up: %s", exc)


def source_status(s: Session) -> dict[str, str | None]:
    out = {}
    for k in ("feed", "calendar", "policy", "monthly"):
        p = s.get(Preference, f"rates_src:{k}")
        out[k] = str(p.value) if p and p.value else None
    return out
