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
rate, private-sector credit, M2, foreign reserves; TradingView economics), lk_dy5 / lk_dy7 (the dealers' quoted curve
interpolated at 5 and 7 years; never extrapolated). Since 6 Dec 2026 the benchmarks lk_y5 / lk_y7 / lk_y10 come from
the fitted market curve (lk_curve.py: every listed bond's ICE price on TradingView). The 3-month auction yield also
refreshes lk_tbill_3m, the app's risk-free rate. Quoted yields are dealer quotes as reported, not official CBSL figures. Display and alerts only.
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
BENCH = {5: "lk_y5", 7: "lk_y7", 10: "lk_y10"}   # the fitted market curve's benchmarks (lk_curve.build_cm)
DEALER = {5: "lk_dy5", 7: "lk_dy7"}               # the dealer quotes' (twice a day; about 1.5-9.8 years out, so 5 and 7 only)
CAL_KINDS = {"Interest Rate Decision": "decision", "Inflation Rate YoY": "cpi", "NCPI Inflation Rate YoY": "ncpi",
             "GDP Growth Rate YoY": "gdp", "Cash Reserve Ratio": "crr"}
KIND_LABEL = {"decision": "CBSL policy rate decision", "cpi": "CCPI inflation (Colombo)", "ncpi": "NCPI inflation (national)",
              "gdp": "GDP growth", "crr": "Cash reserve ratio"}
_lock = threading.Lock()


def cfg() -> dict[str, Any]:
    return {"enabled": True, "feed_every_minutes": 5, "from_hour": 6, "to_hour": 22, "weekends": True, "release_every_minutes": 2,
            "outage_alert_minutes": 45, "alert_bill_bp": 15, "alert_bill_4w_bp": 30,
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


_feed_cache: dict[str, str] = {}


def fetch_feed(page: int | None = None, query: str | None = None) -> str:
    if query:
        return _get(SEARCH, {"s": query, "feed": "rss2", **({"paged": page} if page and page > 1 else {})}).text
    # the front-page feed is read every few minutes: ask only for what changed (304 = the copy we have)
    h = dict(UA)
    if _feed_cache.get("etag"):
        h["If-None-Match"] = _feed_cache["etag"]
    if _feed_cache.get("modified"):
        h["If-Modified-Since"] = _feed_cache["modified"]
    r = httpx.get(FEED, headers=h, timeout=30, follow_redirects=True)
    if r.status_code == 304 and "text" in _feed_cache:
        return _feed_cache["text"]
    r.raise_for_status()
    _feed_cache.update({"text": r.text, "etag": r.headers.get("etag") or "", "modified": r.headers.get("last-modified") or ""})
    return r.text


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
            for yrs, code in DEALER.items():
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
        fix = (row is not None and row.source == "headline" and row.actual is not None and e["actual"] is not None
               and abs(float(row.actual) - float(e["actual"])) > 1e-9)
        if row is None:
            row = RateEvent(id=e["id"], kind=e["kind"], date=e["date"], title=e["title"], source="calendar")
            s.add(row)
        if row.source == "headline" and e["actual"] is not None:
            row.source = "calendar"                                   # confirmed
        row.at, row.updated_at = e["at"], datetime.utcnow()
        row.actual = e["actual"] if e["actual"] is not None else row.actual
        row.previous = e["previous"] if e["previous"] is not None else row.previous
        row.forecast = e["forecast"] if e["forecast"] is not None else row.forecast
        if fresh and e["actual"] is not None:
            released.append(e)
        elif fix:
            released.append({**e, "correction": True})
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
    return (bool(c.get("weekends")) or now.weekday() < 5) and int(c["from_hour"]) <= now.hour < int(c["to_hour"])


def _colombo_now() -> datetime:
    return datetime.now(COLOMBO).replace(tzinfo=None)


# ---------------------------------------------------------------- first word: the headline that announces a release
# EconomyNext reports a CBSL decision within about half an hour of the 07:30 release (20 Nov 2026: 07:54, an hour and a
# half before the CSE opened), usually long before TradingView's calendar fills in the figure. These read the headline
# (and the article for the rate); the calendar then confirms, and a different confirmed figure goes out as a correction.
HEDGE = re.compile(r"\b(likely|expected|expects?|may|might|could|should|would|poll|survey|ahead of|analysts?|economists?|urges?|calls? (?:for|on|to)"
                   r"|if|why|how|what|questions?|criticis\w+|projected|forecasts?|seen|to reach|lawmakers?|MPs?)\b|\?", re.I)
_SL = r"^Sri Lanka(?:'s|\u2019s|\W{0,2}s)?\s+"
_VERB = r"(raises?|hikes?|increases?|cuts?|lowers?|reduces?|slashes|keeps?|holds?|maintains?|leaves?)"
# "Sri Lanka Central Bank raises key policy rate", "Sri Lanka CB keeps key policy rate steady", "Sri Lanka cuts policy rates 200bp",
# "Sri Lanka's Central Bank keeps its OPR unchanged at 7.75", "Sri Lanka central bank raises reserve ratio to 3-pct"
DECISION_HEAD = re.compile(r"(?:\b(?:central bank|CBSL|CB|monetary board)\b[^:,;]{0,12}?\s|" + _SL + r")" + _VERB +
                           r"\b[^:;]{0,40}?\b(policy rates?|key rates?|interest rates?|OPR|overnight policy rates?|rates? (?:steady|unchanged|on hold)"
                           r"|reserve ratio|SRR)\b", re.I)
# "Sri Lanka policy rate unchanged, watching ...", "Sri Lanka policy rates unchanged, CB says ...", "... policy rate floor unchanged"
# "Sri Lanka raises rates, cuts reserve ratio", "central bank cuts rates"
RATES_HEAD = re.compile(r"(?:\b(?:central bank|CBSL|CB|monetary board)\b[^:,;]{0,12}?\s|" + _SL + r")" + _VERB + r"\s+(?:its\s+|key\s+)?(rates)\b", re.I)
HOLD_HEAD = re.compile(_SL + r"(?:[^:;]{0,60}?,\s*)?policy rates? (?:floor )?(?:unchanged|steady|on hold)\b", re.I)
OPR_IN_BODY = re.compile(r"(?:Overnight Policy Rate|\bOPR\b)[^.]{0,140}?\b(?:to|at)\s+(\d{1,2}(?:\.\d{1,2})?)\s*(?:percent|per cent|pct|%)", re.I)
BP_IN_TEXT = re.compile(r"\b(\d{2,3})\s*(?:bp|bps|basis points?)\b", re.I)
PCT_IN_TITLE = re.compile(r"\b(\d{1,2}(?:\.\d{1,2})?)\s*-?\s*(?:pct|percent|%)", re.I)
_MONTHS = (r"(January|February|March|April|May|June|July|August|September|October|November|December"
           r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec)")
_MONTH_NAME = {m[:3].lower(): m for m in ("January", "February", "March", "April", "May", "June", "July", "August", "September",
                                          "October", "November", "December")}


def _hedged(t: str) -> bool:
    return bool(HEDGE.search(re.sub(_MONTHS + r"\b", " ", t)))     # "... in May" is a month, not "may"
# "Sri Lanka's national inflation rises to 41-month high of 8.5-pct in October", "Sri Lanka inflation 5.4-pct in April 2026",
# "Sri Lanka inflation tops 7-pct July 2026" (not food / core / "over 38-months" / forecasts)
INFL_HEAD = re.compile(_SL + r"(national\s+|colombo\s+|consumer\s+|CCPI\s+|NCPI\s+)?inflation\b[^:;]{0,50}?\b(\d{1,2}(?:\.\d{1,2})?)\s*-?\s*(?:pct|percent|%)"
                       r"\s+(?:in\s+)?" + _MONTHS + r"\b", re.I)


def headline_release(item: dict[str, Any], opr_now: float | None) -> dict[str, Any] | None:
    """A decision or an inflation figure announced in this headline, or None. Pure (tested on real EconomyNext headlines
    since 2019: tests/test_rates_fast.py)."""
    t = (item.get("title") or "").strip()
    m = DECISION_HEAD.search(t) or RATES_HEAD.search(t)
    hold_only = None if m else HOLD_HEAD.search(t)
    if m or hold_only:
        if _hedged(t[:(m or hold_only).end()]):                       # "analysts expect CBSL to keep ...": not the decision
            return None
        verb = m.group(1).lower() if m else "keeps"
        move = "up" if verb.startswith(("rais", "hik", "increas")) else "down" if verb.startswith(("cut", "lower", "reduc", "slash")) else "hold"
        term = m.group(2) if m else "policy rate"
        policy = not re.search(r"reserve ratio|SRR", term, re.I) or bool(re.search(r"policy rate|key rate|\bOPR\b|\brates\b", t, re.I))
        rate = None
        if policy and opr_now is not None:
            body = item.get("body") or ""
            sign = 1 if move == "up" else -1
            cands = [float(x) for x in PCT_IN_TITLE.findall(t)] + [float(x) for x in OPR_IN_BODY.findall(body)]
            if move != "hold":                                        # "cuts policy rates 200bp", "raised ... by 25 basis points"
                cands += [round(opr_now + sign * int(x) / 100, 2) for x in BP_IN_TEXT.findall(t) + BP_IN_TEXT.findall(body[:600])]
            for v in cands:
                quarter = abs(v * 4 - round(v * 4)) < 1e-6
                right = (v > opr_now) if move == "up" else (v < opr_now) if move == "down" else abs(v - opr_now) < 1e-9
                if quarter and right and abs(v - opr_now) <= 3.0 and v >= 1:
                    rate = v
                    break
            if rate is None and move == "hold" and not PCT_IN_TITLE.search(t):
                rate = opr_now                                        # a hold is the rate we have (unless the headline says otherwise)
        return {"kind": "decision", "move": move, "policy": policy, "rate": rate, "title": t, "url": item.get("url")}
    m = INFL_HEAD.search(t)
    if m and not _hedged(t[:m.end()]):
        return {"kind": "ncpi" if re.search(r"national|NCPI", m.group(1) or "", re.I) else "cpi", "value": float(m.group(2)),
                "month": _MONTH_NAME[m.group(3)[:3].lower()], "title": t, "url": item.get("url")}
    return None


def store_headlines(s: Session, items: list[dict[str, Any]], now: datetime | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """New headlines that announce a decision / an inflation figure (published in the last 18 hours, each once).
    Returns (releases with a figure, to alert as the release itself; first-word flashes without one)."""
    now = now or datetime.utcnow()
    releases, flashes = [], []
    opr = last(s, OPR)
    for it in sorted(items, key=lambda i: i.get("published") or datetime.min):
        pub = it.get("published")
        if pub is None or now - pub > timedelta(hours=18) or now - pub < timedelta(hours=-1):
            continue
        h = headline_release(it, opr[1] if opr else None)
        if h is None:
            continue
        key = f"rates_head:{it['url'][:200]}"
        if s.get(Preference, key) is not None:
            continue
        s.add(Preference(key=key, value=pub.isoformat(timespec="seconds")))
        d = colombo_date(pub)
        h["date"], h["published"] = d, pub
        if h["kind"] == "decision" and h["rate"] is not None:
            rid = f"decision:{d}"
            row = s.get(RateEvent, rid)
            if row is not None and row.actual is not None:
                continue                                              # already in from the calendar
            if row is None:
                row = RateEvent(id=rid, kind="decision", date=d, title="Interest Rate Decision", previous=opr[1] if opr else None)
                s.add(row)
            row.actual, row.source, row.updated_at = h["rate"], "headline", datetime.utcnow()
            row.previous = row.previous if row.previous is not None else (opr[1] if opr else None)
            _put(s, OPR, d, h["rate"])
            releases.append({"id": rid, "kind": "decision", "date": d, "actual": h["rate"], "previous": row.previous,
                             "forecast": row.forecast, "source": "headline", "url": h["url"], "title": h["title"]})
        elif h["kind"] in ("cpi", "ncpi"):
            row = s.scalar(select(RateEvent).where(RateEvent.kind == h["kind"], RateEvent.actual.is_(None),
                                                   RateEvent.date >= d - timedelta(days=4), RateEvent.date <= d + timedelta(days=1)))
            if row is not None and (row.previous is None or abs(h["value"] - float(row.previous)) <= 4):
                row.actual, row.source, row.updated_at = h["value"], "headline", datetime.utcnow()
                if h["kind"] == "cpi":
                    _put(s, CPI, row.date, h["value"])
                releases.append({"id": row.id, "kind": h["kind"], "date": row.date, "actual": h["value"], "previous": row.previous,
                                 "forecast": row.forecast, "source": "headline", "url": h["url"], "title": h["title"]})
            else:
                flashes.append(h)
        else:
            flashes.append(h)
        s.flush()
    return releases, flashes


# ---------------------------------------------------------------- the watchers' own health
def _ok(s: Session, src: str) -> None:
    _mark(s, src)
    s.merge(Preference(key=f"rates_err:{src}", value=None))


def _failed(src: str, exc: Exception) -> None:
    """Remember a failed read; after `outage_alert_minutes` of failures in the watching hours, tell the owner (once a day)."""
    now = datetime.utcnow()
    try:
        with SessionLocal.begin() as s:
            p = s.get(Preference, f"rates_err:{src}")
            since = (p.value or {}).get("since") if p is not None and isinstance(p.value, dict) else None
            since = since or now.isoformat(timespec="seconds")
            s.merge(Preference(key=f"rates_err:{src}", value={"since": since, "at": now.isoformat(timespec="seconds"), "error": str(exc)[:200]}))
        mins = (now - datetime.fromisoformat(since)).total_seconds() / 60
        if mins >= float(cfg()["outage_alert_minutes"]) and _in_hours(_colombo_now()):
            from . import rates_alerts
            rates_alerts.outage(src, datetime.fromisoformat(since), str(exc)[:160])
    except Exception as e2:  # noqa: BLE001 - the watchdog must never break the watcher
        log.warning("rates watchdog %s: %s", src, e2)


def errors(s: Session) -> dict[str, Any]:
    out = {}
    for src in ("feed", "calendar"):
        p = s.get(Preference, f"rates_err:{src}")
        if p is not None and isinstance(p.value, dict):
            out[src] = p.value
    return out


def poll_feed(force: bool = False, xml: str | None = None) -> dict[str, Any]:
    """Every 5 minutes, 06:00-22:00 Colombo: new bond / T-bill reports -> stored, and alerted; a headline announcing a
    policy decision or an inflation figure -> alerted at once (before the calendar has it)."""
    now = _colombo_now()
    if not cfg()["enabled"] or (not force and xml is None and not _in_hours(now)):
        return {"skipped": "outside the hours"}
    if not _lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        try:
            items = feed_items(xml if xml is not None else fetch_feed())
        except Exception as exc:
            if xml is None:
                _failed("feed", exc)
            raise
        with SessionLocal.begin() as s:
            new = store_items(s, items)
            rel, flashes = store_headlines(s, items)
            _ok(s, "feed")
        from . import rates_alerts
        first = rates_alerts.releases(rel) if rel else {}
        fl = rates_alerts.flashes(flashes) if flashes else {}
        sent = rates_alerts.markets(new)
        try:                                                     # laws / budget / regulation in the same feed (event layer)
            from . import policy
            recent = [i for i in items if kind_of(i["title"]) == "other" and i.get("published") and datetime.utcnow() - i["published"] < timedelta(days=2)]
            if recent:
                policy.scan_feed(recent)
        except Exception as exc:  # noqa: BLE001 - never in the way of the rates alerts
            log.warning("policy scan: %s", exc)
        sig = rates_alerts.signals(new_bills=new["bills"]) if (new["bills"] or rel) else None
        try:                                                     # sovereign rating actions in the same feed
            from . import lk_ratings
            lk_ratings.scan_items(items)
        except Exception as exc:  # noqa: BLE001
            log.warning("ratings scan: %s", exc)
        try:                                                     # IMF programme events in the same feed
            from . import lk_imf
            lk_imf.scan_items(items)
        except Exception as exc:  # noqa: BLE001
            log.warning("imf scan: %s", exc)
        try:                                                     # excess liquidity / call money, when an article states them
            from . import lk_econ
            with SessionLocal.begin() as s:
                lk_econ.store_liquidity(s, items)
        except Exception as exc:  # noqa: BLE001
            log.warning("liquidity scan: %s", exc)
        return {"bonds": len(new["bonds"]), "bills": len(new["bills"]), "releases": len(rel), "flashes": len(flashes), **sent,
                **({"first_word": first} if first else {}), **({"flash_alerts": fl} if fl else {}), **({"signals": sig} if sig else {})}
    except Exception as exc:
        log.warning("rates feed: %s", exc)
        return {"error": str(exc)[:200]}
    finally:
        _lock.release()


def poll_policy(js: dict[str, Any] | None = None, bars: list[dict[str, Any]] | None = None,
                monthly: dict[str, list[dict[str, Any]]] | None = None, light: bool = False, policy: bool = True) -> dict[str, Any]:
    """The calendar (decisions, inflation), the policy-rate history and the monthly credit / money / reserves figures;
    alerts what was just released, then any change in the rate signals (rates_alerts.signals)."""
    out: dict[str, Any] = {}
    released: list[dict[str, Any]] = []
    live = bars is None                       # tests pass their own bars and never reach the network for the monthly figures
    try:
        today = date.today()
        if js is None:
            try:
                js = fetch_calendar(today - timedelta(days=45), today + timedelta(days=120))
            except Exception as exc:
                _failed("calendar", exc)
                raise
        with SessionLocal.begin() as s:
            released = store_calendar(s, calendar_events(js))
            _ok(s, "calendar")
        out["released"] = len(released)
    except Exception as exc:
        log.warning("rates calendar: %s", exc)
        out["calendar_error"] = str(exc)[:200]
    try:
        bars = bars if bars is not None else (fetch_policy_bars(60) if policy else [])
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
        monthly = monthly if monthly is not None else (fetch_monthly() if live and not light else {})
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


WATCH_KINDS = ("decision", "cpi", "ncpi")
# when the figure should be out by (Colombo): CBSL announces at 07:30; the statistics office in the afternoon
EXPECTED_BY = {"decision": (9, 0), "cpi": (18, 0), "ncpi": (18, 0)}


def due_today(s: Session, today: date) -> list[RateEvent]:
    return list(s.scalars(select(RateEvent).where(RateEvent.kind.in_(WATCH_KINDS), RateEvent.actual.is_(None),
                                                  RateEvent.date >= today - timedelta(days=1), RateEvent.date <= today)
                          .order_by(RateEvent.date)))


def release_watch(now: datetime | None = None) -> dict[str, Any]:
    """Every 2 minutes. On the day a policy decision or an inflation figure is due (06:00-23:00 Colombo): the calendar and
    the news feed until the figure is in, whichever has it first; the day after, every 15 minutes. Past the time it should
    be out by, with nothing from any source, one alert says so (silence must never read as "nothing happened")."""
    now = now or _colombo_now()
    today = now.date()
    with SessionLocal() as s:
        due = due_today(s, today)
        info = [(r.id, r.kind, r.date) for r in due]
    if not info:
        return {"due": False}
    on_day = [x for x in info if x[2] == today]
    if on_day and not (6 <= now.hour < 23):
        return {"due": True, "skipped": "night"}
    if not on_day and now.minute % 15 >= int(cfg()["release_every_minutes"]):
        return {"due": True, "skipped": "every 15 minutes the day after"}
    out: dict[str, Any] = {"due": True, "watching": [x[0] for x in info]}
    out["calendar"] = poll_policy(light=True, policy=any(x[1] == "decision" for x in info))
    out["feed"] = poll_feed(force=True)
    out["missing"] = missing_check(now)
    return out


def missing_check(now: datetime | None = None) -> dict[str, Any]:
    now = now or _colombo_now()
    with SessionLocal() as s:
        late = []
        for r in due_today(s, now.date()):
            h, m = EXPECTED_BY[r.kind]
            by = datetime.combine(r.date, datetime.min.time()).replace(hour=h, minute=m)
            if now >= by:
                late.append({"id": r.id, "kind": r.kind, "date": r.date, "by": by})
    if not late:
        return {"late": 0}
    from . import rates_alerts
    return rates_alerts.missing(late)


def watch_status(s: Session, now: datetime | None = None) -> dict[str, Any]:
    """For the RATE page: what is being watched, how often, and whether the sources answer."""
    now = now or _colombo_now()
    c = cfg()
    due = due_today(s, now.date())
    return {"feed_every_minutes": int(c["feed_every_minutes"]), "release_every_minutes": int(c["release_every_minutes"]),
            "hours": f"{int(c['from_hour']):02d}:00-{int(c['to_hour']):02d}:00", "weekends": bool(c.get("weekends")),
            "in_hours": _in_hours(now), "last": source_status(s), "errors": errors(s),
            "due": [{"id": r.id, "kind": r.kind, "label": KIND_LABEL.get(r.kind, r.kind), "date": str(r.date)} for r in due]}


def heads_up(today: date | None = None) -> dict[str, Any]:
    """18:00 the day before and 06:15 on the day (Colombo): a decision or an inflation release due today or tomorrow
    (each once). It used to run at 08:05, after CBSL's 07:30 announcement."""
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
