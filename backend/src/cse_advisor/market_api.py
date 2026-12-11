"""Market-overview routes: heatmap, the news & announcements feed, the calendar, key stats and the quote card for any
listed stock. Display only: nothing here feeds an engine."""
from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select

from . import accounts, ingest, listed_meta
from .auth import User, current_user
from .cse_client import client
from .db import Announcement, Headline, ListedMeta, Security, SectorDaily, SessionLocal

log = logging.getLogger(__name__)
router = APIRouter()


def _listed() -> list[dict[str, Any]]:
    from .main import _all_listed            # one cached CSE request shared with the All-stocks tab
    try:
        return _all_listed()
    except Exception as exc:  # noqa: BLE001 - unofficial endpoint
        log.warning("listed stocks: %s", exc)
        raise HTTPException(502, "Couldn't reach the CSE for prices. Try again in a minute.") from exc


# ------------------------------------------------------------------ heatmap
@router.get("/api/heatmap")
def heatmap(u: User = Depends(current_user)) -> dict[str, Any]:
    """Every listed stock with its day change, market cap and sector, for the treemap; plus the S&P/CSE sector indices."""
    rows = _listed()
    with SessionLocal() as s:
        meta = listed_meta.lookup(s)
        mine = accounts.user_symbols(s, u.uid)
        last = s.scalar(select(SectorDaily.date).order_by(SectorDaily.date.desc()).limit(1))
        idx = s.scalars(select(SectorDaily).where(SectorDaily.date == last)).all() if last else []
        age = listed_meta.age_days(s)
    out = []
    for r in rows:
        m = meta.get(r["symbol"], {})
        cap = r.get("market_cap") or m.get("market_cap")
        if not r.get("price") or not cap:
            continue
        out.append({"symbol": r["symbol"], "name": r["name"], "price": r["price"], "change_pct": r.get("change_pct") or 0.0,
                    "turnover": r.get("turnover") or 0.0, "market_cap": cap, "sector": m.get("sector") or "Other",
                    "industry": m.get("industry"), "mine": r["symbol"] in mine})
    return {"stocks": out, "meta_age_days": round(age, 1) if age is not None else None,
            "indices": [{"code": x.code, "name": x.name, "change_pct": x.change_pct, "value": x.value} for x in idx],
            "indices_date": last.isoformat() if last else None}


# ------------------------------------------------------------------ news & announcements feed
def _tone_ok(tone: float | None, want: str) -> bool:
    if want == "all":
        return True
    if tone is None:
        return want == "neutral"
    return tone > 0.15 if want == "positive" else tone < -0.15 if want == "negative" else abs(tone) <= 0.15


@router.get("/api/feed")
def feed(scope: str = Query("mine", pattern="^(mine|all)$"), kind: str = Query("all", pattern="^(all|announcement|headline)$"),
         tone: str = Query("all", pattern="^(all|positive|negative|neutral)$"), q: str = "", days: int = Query(14, ge=1, le=365),
         symbol: str | None = None, limit: int = Query(150, ge=1, le=500), u: User = Depends(current_user)) -> dict[str, Any]:
    """Announcements and headlines in one list, newest first. 'mine' = stocks on your lists or held (plus market-wide and
    macro headlines, which concern everyone)."""
    since = datetime.now() - timedelta(days=days)
    needle = q.strip().lower()
    items: list[dict[str, Any]] = []
    with SessionLocal() as s:
        mine = accounts.user_symbols(s, u.uid)
        names = {x.symbol: x.name for x in s.scalars(select(Security))}
        if kind in ("all", "announcement"):
            sel = select(Announcement).where(Announcement.date >= since)
            if symbol:
                sel = sel.where(Announcement.symbol == symbol)
            elif scope == "mine":
                sel = sel.where(Announcement.symbol.in_(mine or {""}))
            for a in s.scalars(sel.order_by(Announcement.date.desc()).limit(1500)):
                items.append({"type": "announcement", "id": f"a{a.id}", "at": a.date.isoformat(timespec="minutes") if a.date else None,
                              "title": a.title, "source": "CSE", "symbols": [a.symbol], "category": a.category, "tone": a.sentiment,
                              "importance": a.materiality, "link": None, "detail": a.attachment})
        if kind in ("all", "headline"):
            sel = select(Headline).where(Headline.published >= since)
            seen_cluster: set[str] = set()
            for h in s.scalars(sel.order_by(Headline.published.desc()).limit(2500)):
                llm = h.llm or {}
                about = [c["symbol"] for c in llm.get("companies") or [] if c.get("about") == "primary"] if llm.get("by") else (h.symbols or [])
                if symbol and symbol not in about:
                    continue
                if scope == "mine" and not symbol and about and not (set(about) & mine):
                    continue                     # a headline about somebody else's stock
                if scope == "mine" and not symbol and not about and (h.kind or "local") == "company":
                    continue
                key = h.cluster or h.id          # the same story from several outlets once
                if key in seen_cluster:
                    continue
                seen_cluster.add(key)
                items.append({"type": "headline", "id": f"h{h.id}", "at": h.published.isoformat(timespec="minutes") if h.published else None,
                              "title": h.title, "source": h.outlet or h.source, "symbols": about, "category": llm.get("category") or h.kind,
                              "tone": h.tone, "importance": None, "link": h.link, "detail": llm.get("reason")})
    out = []
    for it in items:
        if not _tone_ok(it["tone"], tone):
            continue
        if needle and needle not in (it["title"] or "").lower() and not any(needle in x.lower() or needle in (names.get(x) or "").lower() for x in it["symbols"]) \
                and needle not in (it["category"] or "").lower():
            continue
        out.append(it)
    out.sort(key=lambda x: x["at"] or "", reverse=True)
    return {"count": len(out), "items": out[:limit], "names": {x: names.get(x) for it in out[:limit] for x in it["symbols"] if names.get(x)}}


# ------------------------------------------------------------------ calendar
_CAL: dict[str, Any] = {"at": 0.0, "rows": None}
_CAL_LOCK = threading.Lock()
CAL_TTL = 900.0


def _calendar_rows(symbols: list[str]) -> list[dict[str, Any]]:
    """Upcoming dated events (results due, ex-dividend, payment, AGM, corporate actions) for these stocks, nearest first.
    Built the same way as each stock's CN tab, so the two always agree; cached for 15 minutes."""
    from . import catalysts, engine as eng
    rows: list[dict[str, Any]] = []
    with SessionLocal() as s:
        md = eng.load_market(s)
        for sym in symbols:
            try:
                adj, _ = eng.load_adjusted(s, sym)
                c = catalysts.build(s, sym, adj["close"] if not adj.empty else adj, md["aspi"] if "aspi" in md else None)
            except Exception as exc:  # noqa: BLE001
                log.warning("calendar %s: %s", sym, exc)
                continue
            rows += [{"symbol": sym, **e} for e in c.get("calendar", [])]
    return sorted(rows, key=lambda e: (e["date"], e["symbol"]))


@router.get("/api/calendar")
def calendar(scope: str = Query("mine", pattern="^(mine|all)$"), days: int = Query(90, ge=7, le=120), u: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        mine = accounts.user_symbols(s, u.uid)
        tracked = ingest.watchlist_symbols(s)
        names = {x.symbol: x.name for x in s.scalars(select(Security))}
    with _CAL_LOCK:
        if _CAL["rows"] is None or time.monotonic() - _CAL["at"] > CAL_TTL or set(_CAL.get("syms", [])) != set(tracked):
            _CAL["rows"], _CAL["at"], _CAL["syms"] = _calendar_rows(sorted(tracked)), time.monotonic(), sorted(tracked)
        rows = _CAL["rows"]
    end = (date.today() + timedelta(days=days)).isoformat()
    import numpy as _np
    today = date.today()
    # sessions until the event: weekdays from today to then (the CSE's future holidays are not known, so it is approximate)
    shown = [{**r, "mine": r["symbol"] in mine, "sessions": int(_np.busday_count(today, date.fromisoformat(r["date"]))) if r["date"] >= today.isoformat() else None}
             for r in rows if r["date"] <= end and (scope == "all" or r["symbol"] in mine)]
    if scope == "all":                       # results due for every listed company (from the earnings history), not only tracked ones
        try:
            from . import results_watch
            from .db import EarningsCompany
            have = {r["symbol"] for r in shown if r.get("kind") == "results_due"}
            with SessionLocal() as s:
                due = results_watch.market_due(s, today, days=min(days, 60))
                names.update({c.symbol: c.name for c in s.scalars(select(EarningsCompany).where(EarningsCompany.symbol.in_([d["symbol"] for d in due])))
                              if c.symbol not in names})
            for d in due:
                if d["symbol"] in have or d["expected"] < today.isoformat():
                    continue
                shown.append({"symbol": d["symbol"], "date": d["expected"], "kind": "results_due", "title": f"{d['label']} results (estimated)",
                              "detail": f"{d['basis']}; CSE deadline {d['deadline']}", "mine": d["symbol"] in mine,
                              "sessions": int(_np.busday_count(today, date.fromisoformat(d["expected"])))})
            shown.sort(key=lambda e: (e["date"], e["symbol"]))
        except Exception as exc:  # noqa: BLE001 - the calendar loads without it
            log.warning("market-wide results due: %s", exc)
    try:                                     # GLB stocks' report dates (shared, so in both scopes; times in Colombo)
        from . import world_earnings
        with SessionLocal() as s:
            for w in world_earnings.calendar(s, days):
                if w["date"] < today.isoformat():
                    continue
                est = f"EPS estimate {w['eps_est']:.4f} {w['est_currency']}" if w.get("eps_est") is not None else ""
                shown.append({"symbol": w["symbol"], "date": w["date"], "kind": "world_results", "title": f"{w['ticker']} results ({w['when']})",
                              "detail": " · ".join(x for x in (f"about {w['colombo']} Colombo" if w.get("colombo") else "", est) if x), "mine": True, "sessions": None})
                names[w["symbol"]] = w["name"]
        shown.sort(key=lambda e: (e["date"], e["symbol"]))
    except Exception as exc:  # noqa: BLE001
        log.warning("world report dates: %s", exc)
    try:                                     # every company's dividends (XD and payment days) from the market-wide corporate actions
        from . import dividends
        have = {(r["symbol"], r["date"]) for r in shown if r.get("kind") in ("ex_dividend", "dividend_payment")}
        with SessionLocal() as s:
            for d in dividends.upcoming(s, today, days=days, mine=mine):
                if scope != "all" and not d["mine"]:
                    continue
                for kind, when in (("ex_dividend", d["xd"]), ("dividend_payment", d["payment"])):
                    if when is None or when < today or (d["symbol"], str(when)) in have:
                        continue
                    title = f"{'Ex-dividend' if kind == 'ex_dividend' else 'Dividend paid'}: LKR {d['dps']:g} a share"
                    detail = " · ".join(x for x in (d.get("label") or "", f"{d['yield'] * 100:.2f}% of the price" if d.get("yield") else "") if x)
                    shown.append({"symbol": d["symbol"], "date": str(when), "kind": kind, "title": title, "detail": detail, "mine": d["mine"],
                                  "sessions": int(_np.busday_count(today, when))})
        shown.sort(key=lambda e: (e["date"], e["symbol"] or ""))
    except Exception as exc:  # noqa: BLE001
        log.warning("calendar dividends: %s", exc)
    try:                                     # Sri Lanka rates: CBSL decisions and inflation releases
        from .db import RateEvent
        with SessionLocal() as s:
            for e in s.scalars(select(RateEvent).where(RateEvent.kind.in_(("decision", "cpi", "ncpi", "gdp", "imf_sched")), RateEvent.date >= today,
                                                       RateEvent.date <= today + timedelta(days=days), RateEvent.actual.is_(None))):
                title = {"decision": "CBSL policy rate decision", "cpi": "CCPI inflation (Colombo)", "ncpi": "NCPI inflation (national)",
                         "gdp": "GDP growth (quarterly)", "imf_sched": "IMF board meeting on Sri Lanka"}[e.kind]
                detail = (f"consensus {e.forecast:.2f}% · now {e.previous:.2f}%" if e.kind == "decision" and e.forecast is not None and e.previous is not None
                          else f"previous {e.previous}%" if e.previous is not None else "")
                shown.append({"symbol": None, "date": str(e.date), "kind": "rates", "title": title, "detail": detail, "mine": True, "sessions": None})
        shown.sort(key=lambda e: (e["date"], e["symbol"] or ""))
    except Exception as exc:  # noqa: BLE001
        log.warning("rate dates: %s", exc)
    return {"today": date.today().isoformat(), "events": shown, "names": {r["symbol"]: names.get(r["symbol"]) for r in shown}}


# ------------------------------------------------------------------ key stats and the quote card
_INFO: dict[str, tuple[float, dict[str, Any]]] = {}


def _company_info(symbol: str) -> dict[str, Any] | None:
    """The CSE's company summary for any listed stock (one request, cached 5 min); the stored copy if the CSE is unreachable."""
    hit = _INFO.get(symbol)
    if hit and time.monotonic() - hit[0] < 300:
        return hit[1]
    try:
        si = (client().company_info(symbol).get("reqSymbolInfo")) or None
        if si:
            _INFO[symbol] = (time.monotonic(), si)
            return si
    except Exception as exc:  # noqa: BLE001
        log.warning("company info %s: %s", symbol, exc)
    with SessionLocal() as s:
        sec = s.get(Security, symbol)
        return sec.info if sec else None


def key_stats(info: dict[str, Any] | None, meta: dict[str, Any] | None, price: float | None) -> dict[str, Any]:
    i, m = info or {}, meta or {}

    def pos(lo: float | None, hi: float | None) -> float | None:
        return round(100 * (price - lo) / (hi - lo), 0) if price and lo is not None and hi and hi > lo else None
    hi12, lo12 = i.get("p12HiPrice"), i.get("p12LowPrice")
    return {"price": price, "prev_close": i.get("previousClose"), "day_low": i.get("lowTrade"), "day_high": i.get("hiTrade"),
            "hi_52w": hi12, "lo_52w": lo12, "pos_52w": pos(lo12, hi12), "pct_from_high": round(100 * (price / hi12 - 1), 1) if price and hi12 else None,
            "hi_ytd": i.get("ytdHiPrice"), "lo_ytd": i.get("ytdLowPrice"), "hi_all": i.get("allHiPrice"), "lo_all": i.get("allLowPrice"),
            "volume_ytd": i.get("ytdShareVolume"), "volume_12m": i.get("p12ShareVolume"), "turnover_ytd": i.get("ytdTurnover"),
            "market_cap": i.get("marketCap") or m.get("market_cap"), "market_cap_pct": i.get("marketCapPercentage"),
            "foreign_pct": i.get("foreignPercentage"), "shares_issued": i.get("quantityIssued"), "par": i.get("parValue"),
            "sector": m.get("sector"), "industry": m.get("industry"), "isin": i.get("isin")}


@router.get("/api/stocks/{symbol}/stats")
def stats(symbol: str, price: float | None = None, _: User = Depends(current_user)) -> dict[str, Any]:
    with SessionLocal() as s:
        meta = s.get(ListedMeta, symbol)
        m = {"sector": meta.sector, "industry": meta.industry, "market_cap": meta.market_cap} if meta else {}
    return key_stats(_company_info(symbol), m, price)


@router.get("/api/quote/{symbol}")
def quote_card(symbol: str, u: User = Depends(current_user)) -> dict[str, Any]:
    """Any listed stock, tracked or not: today's quote, key stats, sector, and where it sits for this account."""
    row = next((r for r in _listed() if r["symbol"] == symbol), None)
    if row is None:
        raise HTTPException(404, "Not a listed security")
    with SessionLocal() as s:
        meta = s.get(ListedMeta, symbol)
        m = {"sector": meta.sector, "industry": meta.industry, "market_cap": meta.market_cap} if meta else {}
        lists = accounts.symbol_lists(s, u.uid).get(symbol, [])
        held = symbol in set(accounts.held_symbols(s, u.uid))
        tracked = s.get(Security, symbol) is not None
    return {"quote": row, "stats": key_stats(_company_info(symbol), m, row.get("price")), "lists": lists, "held": held, "tracked": tracked}


@router.get("/api/listed")
def listed_symbols(_: User = Depends(current_user)) -> list[dict[str, str]]:
    """Symbol and name of every listed stock (for the command line to open any of them)."""
    return [{"symbol": r["symbol"], "name": r["name"]} for r in _listed()]


# ------------------------------------------------------------------ compare (the chart's % comparison lines)
INDEX_SERIES = {"^ASPI": "ASPI", "^SPX": "S&P 500", "^NDX": "Nasdaq-100", "^NIFTY": "Nifty 50", "^GOLD": "Gold", "^BRENT": "Brent crude"}
_TV_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
MAX_COMPARE = 4


def _compare_points(s, sym: str) -> tuple[str, list[dict[str, Any]]] | None:
    """(label, daily closes) for a compare id: an index (^ASPI, ^SPX...), a CSE stock (adjusted closes), a world stock
    (EXCHANGE:TICKER) or any other CSE-listed stock (TradingView, cached an hour)."""
    from . import engine as eng
    from .db import GlobalPrice, GlobalStock, MacroDaily, MarketDaily
    if sym == "^ASPI":
        rows = s.execute(select(MarketDaily.date, MarketDaily.aspi).where(MarketDaily.aspi.is_not(None)).order_by(MarketDaily.date)).all()
        return "ASPI", [{"time": str(d), "value": v} for d, v in rows]
    if sym.startswith("^"):                               # any index, currency or commodity (instruments.py)
        from . import instruments
        code = instruments.code_of(sym)
        if code:
            pts = instruments.closes(s, code)
            if pts or sym not in INDEX_SERIES:
                return INDEX_SERIES.get(sym, code), [{"time": t, "value": v} for t, v in pts]
    if sym in INDEX_SERIES:
        rows = s.execute(select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == sym[1:].lower()).order_by(MacroDaily.date)).all()
        return INDEX_SERIES[sym], [{"time": str(d), "value": v} for d, v in rows]
    if ":" in sym:
        g = s.get(GlobalStock, sym)
        rows = s.execute(select(GlobalPrice.date, GlobalPrice.close).where(GlobalPrice.symbol == sym).order_by(GlobalPrice.date)).all()
        return (g.name if g else sym), [{"time": str(d), "value": v} for d, v in rows]
    sec = s.get(Security, sym)
    if sec is not None:
        adj, _ = eng.load_adjusted(s, sym)
        if not adj.empty:
            return sym.split(".")[0], [{"time": str(ts.date()), "value": round(float(c), 4)} for ts, c in adj["close"].items()]
    hit = _TV_CACHE.get(sym)
    if hit is None or time.monotonic() - hit[0] > 3600:
        from . import tv_client
        bars = tv_client.fetch_bars(sym, "1D", 1500)
        hit = (time.monotonic(), [{"time": str(b["ts"].date()), "value": float(b["close"])} for b in bars])
        _TV_CACHE[sym] = hit
    return (sym.split(".")[0], hit[1]) if hit[1] else None


@router.get("/api/compare")
def compare(symbols: str = Query(..., max_length=300), _: User = Depends(current_user)) -> dict[str, Any]:
    """Daily closes for up to four series, to draw as % change lines beside a stock's chart."""
    want = [x.strip() for x in symbols.split(",") if x.strip()][:MAX_COMPARE]
    out: dict[str, Any] = {}
    with SessionLocal() as s:
        for sym in want:
            try:
                got = _compare_points(s, sym)
            except Exception as exc:  # noqa: BLE001
                log.warning("compare %s: %s", sym, exc)
                got = None
            out[sym] = {"label": got[0], "points": got[1]} if got and got[1] else {"label": sym, "points": [], "error": "no data"}
    return {"series": out}


@router.get("/api/compare/options")
def compare_options(u: User = Depends(current_user)) -> dict[str, Any]:
    """What can be compared: the indices, this account's CSE stocks and the world stocks."""
    from .db import GlobalStock, MacroDaily
    with SessionLocal() as s:
        mine = sorted(accounts.user_symbols(s, u.uid))
        names = {x.symbol: x.name for x in s.scalars(select(Security).where(Security.symbol.in_(mine or {""})))}
        have = set(s.scalars(select(MacroDaily.code).distinct()))
        world = s.scalars(select(GlobalStock).order_by(GlobalStock.group, GlobalStock.symbol)).all()
        from . import instruments
        return {"indices": [{"id": k, "label": v} for k, v in INDEX_SERIES.items() if k == "^ASPI" or k[1:].lower() in have],
                "instruments": [{"id": instruments.symbol_of(c), "label": c, "name": r["name"], "cls": r["cls"]} for c, r in instruments.REGISTRY.items()],
                "cse": [{"id": x, "label": x.split(".")[0], "name": names.get(x, x)} for x in mine],
                "world": [{"id": g.symbol, "label": g.symbol.split(":")[1], "name": g.name} for g in world]}
