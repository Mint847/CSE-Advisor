"""World stocks' quarterly results (GLB): the earnings card, the beat/miss against analysts' estimates, the report
calendar and the results alert.

Figures:
- TradingView's scanner, for every GLB stock, at least every `refresh_hours` and every `watch_every_minutes` around a due
  report: 8 years of quarterly diluted EPS, revenue and profit (the company's reporting currency), the latest quarter's
  reported EPS and revenue against the consensus estimate, the next report date and its estimates.
- Finnhub (with a key, US stocks): the last four quarters' estimate and actual, which fills older quarters' surprise.
- SEC EDGAR (US filers): each quarter's diluted EPS as filed in the 10-Q, shown as "filed with the SEC" when it matches,
  and the 8-K item 2.02 ("results of operations") that is usually the first sign the results are out.

The card's maths are the CSE card's (analysis.earnings: TTM = last four quarters, forward TTM = TTM - oldest + latest,
values at several P/Es). The grade differs: for these stocks the market judges results against the estimate first, so
the grade is the EPS surprise (with revenue and the year-ago quarter); without an estimate it falls back to the CSE grade.
Display and alerts only; nothing here was tested for an edge.
"""
from __future__ import annotations

import logging
import threading
from datetime import date, datetime, time as dtime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import world_sources as ws
from .analysis import earnings as E
from .analysis.eps_reader import q_back
from .config import settings
from .db import GlobalEarnings, GlobalFundamentals, GlobalStock, Preference, SessionLocal

log = logging.getLogger(__name__)
COLOMBO = ZoneInfo("Asia/Colombo")
REFRESH_KEY = "world_earnings_at"
MAX_Q = 32
# local closing time per exchange (a report after it moves the next session)
CLOSE_LOCAL = {"NASDAQ": dtime(16, 0), "NYSE": dtime(16, 0), "AMEX": dtime(16, 0), "NYSEARCA": dtime(16, 0), "KRX": dtime(15, 30),
               "TSE": dtime(15, 30), "TWSE": dtime(13, 30), "HKEX": dtime(16, 0), "NSE": dtime(15, 30), "LSE": dtime(16, 30),
               "XETR": dtime(17, 30), "EURONEXT": dtime(17, 30)}
US = {"NASDAQ", "NYSE", "AMEX", "NYSEARCA"}
REC_LABEL = [(1.5, "Strong buy"), (2.5, "Buy"), (3.5, "Hold"), (4.5, "Sell"), (9, "Strong sell")]
_lock = threading.Lock()


def cfg() -> dict[str, Any]:
    return {"refresh_hours": 12, "watch_every_minutes": 15, "watch_hours_after": 30, "heads_up_hour": 8, "surprise_beat_pct": 1.0,
            "surprise_strong_pct": 5.0, "peer_min_cap": 10e9, **(settings().get("world_earnings") or {})}


def _split(symbol: str) -> tuple[str, str]:
    from .globalstocks import split
    return split(symbol)


def _tz(symbol: str) -> ZoneInfo:
    from .globalstocks import tz_of
    return tz_of(symbol)


def report_time(code: Any) -> str | None:
    """TradingView's earnings_release_time: 1 after the close, -1 before the open, 0 not announced."""
    return "amc" if code == 1 else "bmo" if code == -1 else None


def surprise(actual: float | None, estimate: float | None) -> float | None:
    """% by which the actual beat (+) or missed (-) the estimate, measured against the estimate's size."""
    if actual is None or estimate is None or abs(estimate) < 1e-9:
        return None
    return (actual - estimate) / abs(estimate) * 100


def est_currency(row: dict[str, Any]) -> str | None:
    """TradingView gives a non-US stock's reported-vs-estimate pair in US dollars, its per-share history in the listing's
    own currency. (fundamental_currency_code is the currency of TradingView's single figures, not of the history: SK Hynix
    says USD, and its market cap and estimates are in USD while its quarterly history is in won.)"""
    home = row.get("currency")
    hist = row.get("earnings_per_share_diluted_fq_h") or []
    act = row.get("earnings_per_share_fq")
    if home == "USD" or not hist or hist[0] is None or act is None:
        return home
    h0 = float(hist[0])
    return home if abs(act - h0) <= 0.5 * max(abs(h0), 1e-9) else "USD"


# ---------------------------------------------------------------- storing TradingView's figures
def apply_row(s: Session, symbol: str, row: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """Store one stock's scanner row. Returns {"new": period_end or None, "first": bool}: `new` when a quarter newer than
    any stored before appears, or the latest quarter's reported figure arrives (never on a stock's first load)."""
    now = now or datetime.utcnow()
    have = {q.period_end: q for q in s.scalars(select(GlobalEarnings).where(GlobalEarnings.symbol == symbol))}
    first = not any(q.eps is not None for q in have.values())
    prev_latest = max((p for p, q in have.items() if q.eps is not None), default=None)
    prev_actual = have[prev_latest].eps_actual if prev_latest else None
    gf = s.get(GlobalFundamentals, symbol) or GlobalFundamentals(symbol=symbol)
    gf.tv = {k: v for k, v in row.items() if not k.endswith("_fq_h")}
    nxt = ws.ts_utc(row.get("earnings_release_next_date"))
    gf.next_time = report_time(row.get("earnings_release_next_time"))
    if nxt is not None:
        known = gf.next_time is not None
        gf.next_at = nxt if known else None
        gf.next_date = nxt.replace(tzinfo=ZoneInfo("UTC")).astimezone(_tz(symbol)).date() if known else nxt.date()
    else:
        gf.next_at = gf.next_date = None
    gf.next_eps_est, gf.next_rev_est = row.get("earnings_per_share_forecast_next_fq"), row.get("revenue_forecast_next_fq")
    gf.last_release = ws.ts_utc(row.get("earnings_release_date"))
    gf.updated_at = now
    s.add(gf)
    end_dt = ws.ts_utc(row.get("fiscal_period_end_fq"))
    hist = row.get("earnings_per_share_diluted_fq_h") or []
    if end_dt is None or not hist:
        return {"new": None, "first": first}
    end = end_dt.date()
    rev_h, ni_h = row.get("total_revenue_fq_h") or [], row.get("net_income_fq_h") or []
    at = lambda xs, i: float(xs[i]) if i < len(xs) and xs[i] is not None else None   # noqa: E731
    for i, eps in enumerate(hist[:MAX_Q]):
        p = q_back(end, i)
        q = have.get(p)
        if q is None:
            q = have[p] = GlobalEarnings(symbol=symbol, period_end=p, source="tv")
            s.add(q)
        q.eps = float(eps) if eps is not None else q.eps
        q.revenue = at(rev_h, i) if at(rev_h, i) is not None else q.revenue
        q.net_income = at(ni_h, i) if at(ni_h, i) is not None else q.net_income
        q.updated_at = now
    latest = have[q_back(end, 0)]
    released = gf.last_release
    if row.get("earnings_per_share_fq") is not None and released is not None and released.date() > end:
        latest.eps_actual, latest.eps_estimate = row.get("earnings_per_share_fq"), row.get("earnings_per_share_forecast_fq")
        latest.revenue_actual, latest.revenue_estimate = row.get("revenue_fq"), row.get("revenue_forecast_fq")
        latest.est_currency = est_currency(row)
        latest.reported_at, latest.report_time = released, report_time(row.get("earnings_release_time"))
    elif released is not None and released.date() > end and latest.reported_at is None:
        latest.reported_at, latest.report_time = released, report_time(row.get("earnings_release_time"))
    new = None
    if not first and latest.eps is not None:
        if prev_latest is None or latest.period_end > prev_latest:
            new = latest.period_end
        elif latest.period_end == prev_latest and prev_actual is None and latest.eps_actual is not None:
            new = latest.period_end
    return {"new": new, "first": first}


def refresh(symbols: list[str] | None = None, rows: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Re-read TradingView's figures for these GLB stocks (all by default). Returns the stocks with a new quarter."""
    with SessionLocal() as s:
        names = {g.symbol: g.name for g in s.scalars(select(GlobalStock))}
    syms = [x for x in (symbols or list(names)) if x in names]
    if rows is None:
        rows = ws.tv_scan(syms)
    out: dict[str, Any] = {"updated": 0, "new": []}
    with SessionLocal.begin() as s:
        for sym in syms:
            row = rows.get(sym)
            if not row:
                continue
            r = apply_row(s, sym, row)
            out["updated"] += 1
            if r["new"]:
                out["new"].append({"symbol": sym, "period": str(r["new"])})
        if symbols is None:
            p = s.get(Preference, REFRESH_KEY) or Preference(key=REFRESH_KEY, value=None)
            p.value = datetime.utcnow().isoformat()
            s.add(p)
    for sym in syms:                                    # the extras: never stop the refresh
        try:
            fill_finnhub(sym)
        except Exception as exc:  # noqa: BLE001
            log.info("finnhub %s: %s", sym, exc)
        try:
            confirm_sec(sym)
        except Exception as exc:  # noqa: BLE001
            log.info("sec %s: %s", sym, exc)
    return out


def refreshed_at(s: Session) -> datetime | None:
    p = s.get(Preference, REFRESH_KEY)
    try:
        return datetime.fromisoformat(p.value) if p and p.value else None
    except ValueError:
        return None


# ---------------------------------------------------------------- Finnhub and the SEC (US stocks)
def fill_finnhub(symbol: str, data: list[dict[str, Any]] | None = None) -> int:
    """Older quarters' estimate and actual from Finnhub's last-four-quarters list. Matched by period end (within 20 days)."""
    ex, t = _split(symbol)
    if data is None:
        if ex not in US or not ws.finnhub_enabled():
            return 0
        data = ws.fh_surprises(t)
    n = 0
    with SessionLocal.begin() as s:
        rows = list(s.scalars(select(GlobalEarnings).where(GlobalEarnings.symbol == symbol)))
        for d in data:
            try:
                p = date.fromisoformat(str(d.get("period"))[:10])
            except ValueError:
                continue
            q = min(rows, key=lambda r: abs((r.period_end - p).days), default=None)
            if q is None or abs((q.period_end - p).days) > 20 or d.get("actual") is None:
                continue
            if q.eps_actual is None or q.eps_estimate is None:
                q.eps_actual, q.eps_estimate = d.get("actual"), d.get("estimate")
                q.est_currency = q.est_currency or "USD"
                q.source = "finnhub" if q.source == "tv" and q.eps_actual is not None else q.source
                n += 1
    return n


def _quarter_facts(facts: dict[str, Any], concept: str, unit: str) -> list[dict[str, Any]]:
    """Quarterly (about 90-day) values of one XBRL concept, newest filing first."""
    vals = (((facts.get("facts") or {}).get("us-gaap") or {}).get(concept) or {}).get("units", {}).get(unit) or []
    out = []
    for v in vals:
        try:
            st, en = date.fromisoformat(v["start"]), date.fromisoformat(v["end"])
        except (KeyError, ValueError):
            continue
        if 80 <= (en - st).days <= 100:
            out.append({**v, "_end": en})
    return sorted(out, key=lambda v: v.get("filed", ""), reverse=True)


def confirm_sec(symbol: str, facts: dict[str, Any] | None = None) -> int:
    """Mark each quarter whose diluted EPS the SEC filing shows (to the cent) as filed with the SEC."""
    ex, t = _split(symbol)
    if facts is None:
        if ex not in US or not ws.sec_enabled():
            return 0
        with SessionLocal() as s:
            gf = s.get(GlobalFundamentals, symbol)
            cik = gf.cik if gf and gf.cik else None
        cik = cik or ws.sec_cik(t)
        if not cik:
            return 0
        with SessionLocal.begin() as s:
            gf = s.get(GlobalFundamentals, symbol)
            if gf is not None:
                gf.cik = cik
        facts = ws.sec_facts(cik)
    qs = _quarter_facts(facts, "EarningsPerShareDiluted", "USD/shares")
    n = 0
    with SessionLocal.begin() as s:
        for q in s.scalars(select(GlobalEarnings).where(GlobalEarnings.symbol == symbol, GlobalEarnings.eps.is_not(None))):
            hit = next((v for v in qs if abs((v["_end"] - q.period_end).days) <= 10), None)
            if hit is None:
                continue
            ok = abs(float(hit["val"]) - q.eps) <= max(0.011, 0.01 * abs(q.eps))
            q.sec_eps, q.sec_form = float(hit["val"]), f"{hit.get('form')} {hit.get('fp', '')} FY{hit.get('fy', '')}".strip() + ("" if ok else " (differs)")
            n += ok
    return n


# ---------------------------------------------------------------- the card
def surprise_grade(eps_s: float | None, rev_s: float | None, yoy: float | None) -> str | None:
    c = cfg()
    if eps_s is None:
        return None
    if eps_s >= c["surprise_strong_pct"] and (rev_s is None or rev_s >= 0) and (yoy is None or yoy > 0):
        return "STRONG BEAT"
    if eps_s > c["surprise_beat_pct"]:
        return "BEAT"
    if eps_s < -c["surprise_beat_pct"]:
        return "MISS"
    return "IN LINE"


def reaction(s: Session, symbol: str, released: datetime | None, price_now: float | None = None) -> dict[str, Any] | None:
    """The price change since the results, from the last close before the market could react (exchange time)."""
    if released is None:
        return None
    from .globalstocks import frame
    df = frame(s, symbol)
    if df.empty:
        return None
    local = released.replace(tzinfo=ZoneInfo("UTC")).astimezone(_tz(symbol)).replace(tzinfo=None)
    close = CLOSE_LOCAL.get(_split(symbol)[0], dtime(16, 0))
    cut = local.date() if local.time() >= close else local.date() - timedelta(days=1)
    import pandas as pd
    before, after = df[df.index <= pd.Timestamp(cut)], df[df.index > pd.Timestamp(cut)]
    if before.empty:
        return None
    base = float(before["close"].iloc[-1])
    if after.empty and not price_now:
        return {"base": base, "base_date": str(before.index[-1].date()), "now": None, "change": None, "sessions": 0, "volume_ratio": None, "waiting": True}
    now = price_now or float(after["close"].iloc[-1])
    vol20 = before["volume"].tail(20).mean() if len(before) >= 5 else None
    vol_after = after["volume"].mean() if not after.empty else None
    return {"base": base, "base_date": str(before.index[-1].date()), "now": now, "change": now / base - 1 if base else None,
            "sessions": int(len(after)), "volume_ratio": (vol_after / vol20) if vol20 and vol_after is not None and vol20 > 0 else None}


def colombo(t: datetime | None) -> str | None:
    return t.replace(tzinfo=ZoneInfo("UTC")).astimezone(COLOMBO).strftime("%a %d %b %H:%M") if t else None


def approx_time(symbol: str, d: date | None, when: str | None) -> datetime | None:
    """A US report's usual time when only 'before the open' / 'after the close' is known: 08:00 / 16:05 New York, as UTC."""
    if d is None or when is None:
        return None
    local = dtime(8, 0) if when == "bmo" else dtime(16, 5)
    return datetime.combine(d, local, tzinfo=_tz(symbol)).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


def next_report(symbol: str, gf: GlobalFundamentals | None) -> dict[str, Any] | None:
    if gf is None or gf.next_date is None:
        return None
    at = gf.next_at or approx_time(symbol, gf.next_date, gf.next_time)
    when = {"amc": "after the close", "bmo": "before the open"}.get(gf.next_time or "", "time not announced")
    tv = gf.tv or {}
    return {"date": str(gf.next_date), "time": gf.next_time, "when": when, "at_utc": at.isoformat() + "Z" if at else None,
            "colombo": colombo(at), "eps_est": gf.next_eps_est, "rev_est": gf.next_rev_est,
            "est_currency": "USD",                      # TradingView's estimates are in US dollars
            "days": (gf.next_date - date.today()).days}


def _label(p: date) -> str:
    return E.quarter_label(p, 12)["label"]


def _rec(mark: float | None) -> str | None:
    return None if mark is None else next(lbl for lim, lbl in REC_LABEL if mark < lim)


def snapshot(s: Session, symbol: str, price: float | None = None, extra_pes: list[float] | None = None,
             peers: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """The world earnings card. Same shape as the CSE card where the two overlap."""
    gs = s.get(GlobalStock, symbol)
    gf = s.get(GlobalFundamentals, symbol)
    rows = sorted(s.scalars(select(GlobalEarnings).where(GlobalEarnings.symbol == symbol, GlobalEarnings.eps.is_not(None))),
                  key=lambda r: r.period_end)
    tv = (gf.tv if gf else None) or {}
    if not rows:
        return {"available": False, "symbol": symbol, "name": gs.name if gs else symbol, "next": next_report(symbol, gf),
                "reason": "No quarterly figures yet: TradingView has none for this stock, or they haven't been read (they are read with the nightly world run)."}
    by = {r.period_end: r for r in rows}
    eps = {p: r.eps for p, r in by.items()}
    latest = rows[-1]
    trade_ccy = tv.get("currency") or (gs.currency if gs else None)
    home_ccy = trade_ccy
    if price is None:
        price = tv.get("close")
    c = E.card(eps, latest.period_end, price)
    tv_pe = tv.get("price_earnings_ttm")
    mismatch = bool(c.get("pe") and tv_pe and not (1 / 3 < c["pe"] / tv_pe < 3))     # history and price on different bases
    if mismatch:
        c = E.card(eps, latest.period_end, None)
    quarters = []
    for r in rows[-12:]:
        ya = by.get(q_back(r.period_end, 4))
        quarters.append({"period": str(r.period_end), "label": _label(r.period_end), "eps": r.eps,
                         "yoy": E.growth(r.eps, ya.eps if ya else None), "revenue": r.revenue, "net_income": r.net_income,
                         "rev_yoy": E.growth(r.revenue, ya.revenue if ya else None),
                         "eps_actual": r.eps_actual, "eps_estimate": r.eps_estimate, "eps_surprise": surprise(r.eps_actual, r.eps_estimate),
                         "revenue_actual": r.revenue_actual, "revenue_estimate": r.revenue_estimate,
                         "rev_surprise": surprise(r.revenue_actual, r.revenue_estimate), "est_currency": r.est_currency,
                         "reported_at": r.reported_at.isoformat() + "Z" if r.reported_at else None, "reported_colombo": colombo(r.reported_at),
                         "report_time": r.report_time, "sec_eps": r.sec_eps, "sec_form": r.sec_form, "source": r.source})
    lat = quarters[-1]
    sector = tv.get("sector")
    if peers is None:
        try:
            peers = ws.tv_sector_pes(float(cfg()["peer_min_cap"]))
        except Exception as exc:  # noqa: BLE001
            log.info("sector P/Es: %s", exc)
            peers = {}
    peer = (peers or {}).get(sector or "") or {}
    ref = peer.get("pe")
    val = {"ref_pe": ref, "ref_label": f"US large-cap {sector} median P/E" if sector else "sector median P/E"}
    react = reaction(s, symbol, latest.reported_at, price if not mismatch else None)
    sig = E.signal(c, "verified", val, react, lat["rev_yoy"])
    sg = surprise_grade(lat["eps_surprise"], lat["rev_surprise"], lat["yoy"])
    if sg is not None:
        cur = latest.est_currency or home_ccy or ""
        why = (f"EPS {latest.eps_actual:,.4f} vs the {latest.eps_estimate:,.4f} estimate ({lat['eps_surprise']:+.1f}%)"
               + (f"; revenue {lat['rev_surprise']:+.1f}% vs its estimate" if lat["rev_surprise"] is not None else "")
               + (f"; EPS {E.pct_text(lat['yoy'])} on a year ago" if lat["yoy"] is not None else "") + (f" ({cur})" if cur and cur != "USD" else ""))
        sig.update(gradable=True, grade=sg, grade_why=why, basis="estimate")
        if sig.get("valuation") is None:
            fpe = c.get("fwd_pe")
            sig["valuation"], sig["valuation_why"] = ("N/A", "no peer P/E to compare with" if fpe else "no P/E: the forward TTM is not a profit")
            if fpe and ref:
                vv = E.cfg().get("valuation") or {}
                ratio = fpe / ref
                sig["valuation"] = "CHEAP" if ratio < vv.get("cheap", 0.7) else "RICH" if ratio > vv.get("rich", 1.3) else "FAIR"
                sig["valuation_why"] = f"forward P/E {fpe:.4f} vs {val['ref_label']} {ref:.4f} ({ratio:.2f}x)"
        sig["rank"] = E.rank_points(sg, sig.get("valuation"), sig.get("reaction"))
        sig["label"] = " · ".join(x for x in (sg, sig["valuation"] if sig.get("valuation") not in (None, "N/A") else None, sig.get("reaction")) if x)
    elif sig.get("gradable"):
        sig["basis"] = "year_ago"
    extra = [(val["ref_label"], ref)] if ref else []
    extra += [("Your P/E", float(x)) for x in (extra_pes or []) if x and 0 < x < 1000]
    grid = E.value_grid(c["fwd_ttm"], price, c.get("pe"), extra) if c.get("complete") and price and not mismatch else []
    target = tv.get("price_target_average")
    notes = []
    if mismatch:
        notes.append(f"The quarterly EPS and the price look to be on different bases (an ADR, or another currency): the card's P/E and values are left out; TradingView's own P/E ({tv_pe:.4f}) is shown.")
    if latest.est_currency and latest.est_currency != home_ccy:
        notes.append(f"The estimate and the reported figure it is compared with are in {latest.est_currency}, as TradingView gives them; the quarters are in {home_ccy}.")
    return {"available": True, "symbol": symbol, "name": gs.name if gs else symbol, "currency": home_ccy, "trade_currency": trade_ccy,
            "price": {"price": price, "as_of": "delayed quote" if price else None}, "card": c, "quarters": quarters,
            "card_quarters": [q for q in quarters if c.get("complete") and q["period"] in c["periods"]], "latest": lat,
            "signal": sig, "grid": grid, "next": next_report(symbol, gf),
            "peers": {"sector": sector, "pe": ref, "fwd_pe": peer.get("fwd_pe"), "n": peer.get("n")} if peer else None,
            "ratios": {"pe": tv.get("price_earnings_ttm"), "fwd_pe": tv.get("non_gaap_price_to_earnings_per_share_forecast_next_fy"),
                       "ps": tv.get("price_sales_current"), "net_margin": tv.get("net_margin_ttm"), "roe": tv.get("return_on_equity_fq"),
                       "debt_to_equity": tv.get("debt_to_equity_fq"), "market_cap": tv.get("market_cap_basic"),
                       "dividend_yield": tv.get("dividend_yield_recent"), "eps_ttm": tv.get("earnings_per_share_diluted_ttm"),
                       "revenue_ttm": tv.get("total_revenue_ttm"), "net_income_ttm": tv.get("net_income_ttm")},
            # TradingView's average price target is in US dollars (SK Hynix: 2,288 against a price of 1,183,000 won): the upside
            # is worked out only for a stock priced in dollars
            "analysts": {"rating": _rec(tv.get("recommendation_mark")), "mark": tv.get("recommendation_mark"), "target": target, "target_currency": "USD",
                         "upside": (target / price - 1) if target and price and not mismatch and trade_ccy == "USD" else None},
            # the listing currency for the quarterly history, TTM, P/E values and price; TradingView's single figures
            # (market cap, TTM revenue / profit, estimates, target) are in its fundamental currency: USD for Korean stocks
            "figures_currency": tv.get("fundamental_currency_code") or home_ccy,
            "notes": notes, "sec": bool(latest.sec_eps is not None or any(q["sec_eps"] is not None for q in quarters)),
            "updated_at": gf.updated_at.isoformat(timespec="seconds") + "Z" if gf and gf.updated_at else None}


def compact(s: Session, symbol: str) -> dict[str, Any] | None:
    """For the GLB list: next report, P/E, last surprise and grade, without any network call."""
    gf = s.get(GlobalFundamentals, symbol)
    if gf is None:
        return None
    tv = gf.tv or {}
    last = s.scalar(select(GlobalEarnings).where(GlobalEarnings.symbol == symbol, GlobalEarnings.eps.is_not(None))
                    .order_by(GlobalEarnings.period_end.desc()).limit(1))
    ya = s.get(GlobalEarnings, (symbol, q_back(last.period_end, 4))) if last else None
    es = surprise(last.eps_actual, last.eps_estimate) if last else None
    rs = surprise(last.revenue_actual, last.revenue_estimate) if last else None
    yoy = E.growth(last.eps, ya.eps if ya else None) if last else None
    nr = next_report(symbol, gf)
    return {"currency": tv.get("currency"), "figures_currency": tv.get("fundamental_currency_code") or tv.get("currency"),
            "next": nr["date"] if nr else None, "next_time": nr["time"] if nr else None, "next_colombo": nr["colombo"] if nr else None,
            "days": nr["days"] if nr else None, "pe": tv.get("price_earnings_ttm"), "fwd_pe": tv.get("non_gaap_price_to_earnings_per_share_forecast_next_fy"),
            "surprise": es, "rev_surprise": rs, "grade": surprise_grade(es, rs, yoy), "period": _label(last.period_end) if last else None,
            "reported": str(last.reported_at.date()) if last and last.reported_at else None}


# ---------------------------------------------------------------- the calendar
def calendar(s: Session, days: int = 14, today: date | None = None) -> list[dict[str, Any]]:
    """GLB stocks reporting from yesterday to `days` ahead, soonest first."""
    today = today or date.today()
    out = []
    for gf in s.scalars(select(GlobalFundamentals).where(GlobalFundamentals.next_date.is_not(None),
                                                         GlobalFundamentals.next_date >= today - timedelta(days=1),
                                                         GlobalFundamentals.next_date <= today + timedelta(days=days))):
        gs = s.get(GlobalStock, gf.symbol)
        if gs is None:
            continue
        nr = next_report(gf.symbol, gf)
        out.append({"symbol": gf.symbol, "ticker": _split(gf.symbol)[1], "name": gs.name, **(nr or {})})
    return sorted(out, key=lambda x: (x["date"], x.get("at_utc") or "9"))


# ---------------------------------------------------------------- the watcher and the alerts
def _due(s: Session, now: datetime) -> list[str]:
    """GLB stocks whose report is expected from 2 hours ago to `watch_hours_after` hours after (UTC)."""
    hrs = float(cfg()["watch_hours_after"])
    out = []
    for gf in s.scalars(select(GlobalFundamentals).where(GlobalFundamentals.next_date.is_not(None))):
        at = gf.next_at or approx_time(gf.symbol, gf.next_date, gf.next_time)
        if at is not None:
            if at - timedelta(hours=2) <= now <= at + timedelta(hours=hrs):
                out.append(gf.symbol)
        elif datetime.combine(gf.next_date, dtime(0)) - timedelta(hours=12) <= now <= datetime.combine(gf.next_date, dtime(0)) + timedelta(hours=24 + hrs):
            out.append(gf.symbol)
    return out


def poll(force: bool = False, now: datetime | None = None) -> dict[str, Any]:
    """Every `watch_every_minutes`: the stocks due to report are re-read (and the SEC's 8-K checked); the whole list when
    the last full read is older than `refresh_hours`. New quarters are alerted."""
    if not _lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        now = now or datetime.utcnow()
        with SessionLocal() as s:
            if not s.scalar(select(GlobalStock.symbol).limit(1)):
                return {"skipped": "no world stocks"}
            last = refreshed_at(s)
            due = _due(s, now)
        full = force or last is None or (now - last).total_seconds() > float(cfg()["refresh_hours"]) * 3600
        early = check_8k(due) if due else []
        if not full and not due:
            return {"due": 0}
        res = refresh(None if full else due)
        sent = notify(res["new"])
        return {"due": len(due), "full": full, "updated": res["updated"], "new": res["new"], "early": len(early), **sent}
    except Exception as exc:
        log.warning("world results watcher: %s", exc)
        return {"error": str(exc)[:200]}
    finally:
        _lock.release()


def check_8k(symbols: list[str], today: date | None = None) -> list[dict[str, Any]]:
    """For US stocks due to report: an 8-K with item 2.02 filed today or yesterday means the results are out, often well
    before the data providers have the figures. Alerts once per filing."""
    if not ws.sec_enabled():
        return []
    from . import world_alerts
    today = today or date.today()
    found = []
    for sym in symbols:
        ex, t = _split(sym)
        if ex not in US:
            continue
        try:
            with SessionLocal() as s:
                gf = s.get(GlobalFundamentals, sym)
                cik = gf.cik if gf else None
            cik = cik or ws.sec_cik(t)
            if not cik:
                continue
            for f in results_8k(ws.sec_submissions(cik), today - timedelta(days=1)):
                found.append({"symbol": sym, **f})
                txt = f"results are out: 8-K item 2.02 filed with the SEC at {f['accepted_colombo'] or f['date']}; figures follow when the data providers have them."
                world_alerts.emit_many([{"kind": "world_results", "symbol": sym, "inbox": txt, "key": f"w8k:{sym}:{f['accession']}",
                                         "data": {"early": True, "url": ws.filing_url(cik, f["accession"], f["doc"])},
                                         "telegram": f"📣 <b>{t}</b> {txt} <a href=\"{ws.filing_url(cik, f['accession'], f['doc'])}\">8-K</a>"}])
        except Exception as exc:  # noqa: BLE001
            log.info("8-K check %s: %s", sym, exc)
    return found


def results_8k(subs: dict[str, Any], since: date) -> list[dict[str, Any]]:
    rec = ((subs or {}).get("filings") or {}).get("recent") or {}
    out = []
    for i, form in enumerate(rec.get("form") or []):
        if form not in ("8-K", "8-K/A") or "2.02" not in str((rec.get("items") or [""])[i] or ""):
            continue
        try:
            d = date.fromisoformat(rec["filingDate"][i])
        except (KeyError, ValueError):
            continue
        if d < since:
            continue
        acc = (rec.get("acceptanceDateTime") or [None] * (i + 1))[i]
        at = None
        if acc:
            try:
                at = datetime.fromisoformat(acc.replace("Z", "+00:00")).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
            except ValueError:
                at = None
        out.append({"date": str(d), "accession": rec["accessionNumber"][i], "doc": rec["primaryDocument"][i], "accepted_colombo": colombo(at)})
    return out


def _money(v: float | None) -> str:
    if v is None:
        return "–"
    a = abs(v)
    return f"{v / 1e12:,.2f}T" if a >= 1e12 else f"{v / 1e9:,.2f}B" if a >= 1e9 else f"{v / 1e6:,.1f}M" if a >= 1e6 else f"{v:,.0f}"


def describe(snap: dict[str, Any]) -> dict[str, Any]:
    """A new world result as inbox text and a Telegram block."""
    sym = snap["symbol"]
    t = _split(sym)[1]
    lat, sig, c = snap["latest"], snap["signal"], snap["card"]
    cur = lat.get("est_currency") or snap.get("currency") or ""
    parts = [f"{lat['label']} results"]
    if lat.get("eps_actual") is not None and lat.get("eps_estimate") is not None:
        parts.append(f"EPS ({cur or 'USD'}) {lat['eps_actual']:,.4f} vs {lat['eps_estimate']:,.4f} est ({lat['eps_surprise']:+.1f}%)")
    else:
        parts.append(f"EPS ({snap.get('currency') or '?'}) {lat['eps']:,.4f} (YoY {E.pct_text(lat.get('yoy'))})")
    if lat.get("revenue_actual") is not None and lat.get("revenue_estimate") is not None:
        parts.append(f"revenue ({cur or 'USD'}) {_money(lat['revenue_actual'])} vs {_money(lat['revenue_estimate'])} est ({lat['rev_surprise']:+.1f}%)")
    elif lat.get("revenue") is not None:
        parts.append(f"revenue ({snap.get('currency') or '?'}) {_money(lat['revenue'])}")
    inbox = ": ".join([parts[0], ", ".join(parts[1:])]) + (f" · {sig['label']}" if sig.get("label") else "")
    rows = [f"{'🟢' if sig.get('grade') in ('STRONG BEAT', 'BEAT', 'TURNAROUND') else '🔴' if sig.get('grade') in ('MISS', 'LOSS') else '🌍'} "
            f"<b>{t}</b> {snap['name']} · {lat['label']} results" + (f" · {lat['reported_colombo']} Colombo" if lat.get("reported_colombo") else "")]
    rows += [", ".join(parts[1:])]
    if c.get("complete"):
        rows.append(f"TTM EPS ({snap.get('currency') or '?'}) {c['ttm']:,.4f} → fwd {c['fwd_ttm']:,.4f}" + (f" · P/E {c['pe']:,.4f}" if c.get("pe") else ""))
    nx = snap.get("next")
    if sig.get("label"):
        rows.append(f"<b>{sig['label']}</b>")
    if nx and nx.get("eps_est") is not None:
        rows.append(f"Next quarter's EPS estimate ({nx.get('est_currency') or 'USD'}) {nx['eps_est']:,.4f}")
    data = {"label": lat["label"], "period": lat["period"], "eps": lat["eps"], "eps_actual": lat.get("eps_actual"), "eps_estimate": lat.get("eps_estimate"),
            "surprise": lat.get("eps_surprise"), "rev_surprise": lat.get("rev_surprise"), "grade": sig.get("grade"), "rank": sig.get("rank"),
            "signal": sig.get("label"), "world": True}
    return {"symbol": sym, "inbox": inbox, "telegram": "\n".join(rows), "data": data, "rank": sig.get("rank") or 0}


def notify(new: list[dict[str, Any]]) -> dict[str, Any]:
    from . import world_alerts
    from .globalstocks import quotes
    if not new:
        return {"events": 0, "telegram": 0}
    qs = {}
    try:
        qs = quotes([n["symbol"] for n in new])
    except Exception:  # noqa: BLE001
        pass
    items = []
    for n in new:
        with SessionLocal() as s:
            snap = snapshot(s, n["symbol"], (qs.get(n["symbol"]) or {}).get("close"))
        if not snap.get("available"):
            continue
        d = describe(snap)
        items.append({"kind": "world_results", "symbol": n["symbol"], "inbox": d["inbox"], "key": f"wres:{n['symbol']}:{n['period']}",
                      "data": d["data"], "telegram": d["telegram"], "rank": d["rank"]})
    return world_alerts.emit_many(items, head="🌍 <b>{n} world results</b>")


def heads_up(today: date | None = None, now: datetime | None = None) -> dict[str, Any]:
    """The morning message: GLB stocks reporting in the next 24 hours, with the Colombo time and the estimates."""
    from . import world_alerts
    today = today or date.today()
    now = now or datetime.utcnow()
    with SessionLocal() as s:
        cal = calendar(s, 2, today)
    soon = []
    for x in cal:
        at = datetime.fromisoformat(x["at_utc"][:-1]) if x.get("at_utc") else None
        if (at and now - timedelta(hours=2) <= at <= now + timedelta(hours=26)) or (not at and x["date"] in (str(today), str(today + timedelta(days=1)))):
            soon.append(x)
    if not soon:
        return {"events": 0, "telegram": 0}
    items = []
    for x in soon:
        when = f"{x['when']}" + (f", about {x['colombo']} Colombo" if x.get("colombo") else f" on {x['date']}")
        est = (f"; EPS estimate {x['eps_est']:,.4f}" if x.get("eps_est") is not None else "") + (f", revenue estimate {_money(x['rev_est'])}" if x.get("rev_est") else "")
        txt = f"reports {when}{est}."
        items.append({"kind": "world_results", "symbol": x["symbol"], "inbox": txt, "key": f"wdue:{x['symbol']}:{x['date']}",
                      "data": {"due": True, "date": x["date"]}, "telegram": f"⏰ <b>{x['ticker']}</b> {txt}"})
    return world_alerts.emit_many(items, head="⏰ <b>{n} world stocks report soon</b>")
