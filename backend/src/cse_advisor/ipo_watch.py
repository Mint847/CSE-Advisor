"""IPO pre-alerts: big IPOs and the companies on your IPO watch list, from the first filing to the first trade.

Sources:
- Finnhub's IPO calendar (FINNHUB_API_KEY), every `calendar_every_hours`: upcoming, priced and withdrawn IPOs on US
  exchanges with the price range, share count and deal size.
- SEC EDGAR full-text search (SEC_CONTACT), daily: S-1 / F-1 registrations, their amendments and the final prospectus
  (424B4) filed by a company whose name is on the watch list. This is the earliest public sign, often weeks ahead.
- TradingView: the first trade (the ticker gets a price).

Which IPOs: deal size >= ipo.min_deal_usd (default USD 500M), or the company's name is on the watch list. Blank-check
companies (SPACs: SIC 6770 or "Acquisition Corp" in the name) are skipped.

Each stage is announced once (IpoEvent.alerted): filed -> range -> week (pricing within 7 days) -> eve (the day before) ->
priced -> trading; withdrawn at any point. A followed IPO that starts trading is added to the GLB list ("New listings").
Dates slip and deals are pulled: every alert before pricing says "expected".
"""
from __future__ import annotations

import logging
import re
import threading
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import world_sources as ws
from .config import settings
from .db import GlobalStock, IpoEvent, IpoWatch, Preference, SessionLocal

log = logging.getLogger(__name__)
SEED_KEY = "ipo_watch_seeded"
CAL_KEY = "ipo_calendar_at"
SEC_KEY = "ipo_sec_at"
FORMS = ["S-1", "S-1/A", "F-1", "F-1/A", "424B4"]
SPAC = re.compile(r"\b(acquisition (corp|corporation|company|co)|blank check|spac)\b", re.I)
SUFFIX = re.compile(r"\b(inc|incorporated|corp|corporation|co|company|ltd|limited|plc|pbc|llc|lp|holdings?|group|class [a-z]|"
                    r"ordinary shares|common stock|american depositary shares|ads|n\.?v|s\.?a|ag|se)\b\.?", re.I)
STAGES = ("filed", "range", "week", "eve", "priced", "trading", "withdrawn")
_lock = threading.Lock()


def cfg() -> dict[str, Any]:
    return {"enabled": True, "min_deal_usd": 500e6, "calendar_every_hours": 6, "calendar_days_ahead": 60, "sec_search_hour": 7,
            "auto_add_glb": True, "watch_names": [], **(settings().get("ipo") or {})}


def norm(name: str) -> str:
    """'Anthropic, PBC Class A' -> 'anthropic' (the key that joins Finnhub's and the SEC's names)."""
    n = SUFFIX.sub(" ", name or "")
    n = re.sub(r"[^a-z0-9 ]+", " ", n.lower())
    return re.sub(r"\s+", " ", n).strip()


def parse_price(p: Any) -> tuple[float | None, float | None]:
    """Finnhub's price: '20.00-23.00' (a range) or '21.00' (priced) -> (low, high)."""
    if p is None or p == "":
        return None, None
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", str(p))]
    if not nums:
        return None, None
    return min(nums), max(nums)


# ---------------------------------------------------------------- the watch list
def seed_watch(s: Session) -> None:
    if s.get(Preference, SEED_KEY) is not None:
        return
    have = {w.name.lower() for w in s.scalars(select(IpoWatch))}
    for n in cfg().get("watch_names") or []:
        if n.lower() not in have:
            s.add(IpoWatch(name=n))
    s.add(Preference(key=SEED_KEY, value=True))


def watch_names(s: Session) -> list[str]:
    seed_watch(s)
    return [w.name for w in s.scalars(select(IpoWatch).order_by(IpoWatch.name))]


def is_watched(name: str, watched: list[str]) -> bool:
    n = norm(name)
    return any(re.search(rf"(^| ){re.escape(norm(w))}( |$)", n) for w in watched if norm(w))


def qualifies(ev: IpoEvent) -> bool:
    return ev.watched or (ev.deal_usd or 0) >= float(cfg()["min_deal_usd"])


def _event(s: Session, name: str) -> IpoEvent:
    key = f"name:{norm(name)}"[:80]
    ev = s.get(IpoEvent, key)
    if ev is None:
        ev = IpoEvent(key=key, name=name[:200], alerted=[], sources=[])
        s.add(ev)
    return ev


def _src(ev: IpoEvent, src: str) -> None:
    if src not in (ev.sources or []):
        ev.sources = [*(ev.sources or []), src]


# ---------------------------------------------------------------- reading the sources
def apply_calendar(s: Session, rows: list[dict[str, Any]], watched: list[str], today: date | None = None) -> int:
    """Finnhub IPO calendar rows -> IpoEvent (SPACs skipped). Returns how many rows were kept."""
    today = today or date.today()
    n = 0
    for r in rows:
        name = (r.get("name") or "").strip()
        if not name or SPAC.search(name):
            continue
        ev = _event(s, name)
        ev.watched = ev.watched or is_watched(name, watched)
        ev.symbol = (r.get("symbol") or ev.symbol or None)
        ev.exchange = (r.get("exchange") or ev.exchange or None)
        try:                                            # once it trades, the first-trade date is known: the calendar never moves it
            if ev.status != "trading" and r.get("date"):
                ev.ipo_date = date.fromisoformat(str(r.get("date"))[:10])
        except ValueError:
            pass
        lo, hi = parse_price(r.get("price"))
        st = (r.get("status") or "").lower()
        ev.shares = float(r["numberOfShares"]) if r.get("numberOfShares") else ev.shares
        if st == "priced" and lo is not None:
            ev.price = hi if lo == hi else (lo + hi) / 2
        elif lo is not None:
            ev.price_low, ev.price_high = lo, hi
        val = r.get("totalSharesValue")
        if val:
            ev.deal_usd = float(val)
        elif ev.shares and (ev.price or ev.price_high):
            ev.deal_usd = ev.shares * (ev.price or ((ev.price_low or 0) + (ev.price_high or 0)) / 2)
        if ev.status != "trading":
            ev.status = {"priced": "priced", "withdrawn": "withdrawn", "filed": "filed"}.get(st, "expected" if ev.ipo_date else ev.status or "filed")
        _src(ev, "finnhub")
        ev.updated_at = datetime.utcnow()
        n += 1
    return n


TICKER_IN_NAME = re.compile(r"\(([A-Z][A-Z0-9.\-]{0,7}(?:, ?[A-Z][A-Z0-9.\-]{0,7})*)\)")
CIK_IN_NAME = re.compile(r"\(CIK (\d+)\)")


def apply_sec(s: Session, raw: dict[str, Any], watched: list[str]) -> int:
    """SEC full-text search hits -> IpoEvent for watched names: the first filing, the latest form, the ticker if given."""
    best: dict[str, dict[str, Any]] = {}
    for h in ((raw or {}).get("hits") or {}).get("hits") or []:
        src = h.get("_source") or {}
        names = src.get("display_names") or []
        if not names or "6770" in (src.get("sics") or []):
            continue
        disp = names[0]
        company = re.sub(r"\s*\(.*$", "", disp).strip()
        if not company or SPAC.search(company) or not is_watched(company, watched):
            continue
        b = best.setdefault(company, {"first": None, "last": None, "form": None, "ticker": None, "cik": None})
        d = src.get("file_date")
        if d and (b["first"] is None or d < b["first"]):
            b["first"] = d
        if d and (b["last"] is None or d >= b["last"]):
            b["last"], b["form"] = d, src.get("form")
        t = TICKER_IN_NAME.search(disp)
        b["ticker"] = b["ticker"] or (t.group(1).split(",")[0].strip() if t else None)
        c = CIK_IN_NAME.search(disp)
        b["cik"] = b["cik"] or (int(c.group(1)) if c else None)
    for company, b in best.items():
        ev = _event(s, company)
        ev.watched = True
        ev.cik = ev.cik or b["cik"]
        ev.symbol = ev.symbol or b["ticker"]
        if b["first"]:
            f = date.fromisoformat(b["first"])
            ev.first_filed = min(ev.first_filed, f) if ev.first_filed else f
        if b["last"] and (ev.last_filing_date is None or date.fromisoformat(b["last"]) >= ev.last_filing_date):
            ev.last_filing, ev.last_filing_date = b["form"], date.fromisoformat(b["last"])
        if b["form"] == "424B4" and ev.status in ("filed", "expected"):
            ev.status = "priced"                       # the final prospectus is filed once the price is set
        _src(ev, "sec")
        ev.updated_at = datetime.utcnow()
    return len(best)


def read_calendar(today: date | None = None) -> dict[str, Any]:
    if not ws.finnhub_enabled():
        return {"skipped": "no FINNHUB_API_KEY"}
    today = today or date.today()
    rows = ws.fh_ipo_calendar(today - timedelta(days=30), today + timedelta(days=int(cfg()["calendar_days_ahead"])))
    with SessionLocal.begin() as s:
        n = apply_calendar(s, rows, watch_names(s), today)
        s.merge(Preference(key=CAL_KEY, value=datetime.utcnow().isoformat()))
    return {"calendar": n}


def read_sec(today: date | None = None, names: list[str] | None = None) -> dict[str, Any]:
    if not ws.sec_enabled():
        return {"skipped": "no SEC_CONTACT"}
    today = today or date.today()
    with SessionLocal.begin() as s:
        watched = watch_names(s)
    found = 0
    for n in names or watched:
        try:
            raw = ws.sec_search(f'"{n}"', FORMS, today - timedelta(days=180), today)
        except Exception as exc:  # noqa: BLE001
            log.info("SEC search %s: %s", n, exc)
            continue
        with SessionLocal.begin() as s:
            found += apply_sec(s, raw, watched)
    with SessionLocal.begin() as s:
        s.merge(Preference(key=SEC_KEY, value=datetime.utcnow().isoformat()))
    return {"sec": found}


def check_trading(today: date | None = None, quotes: dict[str, dict[str, Any]] | None = None) -> int:
    """Followed IPOs due by today: has the ticker started trading on TradingView? Records the first open / close."""
    today = today or date.today()
    from .globalstocks import TRY_EXCHANGES
    with SessionLocal() as s:
        due = [(e.key, e.symbol, e.exchange) for e in s.scalars(select(IpoEvent).where(IpoEvent.status.in_(("expected", "priced", "filed")),
                                                                                         IpoEvent.symbol.is_not(None)))
               if (e.ipo_date is None or e.ipo_date <= today) and qualifies(e)]
    if not due:
        return 0
    cands: dict[str, str] = {}
    for key, sym, ex in due:
        exs = [_tv_exchange(ex)] if ex and _tv_exchange(ex) else TRY_EXCHANGES[:3]
        for e in exs:
            cands[f"{e}:{sym.upper()}"] = key
    if quotes is None:
        quotes = ws.tv_scan(list(cands), ["description", "close", "open", "high", "low", "volume", "currency", "type"])
    n = 0
    with SessionLocal.begin() as s:
        for tvsym, q in quotes.items():
            if q.get("close") is None or tvsym not in cands:
                continue
            ev = s.get(IpoEvent, cands[tvsym])
            if ev is None or ev.status == "trading":
                continue
            first = (norm(ev.name).split() or [""])[0]
            if first and first not in norm(q.get("description") or ""):
                continue                               # the ticker belongs to some other company
            ev.status, ev.glb_symbol = "trading", tvsym
            ev.first_open, ev.first_close = q.get("open"), q.get("close")
            ev.ipo_date = ev.ipo_date or today
            _src(ev, "tradingview")
            n += 1
    return n


def _tv_exchange(ex: str | None) -> str | None:
    e = (ex or "").upper()
    return "NASDAQ" if "NASDAQ" in e else "NYSE" if "NYSE" in e or "NEW YORK" in e else "AMEX" if "AMEX" in e or "AMERICAN" in e else None


# ---------------------------------------------------------------- stages and alerts
def _money(v: float | None) -> str:
    if not v:
        return "?"
    return f"${v / 1e9:,.2f}B" if v >= 1e9 else f"${v / 1e6:,.0f}M"


def due_stages(ev: IpoEvent, today: date) -> list[str]:
    """The stages this IPO has reached that were not announced yet, in order."""
    done = set(ev.alerted or [])
    out = []
    if ev.status == "withdrawn":
        return [] if "withdrawn" in done or not done else ["withdrawn"]
    if ev.first_filed or ev.status in ("filed", "expected", "priced", "trading"):
        out.append("filed")
    if ev.price_low is not None or ev.price is not None:
        out.append("range")
    if ev.ipo_date and ev.status in ("expected", "priced") and 0 <= (ev.ipo_date - today).days <= 7:
        out.append("week")
    if ev.ipo_date and ev.status in ("expected", "priced") and 0 <= (ev.ipo_date - today).days <= 1:
        out.append("eve")
    if ev.status in ("priced", "trading") and ev.price is not None:
        out.append("priced")
    if ev.status == "trading":
        out.append("trading")
    return [x for x in out if x not in done]


def stage_text(ev: IpoEvent, stage: str, today: date) -> str:
    tick = f" ({ev.exchange + ':' if ev.exchange else ''}{ev.symbol})" if ev.symbol else ""
    when = f" on {ev.ipo_date:%a %d %b}" if ev.ipo_date else ""
    if stage == "filed":
        form = f"{ev.last_filing} filed {ev.last_filing_date:%d %b}" if ev.last_filing and ev.last_filing_date else "registration filed"
        return f"{ev.name}{tick} is preparing to go public ({form}). The date, price and size are still to come."
    if stage == "range":
        rng = f"${ev.price_low:,.2f}–${ev.price_high:,.2f}" if ev.price_low is not None else f"${ev.price:,.2f}"
        size = f", {ev.shares / 1e6:,.1f}M shares (about {_money(ev.deal_usd)})" if ev.shares else ""
        return f"{ev.name}{tick} set its IPO price range: {rng}{size}; expected{when or ' soon'}."
    if stage == "week":
        return f"{ev.name}{tick} IPO expected this week{when} (range {('$%.2f–$%.2f' % (ev.price_low, ev.price_high)) if ev.price_low is not None else 'not set'}, about {_money(ev.deal_usd)})."
    if stage == "eve":
        d = (ev.ipo_date - today).days if ev.ipo_date else None
        return f"{ev.name}{tick} is expected to {'start trading today' if d == 0 else 'price tonight and start trading tomorrow'}{when}. Dates can still slip."
    if stage == "priced":
        return f"{ev.name}{tick} priced its IPO at ${ev.price:,.2f}" + (f", raising about {_money(ev.deal_usd)}" if ev.deal_usd else "") + f"{'; trading' + when if ev.ipo_date else ''}."
    if stage == "trading":
        vs = f" vs the IPO price ${ev.price:,.2f} ({(ev.first_open / ev.price - 1) * 100:+.1f}%)" if ev.price and ev.first_open else ""
        return f"{ev.name} started trading as {ev.glb_symbol}: opened {'$%.2f' % ev.first_open if ev.first_open else '?'}{vs}." + (" Added to GLB › New listings." if cfg()["auto_add_glb"] else "")
    return f"{ev.name}{tick} IPO was withdrawn or postponed."


def announce(today: date | None = None) -> dict[str, Any]:
    """Alert every new stage of every followed IPO (once each), and add the ones now trading to GLB."""
    from . import world_alerts
    today = today or date.today()
    items, added = [], []
    with SessionLocal.begin() as s:
        for ev in s.scalars(select(IpoEvent)):
            if not qualifies(ev):
                continue
            reached = due_stages(ev, today)
            # a late start (the app first hears of an IPO several stages along): say only the latest, mark all as said
            say = reached[-1:] if not ev.alerted and len(reached) > 1 else reached
            if reached:
                ev.alerted = [*(ev.alerted or []), *(x for x in reached if x not in say)]
            for st in say:
                txt = stage_text(ev, st, today)
                icon = {"filed": "📝", "range": "🏷️", "week": "📅", "eve": "⏰", "priced": "💵", "trading": "🔔", "withdrawn": "✖️"}[st]
                items.append({"kind": "ipo", "symbol": None, "inbox": txt, "key": f"ipo:{ev.key}:{st}",
                              "data": {"ipo": ev.key, "stage": st, "name": ev.name, "symbol": ev.symbol, "glb": ev.glb_symbol},
                              "telegram": f"{icon} <b>IPO</b> {txt}"})
                ev.alerted = [*(ev.alerted or []), st]
            if ev.status == "trading" and ev.glb_symbol and cfg()["auto_add_glb"] and not s.get(GlobalStock, ev.glb_symbol):
                from .globalstocks import NEW_LISTINGS, default_aliases, split
                s.add(GlobalStock(symbol=ev.glb_symbol, name=ev.name[:200], group=NEW_LISTINGS, aliases=default_aliases(ev.name, split(ev.glb_symbol)[1])[:8]))
                added.append(ev.glb_symbol)
    out = world_alerts.emit_many(items, head="🗓️ <b>{n} IPO updates</b>") if items else {"events": 0, "telegram": 0}
    for sym in added:                                   # prices, news and engines for the new listing, in the background
        from .globalstocks import refresh_one
        threading.Thread(target=refresh_one, args=(sym,), kwargs={"news": True}, daemon=True, name=f"ipo-add-{sym}").start()
    return {**out, "stages": len(items), "added": added}


def poll(force: bool = False, now: datetime | None = None) -> dict[str, Any]:
    """Every 15 minutes: the IPO calendar when due (every few hours), the SEC search when due (daily), the first-trade
    check for IPOs due today, then the alerts."""
    if not cfg()["enabled"] or not _lock.acquire(blocking=False):
        return {"skipped": "disabled or already running"}
    try:
        now = now or datetime.utcnow()
        out: dict[str, Any] = {}
        with SessionLocal.begin() as s:
            seed_watch(s)
            cal = s.get(Preference, CAL_KEY)
            sec = s.get(Preference, SEC_KEY)
        age = lambda p: (now - datetime.fromisoformat(p.value)).total_seconds() / 3600 if p and p.value else 1e9   # noqa: E731
        if force or age(cal) >= float(cfg()["calendar_every_hours"]):
            try:
                out.update(read_calendar())
            except Exception as exc:  # noqa: BLE001
                out["calendar_error"] = str(exc)[:200]
        if force or age(sec) >= 20:
            try:
                out.update(read_sec())
            except Exception as exc:  # noqa: BLE001
                out["sec_error"] = str(exc)[:200]
        try:
            out["trading"] = check_trading()
        except Exception as exc:  # noqa: BLE001
            out["trading_error"] = str(exc)[:200]
        out.update(announce())
        return out
    finally:
        _lock.release()


def listing(s: Session, today: date | None = None) -> dict[str, Any]:
    """The GLB page's IPO section: upcoming, recently listed (with the return since), the watch list."""
    today = today or date.today()
    rows = list(s.scalars(select(IpoEvent)))

    def row(e: IpoEvent) -> dict[str, Any]:
        return {"key": e.key, "name": e.name, "symbol": e.symbol, "exchange": e.exchange, "status": e.status, "date": str(e.ipo_date) if e.ipo_date else None,
                "price_low": e.price_low, "price_high": e.price_high, "price": e.price, "shares": e.shares, "deal_usd": e.deal_usd,
                "first_filed": str(e.first_filed) if e.first_filed else None, "last_filing": e.last_filing,
                "last_filing_date": str(e.last_filing_date) if e.last_filing_date else None, "watched": e.watched, "qualifies": qualifies(e),
                "first_open": e.first_open, "first_close": e.first_close, "glb": e.glb_symbol, "sources": e.sources or [],
                "sec_url": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={e.cik}&type=S-1" if e.cik else None}
    upcoming = sorted((row(e) for e in rows if e.status in ("filed", "expected", "priced") and (e.ipo_date is None or e.ipo_date >= today - timedelta(days=3))
                       and qualifies(e)), key=lambda r: (r["date"] or "9999", r["name"]))
    recent = sorted((row(e) for e in rows if e.status == "trading" and (e.ipo_date is None or e.ipo_date >= today - timedelta(days=120))),
                    key=lambda r: r["date"] or "", reverse=True)
    others = sorted((row(e) for e in rows if e.status in ("expected", "priced") and not qualifies(e) and e.ipo_date and today <= e.ipo_date <= today + timedelta(days=14)),
                    key=lambda r: r["date"] or "")
    watch = [{"id": w.id, "name": w.name} for w in s.scalars(select(IpoWatch).order_by(IpoWatch.name))]
    cal, sec = s.get(Preference, CAL_KEY), s.get(Preference, SEC_KEY)
    return {"upcoming": upcoming, "recent": recent, "smaller": others[:20], "watch": watch, "min_deal_usd": float(cfg()["min_deal_usd"]),
            "sources": {"finnhub": ws.finnhub_enabled(), "sec": ws.sec_enabled(), "calendar_at": cal.value if cal else None, "sec_at": sec.value if sec else None}}
