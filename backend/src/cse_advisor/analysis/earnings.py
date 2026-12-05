"""The earnings card: a company's last four quarters, TTM and "forward" TTM EPS, growth, P/E and values at several P/Es,
plus the earnings signal (results grade, valuation, price reaction). Display and alerts only: no engine reads it.

The card follows the method in the analysts' posts the user shared (@DANUKALIVE, ASHO and SMOT, 10 Nov 2026):
- TTM EPS = the last four quarters' EPS added up
- forward TTM = TTM - the oldest quarter + the latest one again ("expecting the same results next quarter")
- P/E = price / TTM EPS; value at a P/E = forward TTM x that P/E; increase = value / price - 1
The two growth figures are the app's own, defined in the text: the analysts' "YoY" matches neither of them.
"""
from __future__ import annotations

import statistics
import threading
import time
from collections import Counter
from datetime import date, datetime, time as dtime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import Announcement, EarningsCompany, EarningsQuarter, FinancialReport, ListedMeta, MarketClose, MarketDaily, PriceDaily
from .eps_reader import q_back

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
MARKET_CLOSE = dtime(14, 30)
CSE_CURRENCY = "LKR"      # every CSE company's figures (TradingView lists all 295 in LKR; statements are read as Rs/LKR)
GRADES = ("STRONG BEAT", "TURNAROUND", "BEAT", "IN LINE", "MISS", "LOSS")
_lock = threading.Lock()
_peers: dict[str, Any] = {"at": 0.0, "key": None, "data": None}


def cfg() -> dict[str, Any]:
    return settings().get("earnings") or {}


# ---------------------------------------------------------------- labels
def fy_end_month(s: Session, symbol: str) -> tuple[int, bool]:
    """The company's financial-year end month, from its annual reports' dates (True = found, False = assumed March)."""
    months = [r.period_date.month for r in s.scalars(select(FinancialReport).where(FinancialReport.symbol == symbol, FinancialReport.kind == "annual",
                                                                                     FinancialReport.period_date.is_not(None)))
              if r.period_date.month in (3, 6, 9, 12)]
    if months:
        return Counter(months).most_common(1)[0][0], True
    return 3, False


def quarter_label(p: date, fy_month: int = 3) -> dict[str, str]:
    start = MONTHS[(p.month - 3) % 12]
    fq = ((p.month - fy_month - 1) % 12) // 3 + 1
    y_end = p.year if p.month <= fy_month else p.year + 1
    fy = f"FY{y_end}" if fy_month == 12 else f"FY{(y_end - 1) % 100:02d}/{y_end % 100:02d}"
    return {"label": f"{start}-{MONTHS[p.month - 1]} {p.year % 100:02d}", "fiscal": f"Q{fq} {fy}"}


# ---------------------------------------------------------------- maths
def growth(now: float | None, before: float | None) -> float | None:
    """Change from `before` to `now`, measured against the size of `before` (so a smaller loss is growth)."""
    if now is None or before is None or abs(before) < 1e-9:
        return None
    return (now - before) / abs(before)


def pct_text(g: float | None) -> str:
    """A growth figure for text: a change from a very small base is said in words, not as +8,000%."""
    if g is None:
        return "n/a"
    if abs(g) >= 10:
        return ("up" if g > 0 else "down") + " from a very small base"
    return f"{g:+.0%}"


def card(eps_by_q: dict[date, float], latest: date, price: float | None) -> dict[str, Any]:
    """The analyst card from four consecutive quarters ending at `latest`."""
    four = [q_back(latest, i) for i in (3, 2, 1, 0)]
    missing = [str(q) for q in four if eps_by_q.get(q) is None]
    if missing:
        return {"complete": False, "reason": "missing quarter " + ", ".join(missing)}
    vals = [eps_by_q[q] for q in four]
    ttm = sum(vals)
    fwd = ttm - vals[0] + vals[3]
    prev8 = [eps_by_q.get(q_back(latest, i)) for i in (7, 6, 5, 4)]
    ttm_prev = sum(prev8) if None not in prev8 else None
    out: dict[str, Any] = {"complete": True, "periods": [str(q) for q in four], "eps": vals, "ttm": ttm, "fwd_ttm": fwd, "ttm_prev": ttm_prev,
                           "qoq": growth(vals[3], vals[2]), "yoy_q": growth(vals[3], eps_by_q.get(q_back(latest, 4))),
                           "yoy_ttm": growth(ttm, ttm_prev), "year_ago": eps_by_q.get(q_back(latest, 4)), "previous": vals[2]}
    out["pe"] = price / ttm if price and ttm > 0 else None
    out["fwd_pe"] = price / fwd if price and fwd > 0 else None
    return out


def value_grid(fwd: float, price: float, pe: float | None, extra: list[tuple[str, float]]) -> list[dict[str, Any]]:
    """Values at the current P/E, the next two whole P/Es above it (the analysts' steps), then the sector and market P/E."""
    rows: list[tuple[str, float]] = []
    if pe:
        rows.append(("Current P/E", pe))
        if pe < 10:                                   # the analysts' steps: the next two whole P/Es
            k = int(pe) + 1
            rows += [("P/E", float(k)), ("P/E", float(k + 1))]
        else:                                         # above 10, the next two multiples of 5
            k = (int(pe) // 5 + 1) * 5
            rows += [("P/E", float(k)), ("P/E", float(k + 5))]
    for label, v in extra:
        if v and v > 0 and all(abs(v - x) > 0.005 for _, x in rows):
            rows.append((label, v))
    if fwd <= 0:
        return []
    return [{"label": label, "per": round(v, 4), "value": round(fwd * v, 2), "increase": round(fwd * v / price - 1, 4)} for label, v in rows]


# ---------------------------------------------------------------- prices
def latest_price(s: Session, symbol: str) -> dict[str, Any] | None:
    row = s.scalar(select(MarketClose).where(MarketClose.symbol == symbol).order_by(MarketClose.date.desc()))
    pd_ = s.scalar(select(PriceDaily).where(PriceDaily.symbol == symbol).order_by(PriceDaily.date.desc()))
    best = max([x for x in ((row.date, row.close, "close") if row else None, (pd_.date, pd_.close, "close") if pd_ else None) if x],
               default=None, key=lambda x: x[0])
    return {"price": best[1], "as_of": str(best[0]), "source": best[2]} if best else None


def reaction(s: Session, symbol: str, released: datetime | None, price_now: float | None = None) -> dict[str, Any] | None:
    """Price change since the results went up. The base is the last close the market had before it could react: the
    release day's own close when the statement came after 14:30, the previous session's close otherwise."""
    if released is None:
        return None
    from ..earnings_data import closes
    df = closes(s, symbol)
    if df.empty:
        return None
    day = released.date()
    cut = day if released.time() >= MARKET_CLOSE else day - timedelta(days=1)
    import pandas as pd
    before = df[df.index <= pd.Timestamp(cut)]
    after = df[df.index > pd.Timestamp(cut)]
    if before.empty:
        return None
    base = float(before["close"].iloc[-1])
    if after.empty and not price_now:                 # no session since the results: nothing to measure yet
        return {"base": base, "base_date": str(before.index[-1].date()), "now": None, "change": None, "sessions": 0, "volume_ratio": None,
                "waiting": True}
    now = price_now or float(after["close"].iloc[-1])
    vol20 = before["volume"].tail(20).mean() if len(before) >= 5 else None
    vol_after = after["volume"].mean() if not after.empty else None
    return {"base": base, "base_date": str(before.index[-1].date()), "now": now, "change": now / base - 1 if base else None,
            "sessions": int(len(after)), "volume_ratio": (vol_after / vol20) if vol20 and vol_after is not None else None}


# ---------------------------------------------------------------- the market around it
def market_peers(s: Session, max_age: float = 1800) -> dict[str, Any]:
    """Every company's TTM P/E (latest four consecutive checked quarters, latest close), the sector medians and the
    market median. Cached for 30 minutes."""
    key = (s.scalar(select(func.max(EarningsQuarter.updated_at))), s.scalar(select(func.max(MarketClose.date))))
    with _lock:
        if _peers["data"] is not None and _peers["key"] == key and time.time() - _peers["at"] < max_age:
            return _peers["data"]
    eps: dict[str, dict[date, float]] = {}
    for sym, p, e in s.execute(select(EarningsQuarter.symbol, EarningsQuarter.period_end, EarningsQuarter.eps)
                               .where(EarningsQuarter.eps.is_not(None), EarningsQuarter.status == "verified")):
        eps.setdefault(sym, {})[p] = e
    last = dict(s.execute(select(MarketClose.symbol, func.max(MarketClose.date)).group_by(MarketClose.symbol)).all())
    px = {sym: c for sym, d, c in s.execute(select(MarketClose.symbol, MarketClose.date, MarketClose.close)) if last.get(sym) == d}
    sectors = {m.symbol: m.sector for m in s.scalars(select(ListedMeta))}
    pes: dict[str, float] = {}
    for sym, h in eps.items():
        latest = max(h)
        c = card(h, latest, px.get(sym))
        if c["complete"] and c["pe"] and 0 < c["pe"] < 200:
            pes[sym] = c["pe"]
    by_sector: dict[str, list[float]] = {}
    for sym, pe in pes.items():
        by_sector.setdefault(sectors.get(sym) or "Other", []).append(pe)
    data = {"pe": pes, "sector_of": sectors,
            "sector": {k: {"median": statistics.median(v), "n": len(v)} for k, v in by_sector.items()},
            "market_median": statistics.median(pes.values()) if pes else None, "n": len(pes)}
    with _lock:
        _peers.update(at=time.time(), key=key, data=data)
    return data


def market_pe(s: Session) -> float | None:
    m = s.scalar(select(MarketDaily).where(MarketDaily.per.is_not(None)).order_by(MarketDaily.date.desc()))
    return m.per if m else None


def market_pbv(s: Session) -> float | None:
    m = s.scalar(select(MarketDaily).where(MarketDaily.pbv.is_not(None)).order_by(MarketDaily.date.desc()))
    return m.pbv if m else None


# ---------------------------------------------------------------- what the share is worth at several multiples (4 Dec 2026)
def values_at(c: dict[str, Any], price: float | None, extra: list[tuple[str, float]], latest_row: EarningsQuarter,
              nav: dict[str, Any] | None, mkt_pbv: float | None, name: str) -> dict[str, Any]:
    """The card's value table and, when it can't be on the forward EPS, what it uses instead and why:
    - forward 12 months' EPS (the analysts' method) when it is a profit;
    - the last 12 months' EPS when only the forward figure is a loss (the latest quarter lost money and the forward
      figure assumes it repeats);
    - multiples of book value (net assets per share) when the last 12 months are a loss too: a P/E means nothing then;
    - nothing, with the reason, when four quarters in a row aren't there yet or there's no price."""
    out: dict[str, Any] = {"grid": [], "grid_basis": None, "grid_note": None, "book_grid": []}
    if not c.get("complete"):
        out["grid_note"] = (f"Values need four quarters of EPS in a row, and these are missing: {c.get('reason', '').replace('missing quarter ', '')}. "
                            "They fill in when TradingView or the statements have them; you can also type a quarter's EPS in from its statement.")
        return out
    if not price:
        out["grid_note"] = "There is no share price for this company yet, so no values can be worked out."
        return out
    fwd, ttm = c["fwd_ttm"], c["ttm"]
    if fwd > 0:
        out.update(grid=value_grid(fwd, price, c.get("pe"), extra), grid_basis="forward")
        return out
    if ttm > 0:
        out.update(grid=value_grid(ttm, price, c.get("pe"), extra), grid_basis="ttm",
                   grid_note=(f"The forward 12 months' EPS is a loss ({fwd:,.4f}): it assumes the next quarter repeats the latest one, which lost "
                              f"money ({latest_row.eps:,.4f}). So the values below use the last 12 months' EPS ({ttm:,.4f}) instead."))
        return out
    note = (f"{name} made a loss over the last 12 months (EPS {ttm:,.4f}), so a P/E means nothing and there are no values at a P/E.")
    if nav and nav.get("value") and nav["value"] > 0:
        b = nav["value"]
        rows = [("Current P/BV", price / b), ("Book value", 1.0)]
        if mkt_pbv:
            rows.append(("CSE market P/BV", float(mkt_pbv)))
        seen: list[float] = []
        grid = []
        for label, m in rows:
            if any(abs(m - x) < 0.005 for x in seen):
                continue
            seen.append(m)
            grid.append({"label": label, "per": round(m, 4), "value": round(b * m, 2), "increase": round(b * m / price - 1, 4)})
        out.update(book_grid=grid, grid_basis="book",
                   grid_note=note + f" Instead: what the share would be worth at multiples of its book value (net assets {b:,.4f} per share, as at {nav['period_end']}).")
    else:
        out["grid_note"] = note + " There is no book value (net assets per share) to value it on either."
    return out


def pe_history(s: Session, symbol: str, usable: dict[date, float], latest: date, fy_m: int, price_now: float | None,
               n: int = 16) -> dict[str, Any]:
    """The P/E at each quarter-end: the close on that date (TradingView's adjusted history, the same basis as the EPS)
    divided by the 12 months of EPS ending that quarter. A loss-making 12 months has no P/E (a gap, marked)."""
    import pandas as pd

    from ..earnings_data import closes
    df = closes(s, symbol)
    pts: list[dict[str, Any]] = []
    for i in range(n - 1, -1, -1):
        q = q_back(latest, i)
        four = [usable.get(q_back(q, k)) for k in range(4)]
        if None in four:
            continue
        ttm = sum(four)
        px = None
        if not df.empty:
            ser = df["close"][df.index <= pd.Timestamp(q)]
            if len(ser) and (q - ser.index[-1].date()).days <= 20:
                px = float(ser.iloc[-1])
        pe = px / ttm if px and ttm > 0 else None
        pts.append({"period": str(q), "label": quarter_label(q, fy_m)["label"], "ttm": round(ttm, 4), "price": px,
                    "pe": round(pe, 2) if pe is not None and pe < 1000 else None, "loss": ttm <= 0})
    good = [p["pe"] for p in pts if p["pe"] is not None and p["pe"] < 200]
    now = None
    if pts and price_now and pts[-1]["ttm"] > 0:
        now = round(price_now / pts[-1]["ttm"], 2)
    return {"points": pts, "median": round(statistics.median(good), 2) if len(good) >= 3 else None, "now": now,
            "basis": "price at each quarter-end ÷ the 12 months of EPS to that quarter"}


# ---------------------------------------------------------------- the signal
GRADE_POINTS = {"STRONG BEAT": 50, "TURNAROUND": 40, "BEAT": 35, "IN LINE": 20, "MISS": 5, "LOSS": 0}
VALUATION_POINTS = {"CHEAP": 30, "FAIR": 15, "RICH": 0}
REACTION_POINTS = {"NOT YET PRICED": 20, "MOVING": 10, "ALREADY MOVED": 0}


def rank_points(grade: str | None, valuation: str | None, reaction: str | None) -> int | None:
    """0-100 for sorting results: grade (up to 50) + valuation (up to 30; unknown 5) + reaction (up to 20; unknown 10)."""
    if grade not in GRADE_POINTS:
        return None
    return GRADE_POINTS[grade] + VALUATION_POINTS.get(valuation or "", 5) + REACTION_POINTS.get(reaction or "", 10)


def signal(c: dict[str, Any], latest_status: str, val: dict[str, Any], react: dict[str, Any] | None,
           revenue_yoy: float | None = None) -> dict[str, Any]:
    g = cfg().get("grade") or {}
    v = cfg().get("valuation") or {}
    rc = cfg().get("reaction") or {}
    notes: list[str] = []
    out: dict[str, Any] = {"gradable": False, "grade": None, "valuation": None, "reaction": None, "rank": None, "label": None, "notes": notes}
    if not c.get("complete"):
        out["why"] = f"not enough quarters ({c.get('reason')})"
        return out
    if latest_status != "verified":
        out["why"] = "the latest EPS has not been confirmed against the statement's columns: check it before relying on it"
        return out
    eps, ya, prev = c["eps"][3], c.get("year_ago"), c["eps"][2]
    if ya is None:
        out["why"] = "no figure for the same quarter last year"
        return out
    yoy = c["yoy_q"]
    if eps < 0:
        grade, why = "LOSS", f"a loss of {eps:,.4f} per share" + (f" (a year ago {ya:,.4f})" if ya is not None else "")
    elif ya <= 0:
        grade, why = "TURNAROUND", f"a profit of {eps:,.4f} after {ya:,.4f} in the same quarter last year"
    elif yoy is not None and yoy >= g.get("strong_yoy", 0.30) and eps >= prev and (c["ttm_prev"] is None or c["ttm"] > c["ttm_prev"]):
        grade, why = "STRONG BEAT", f"EPS {eps:,.4f} vs {ya:,.4f} a year ago ({pct_text(yoy)}), not below last quarter, TTM growing"
    elif yoy is not None and yoy >= g.get("beat_yoy", 0.10):
        grade = "BEAT"
        why = f"EPS {eps:,.4f} vs {ya:,.4f} a year ago ({pct_text(yoy)})"
        if yoy >= g.get("strong_yoy", 0.30):
            why += "; not STRONG: " + ("down on last quarter" if eps < prev else "TTM not growing")
    elif yoy is not None and yoy > g.get("miss_yoy", -0.10):
        grade, why = "IN LINE", f"EPS {eps:,.4f} vs {ya:,.4f} a year ago ({pct_text(yoy)})"
    else:
        grade, why = "MISS", f"EPS {eps:,.4f} vs {ya:,.4f} a year ago ({pct_text(yoy)})" if yoy is not None else "EPS fell"
    if revenue_yoy is not None and yoy is not None and yoy > 0.3 and revenue_yoy < 0.1 and yoy - revenue_yoy > 0.5:
        notes.append(f"profit grew much faster than revenue ({revenue_yoy:+.0%}): check for one-off gains in the statement")
    out.update(gradable=True, grade=grade, grade_why=why)
    # valuation
    fpe, ref, ref_label = c.get("fwd_pe"), val.get("ref_pe"), val.get("ref_label")
    if fpe is None:
        out["valuation"], out["valuation_why"] = "N/A", "no P/E: the forward TTM is not a profit"
    elif not ref:
        out["valuation"], out["valuation_why"] = "N/A", "no peer P/E to compare with"
    else:
        ratio = fpe / ref
        out["valuation"] = "CHEAP" if ratio < v.get("cheap", 0.7) else "RICH" if ratio > v.get("rich", 1.3) else "FAIR"
        out["valuation_why"] = f"forward P/E {fpe:.4f} vs {ref_label} {ref:.4f} ({ratio:.2f}x)"
    # reaction
    if react and react.get("change") is not None:
        ch = react["change"]
        out["reaction"] = "NOT YET PRICED" if ch < rc.get("not_priced", 0.05) else "ALREADY MOVED" if ch >= rc.get("moved", 0.15) else "MOVING"
        out["reaction_why"] = (f"{ch:+.1%} since the close of {react['base_date']}" + (f" over {react['sessions']} session(s)" if react["sessions"] else
                               " (no session since)") + (f", volume {react['volume_ratio']:.1f}x its 20-day average" if react.get("volume_ratio") else ""))
    out["rank"] = rank_points(grade, out["valuation"], out["reaction"])
    out["label"] = " · ".join(x for x in (grade, out["valuation"] if out["valuation"] != "N/A" else None, out["reaction"]) if x)
    return out


# ---------------------------------------------------------------- the whole card
def _dividends_12m(s: Session, symbol: str, today: date) -> float | None:
    """Cash dividends per share with an ex-date in the last 12 months (up to today: an announced dividend is not yet earned).
    The same dividend is sometimes announced twice (DIAL, Mar 2026): one per (ex-date, amount)."""
    seen: set[tuple[date, float]] = set()
    from ..dividends import cash_dividends
    for d in cash_dividends(s, symbol, since=today - timedelta(days=370)):
        if today - timedelta(days=365) < d["xd"] <= today:
            seen.add((d["xd"], round(float(d["dps"]), 4)))
    for a in s.scalars(select(Announcement).where(Announcement.symbol == symbol, Announcement.event.is_not(None))):
        ev = a.event or {}
        if ev.get("kind") != "cash_dividend" or not ev.get("dps") or not ev.get("xd"):
            continue
        try:
            xd = date.fromisoformat(str(ev["xd"])[:10])
        except ValueError:
            continue
        if today - timedelta(days=365) < xd <= today:
            seen.add((xd, round(float(ev["dps"]), 4)))
    return sum(d for _, d in seen) if seen else None


def _seasonality(eps: dict[date, float], latest: date) -> dict[str, Any] | None:
    """Is this quarter usually a peak? Each past year's same quarter against the average of the quarters either side of
    it (that cancels steady growth), median over the years with all three in profit."""
    ratios = []
    for k in range(1, 9):
        q = q_back(latest, 4 * k)
        a, b, c = eps.get(q_back(q, 1)), eps.get(q), eps.get(q_back(q, -1))
        if None in (a, b, c) or min(a, b, c) <= 0:
            continue
        ratios.append(b / ((a + c) / 2))
    if len(ratios) < 3:
        return None
    med = statistics.median(ratios)
    out: dict[str, Any] = {"ratio": med, "years": len(ratios)}
    if med > 1.25:
        out["warning"] = (f"this quarter is usually a strong one (median {med:.1f}x the quarters either side, {len(ratios)} years): "
                          "assuming the next quarter repeats it may overstate the forward TTM")
    elif med < 0.8:
        out["note"] = f"this quarter is usually a weak one (median {med:.1f}x the quarters either side, {len(ratios)} years)"
    return out


def snapshot(s: Session, symbol: str, price: float | None = None, extra_pes: list[float] | None = None) -> dict[str, Any]:
    from ..earnings_data import report_url
    rows = list(s.scalars(select(EarningsQuarter).where(EarningsQuarter.symbol == symbol).order_by(EarningsQuarter.period_end)))
    comp = s.get(EarningsCompany, symbol)
    meta = s.get(ListedMeta, symbol)
    name = (comp.name if comp else None) or (meta.name if meta else None) or symbol
    base: dict[str, Any] = {"symbol": symbol, "name": name, "sector": meta.sector if meta else None, "available": False}
    rows = [r for r in rows if r.eps is not None]
    if not rows:
        return {**base, "reason": "no quarterly EPS for this company yet (TradingView has none, and no statement has been read)"}
    fy_m, fy_found = fy_end_month(s, symbol)
    latest_row = rows[-1]
    latest = latest_row.period_end
    usable = {r.period_end: r.eps for r in rows if r.status == "verified" or r.period_end == latest}
    px = {"price": price, "as_of": "live", "source": "live"} if price else latest_price(s, symbol)
    cmp_ = px["price"] if px else None
    c = card(usable, latest, cmp_)
    reports = {r.id: r for r in s.scalars(select(FinancialReport).where(FinancialReport.symbol == symbol, FinancialReport.kind == "quarterly"))}

    def qrow(r: EarningsQuarter) -> dict[str, Any]:
        rep = reports.get(r.report_id) if r.report_id else None
        return {"period": str(r.period_end), **quarter_label(r.period_end, fy_m), "eps": r.eps, "source": r.source, "status": r.status,
                "check": r.check, "released_at": r.released_at.isoformat(sep=" ", timespec="minutes") if r.released_at else None,
                "url": report_url(rep) if rep else (r.detail or {}).get("url"), "net_income": r.net_income, "revenue": r.revenue,
                "yoy": growth(r.eps, usable.get(q_back(r.period_end, 4)))}
    out = {**base, "available": True, "currency": CSE_CURRENCY, "fy_end_month": fy_m, "fy_assumed": not fy_found, "price": px,
           "latest": qrow(latest_row), "quarters": [qrow(r) for r in rows[-12:]], "card": c}
    if c.get("complete"):
        out["card_quarters"] = [qrow(next(r for r in rows if r.period_end == date.fromisoformat(p))) for p in c["periods"]]
    # valuation references
    peers = market_peers(s)
    sec = (meta.sector if meta else None)
    sp = peers["sector"].get(sec or "Other")
    min_peers = int((cfg().get("valuation") or {}).get("min_sector_peers", 5))
    mpe = market_pe(s)
    if sp and sp["n"] >= min_peers:
        val = {"ref_pe": sp["median"], "ref_label": f"the {sec} sector median ({sp['n']} companies)"}
    else:
        val = {"ref_pe": peers["market_median"], "ref_label": f"the market median ({peers['n']} companies)"}
    out["peers"] = {"sector": sec, "sector_median": sp["median"] if sp else None, "sector_n": sp["n"] if sp else 0,
                    "market_median": peers["market_median"], "market_pe": mpe, **val}
    extra = [("Sector median P/E", sp["median"]) if sp and sp["n"] >= min_peers else None, ("Market P/E", mpe)]
    extra = [x for x in extra if x and x[1]] + [("Your P/E", float(x)) for x in (extra_pes or []) if x and x > 0]
    from ..earnings_data import latest_nav
    nav = latest_nav(s, symbol)
    out.update(values_at(c, cmp_, extra, latest_row, nav, market_pbv(s), name))
    out["pe_history"] = pe_history(s, symbol, usable, latest, fy_m, cmp_)
    # extras
    ya_row = next((r for r in rows if r.period_end == q_back(latest, 4)), None)
    rev_yoy = growth(latest_row.revenue, ya_row.revenue if ya_row else None) if latest_row.revenue and ya_row and ya_row.revenue and ya_row.revenue > 0 else None
    margin = latest_row.net_income / latest_row.revenue if latest_row.net_income is not None and latest_row.revenue else None
    margin_ya = ya_row.net_income / ya_row.revenue if ya_row and ya_row.net_income is not None and ya_row.revenue else None
    from ..quant import rates
    try:
        rate = rates.rate_info(s)
    except Exception:
        rate = None
    ups = [usable.get(q_back(latest, i)) is not None and usable.get(q_back(latest, i + 4)) is not None and usable[q_back(latest, i)] > usable[q_back(latest, i + 4)]
           for i in range(8)]
    have = sum(1 for i in range(8) if usable.get(q_back(latest, i)) is not None and usable.get(q_back(latest, i + 4)) is not None)
    dps = _dividends_12m(s, symbol, date.today())
    out["extras"] = {
        "nav": ({"value": nav["value"], "as_of": str(nav["period_end"]), "source": nav["source"]} if nav else None),
        "pbv": (cmp_ / nav["value"]) if nav and nav["value"] and nav["value"] > 0 and cmp_ else None,
        "revenue_yoy": rev_yoy, "margin": margin, "margin_year_ago": margin_ya,
        "earnings_yield": (c["ttm"] / cmp_) if c.get("complete") and cmp_ else None,
        "tbill_pct": rate["rate_pct"] if rate else None,
        "peg": (c["pe"] / (c["yoy_ttm"] * 100)) if c.get("pe") and c.get("yoy_ttm") and c["yoy_ttm"] > 0 else None,
        "consistency": {"up": sum(ups), "of": have},
        "seasonality": _seasonality(usable, latest),
        "dividend_12m": dps, "dividend_yield": (dps / cmp_) if dps and cmp_ else None,
    }
    react = reaction(s, symbol, latest_row.released_at, price)
    out["reaction"] = react
    out["signal"] = signal(c, latest_row.status, val, react, rev_yoy)
    out["quality"] = _quality(rows[-8:], latest_row, fy_found)
    # a newer statement that could not be read: say so, with the link, so it can be checked and typed in
    from ..earnings_data import report_period
    newer = sorted(((report_period(r), r) for r in reports.values() if r.eps_status in ("unreadable", "no_eps", "error")),
                   key=lambda x: (x[0] or date.min, x[1].uploaded or datetime.min))
    newer = [(p, r) for p, r in newer if p and p > latest]
    if newer:
        p, r = newer[-1]
        why = {"unreadable": "it is a scanned image", "no_eps": "its EPS line could not be read"}.get(r.eps_status, "it could not be read")
        out["pending_statement"] = {"period": str(p), **quarter_label(p, fy_m), "url": report_url(r),
                                    "released_at": r.uploaded.isoformat(sep=" ", timespec="minutes") if r.uploaded else None, "why": why}
        out["quality"].insert(0, f"The {quarter_label(p, fy_m)['label']} statement is out ({out['pending_statement']['released_at']}) but {why}: "
                                 "the card still shows the quarter before. Type its EPS in to update it")
    out["summary"] = _summary(out)
    return out


def _quality(rows: list[EarningsQuarter], latest: EarningsQuarter, fy_found: bool) -> list[str]:
    out = []
    if latest.source == "pdf":
        how = (latest.check or "").replace("read from the statement, ", "")
        out.append(f"Latest quarter read from the statement{(' (' + how + ')') if how else ''}; TradingView normally confirms it within 1-3 days")
    if latest.status != "verified":
        out.append("The latest EPS is NOT confirmed: open the statement and check it (or type the figure in)")
    for r in rows:
        if r.check and r is not latest and ("TradingView now shows" in r.check or "statement reads" in r.check):
            out.append(f"{r.period_end}: {r.check}")
    if not fy_found:
        out.append("Financial year assumed to end in March (no annual report dates stored)")
    return out


def _summary(o: dict[str, Any]) -> list[str]:
    c, sig, x = o["card"], o["signal"], o["extras"]
    lines = []
    if not c.get("complete"):
        return [f"The card needs four consecutive quarters: {c.get('reason')}."]
    lat = o["latest"]
    if c.get("yoy_q") is not None:
        lines.append(f"{lat['label']} EPS {lat['eps']:,.4f}: {pct_text(c['yoy_q'])} on the same quarter last year"
                     + (f", {pct_text(c['qoq'])} on the quarter before." if c.get("qoq") is not None else "."))
    if c.get("pe"):
        lines.append(f"P/E {c['pe']:.4f} on the last four quarters; {c['fwd_pe']:.4f} if the next quarter repeats this one."
                     if c.get("fwd_pe") else f"P/E {c['pe']:.4f} on the last four quarters.")
    elif c["ttm"] <= 0:
        lines.append("No P/E: the last four quarters add up to a loss.")
    if sig.get("gradable"):
        lines.append(f"Signal: {sig['label']}. " + sig["grade_why"] + ".")
    else:
        lines.append(f"No signal: {sig.get('why')}.")
    if x.get("earnings_yield") and x.get("tbill_pct"):
        ey = x["earnings_yield"] * 100
        lines.append(f"Earnings yield {ey:.1f}% vs the {x['tbill_pct']:.2f}% T-bill rate.")
    if (x.get("seasonality") or {}).get("warning"):
        lines.append("Caution: " + x["seasonality"]["warning"] + ".")
    lines.append("Measurements of the past, not advice; the engines' verdicts do not use this card.")
    return lines


def compact(s: Session, symbol: str) -> dict[str, Any] | None:
    """The few figures the tables and alerts need."""
    try:
        o = snapshot(s, symbol)
    except Exception:
        return None
    if not o.get("available"):
        return None
    c, sig = o["card"], o["signal"]
    return {"currency": CSE_CURRENCY, "period": o["latest"]["period"], "label": o["latest"]["label"], "eps": o["latest"]["eps"], "ttm": c.get("ttm"), "fwd_ttm": c.get("fwd_ttm"),
            "pe": c.get("pe"), "fwd_pe": c.get("fwd_pe"), "yoy_q": c.get("yoy_q"), "qoq": c.get("qoq"), "yoy_ttm": c.get("yoy_ttm"),
            "grade": sig.get("grade"), "valuation": sig.get("valuation"), "reaction": sig.get("reaction"), "signal": sig.get("label"),
            "rank": sig.get("rank"), "released_at": o["latest"]["released_at"], "status": o["latest"]["status"],
            "change_since": (o.get("reaction") or {}).get("change")}


_bulk: dict[str, Any] = {"at": 0.0, "key": None, "data": None}


def bulk(s: Session, max_age: float = 900) -> dict[str, dict[str, Any]]:
    """Every company's card figures and grade / valuation in one pass (no price reaction: that needs each stock's history).
    For the tables: All stocks, candidates, EQS. Cached for 15 minutes."""
    key = (s.scalar(select(func.max(EarningsQuarter.updated_at))), s.scalar(select(func.count()).select_from(EarningsQuarter)),
           s.scalar(select(func.max(MarketClose.date))))
    with _lock:
        if _bulk["data"] is not None and _bulk["key"] == key and time.time() - _bulk["at"] < max_age:
            return _bulk["data"]
    peers = market_peers(s)
    rows: dict[str, list[EarningsQuarter]] = {}
    for q in s.scalars(select(EarningsQuarter).where(EarningsQuarter.eps.is_not(None)).order_by(EarningsQuarter.period_end)):
        rows.setdefault(q.symbol, []).append(q)
    last = dict(s.execute(select(MarketClose.symbol, func.max(MarketClose.date)).group_by(MarketClose.symbol)).all())
    px = {sym: c for sym, d, c in s.execute(select(MarketClose.symbol, MarketClose.date, MarketClose.close)) if last.get(sym) == d}
    min_peers = int((cfg().get("valuation") or {}).get("min_sector_peers", 5))
    out: dict[str, dict[str, Any]] = {}
    for sym, qs in rows.items():
        lat = qs[-1]
        usable = {q.period_end: q.eps for q in qs if q.status == "verified" or q is lat}
        c = card(usable, lat.period_end, px.get(sym))
        sec = peers["sector_of"].get(sym) or "Other"
        sp = peers["sector"].get(sec)
        val = ({"ref_pe": sp["median"], "ref_label": f"the {sec} sector median"} if sp and sp["n"] >= min_peers
               else {"ref_pe": peers["market_median"], "ref_label": "the market median"})
        sig = signal(c, lat.status, val, None)
        out[sym] = {"period": str(lat.period_end), "label": quarter_label(lat.period_end)["label"], "eps": lat.eps, "status": lat.status,
                    "released_at": lat.released_at.isoformat(sep=" ", timespec="minutes") if lat.released_at else None,
                    "ttm": c.get("ttm"), "fwd_ttm": c.get("fwd_ttm"), "pe": c.get("pe"), "fwd_pe": c.get("fwd_pe"),
                    "yoy_q": c.get("yoy_q"), "qoq": c.get("qoq"), "yoy_ttm": c.get("yoy_ttm"),
                    "grade": sig.get("grade"), "valuation": sig.get("valuation"), "reaction": None, "change_since": None,
                    "signal": sig.get("label"), "rank": sig.get("rank")}
    with _lock:
        _bulk.update(at=time.time(), key=key, data=out)
    return out
