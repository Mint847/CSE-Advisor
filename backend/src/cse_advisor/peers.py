"""RV: a stock against its peers (same TradingView industry; the sector when the industry has fewer than 4 companies).

Figures for every listed company, from what the app already keeps:
- P/E: the latest close over the last four checked quarters' EPS (earnings pipeline, as in market_peers);
- P/BV and ROE: the newest printed net assets per share (earnings_quarters.nav_per_share); ROE = TTM EPS / NAV per share;
- EPS growth: TTM EPS against the TTM a year earlier;
- dividend yield: cash dividends with an XD date in the last 12 months (dividends.py) over the close;
- debt / equity: TradingView's latest quarter; market cap: TradingView's;
- 1-year return: the close against the close a year ago (market_closes);
- rate move: the move per +1 pp in T-bill yields where the rate study covers the stock (rates_sensitivity.py).
Cached for 30 minutes. Display only.
"""
from __future__ import annotations

import statistics
import threading
import time
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import CorpEvent, EarningsCompany, EarningsQuarter, ListedMeta, MarketClose

COLS = ("pe", "pbv", "dy", "roe", "eps_growth", "de", "ret_1y", "rate_beta")
LOWER_BETTER = {"pe", "pbv", "de"}        # cheaper / less debt
_cache: dict[str, Any] = {"key": None, "at": 0.0, "v": None}
_lock = threading.Lock()


def figures(s: Session, today: date | None = None) -> dict[str, dict[str, Any]]:
    from .analysis.earnings import card
    from .dividends import last_closes, ranking
    from .rates_sensitivity import saved as rate_rows
    today = today or date.today()
    key = (s.scalar(select(func.max(EarningsQuarter.updated_at))), s.scalar(select(func.max(MarketClose.date))),
           s.scalar(select(func.count()).select_from(CorpEvent)), today)
    with _lock:
        if _cache["key"] == key and time.monotonic() - _cache["at"] < 1800:
            return _cache["v"]
    eps: dict[str, dict[date, float]] = {}
    nav: dict[str, tuple[date, float]] = {}
    for sym, p, e, n in s.execute(select(EarningsQuarter.symbol, EarningsQuarter.period_end, EarningsQuarter.eps, EarningsQuarter.nav_per_share)
                                  .where(EarningsQuarter.status == "verified")):
        if e is not None:
            eps.setdefault(sym, {})[p] = e
        if n and n > 0 and (sym not in nav or p > nav[sym][0]):
            nav[sym] = (p, n)
    px = last_closes(s)
    sub = select(MarketClose.symbol.label("sy"), func.max(MarketClose.date).label("d")).where(
        MarketClose.date <= today - timedelta(days=365), MarketClose.date >= today - timedelta(days=380)).group_by(MarketClose.symbol).subquery()
    year_ago = {sym: c for sym, c in s.execute(select(MarketClose.symbol, MarketClose.close).join(sub, (MarketClose.symbol == sub.c.sy) & (MarketClose.date == sub.c.d)))}
    dy = {r["symbol"]: r["yield"] for r in ranking(s, today)}
    de = dict(s.execute(select(EarningsCompany.symbol, EarningsCompany.debt_to_equity)).all())
    rb = {r["symbol"]: r for r in ((rate_rows() or {}).get("rows") or [])}
    out: dict[str, dict[str, Any]] = {}
    for m in s.scalars(select(ListedMeta)):
        p = px.get(m.symbol)
        price = p[1] if p else None
        f: dict[str, Any] = {"symbol": m.symbol, "name": m.name, "sector": m.sector, "industry": m.industry, "price": price, "mcap": m.market_cap}
        h = eps.get(m.symbol)
        if h:
            c = card(h, max(h), price)
            if c.get("complete"):
                f["eps_ttm"] = c["ttm"]
                f["pe"] = c["pe"] if c.get("pe") and 0 < c["pe"] < 200 else None
                f["eps_growth"] = c.get("yoy_ttm")
                if m.symbol in nav and c["ttm"] is not None:
                    f["roe"] = c["ttm"] / nav[m.symbol][1]
        if m.symbol in nav and price:
            f["pbv"] = price / nav[m.symbol][1]
            f["nav_as_of"] = nav[m.symbol][0]
        f["dy"] = dy.get(m.symbol)
        f["de"] = de.get(m.symbol)
        if price and year_ago.get(m.symbol):
            f["ret_1y"] = price / year_ago[m.symbol] - 1
        r = rb.get(m.symbol)
        if r and r.get("beta") is not None:
            f["rate_beta"], f["rate_clear"] = r["beta"], r.get("clear")
        out[m.symbol] = f
    with _lock:
        _cache.update(key=key, at=time.monotonic(), v=out)
    return out


def compare(s: Session, symbol: str, today: date | None = None) -> dict[str, Any]:
    figs = figures(s, today)
    me = figs.get(symbol)
    if me is None:
        return {"available": False, "reason": "This stock isn't in the listed-company data yet."}
    group, by = me.get("industry"), "industry"
    peers = [f for f in figs.values() if group and f.get("industry") == group]
    if len(peers) < 4:
        group, by = me.get("sector"), "sector"
        peers = [f for f in figs.values() if group and f.get("sector") == group]
    if len(peers) < 2:
        return {"available": False, "reason": "No peers found in its industry or sector."}
    peers = sorted(peers, key=lambda f: -(f.get("mcap") or 0))[:25]
    if me not in peers:
        peers.append(me)
    med, best, worst, rank = {}, {}, {}, {}
    for c in COLS:
        vals = [(f["symbol"], f[c]) for f in peers if f.get(c) is not None and (c != "pe" or f[c] > 0)]
        if not vals:
            continue
        xs = [v for _, v in vals]
        med[c] = statistics.median(xs)
        if c == "rate_beta" or len(vals) < 3:
            continue
        lo, hi = min(vals, key=lambda x: x[1])[0], max(vals, key=lambda x: x[1])[0]
        best[c], worst[c] = (lo, hi) if c in LOWER_BETTER else (hi, lo)
        if me.get(c) is not None:
            better = sum(1 for _, v in vals if (v > me[c] if c in LOWER_BETTER else v < me[c]))
            rank[c] = {"better_than": better, "of": len(vals) - 1}
    return {"available": True, "symbol": symbol, "group": group, "by": by, "rows": peers, "median": med, "best": best, "worst": worst,
            "rank": rank, "me": me, "words": words(me, med)}


def words(me: dict[str, Any], med: dict[str, float]) -> list[str]:
    out = []
    if me.get("pe") and med.get("pe"):
        d = me["pe"] / med["pe"] - 1
        out.append(f"P/E {me['pe']:.1f} vs the peers' {med['pe']:.1f}: {abs(d) * 100:.0f}% {'cheaper' if d < 0 else 'dearer'} on earnings.")
    if me.get("pbv") and med.get("pbv"):
        out.append(f"Price {me['pbv']:.2f}× book vs {med['pbv']:.2f}× for the peers.")
    if me.get("roe") is not None and med.get("roe") is not None:
        out.append(f"Return on equity {me['roe'] * 100:.1f}% vs {med['roe'] * 100:.1f}%.")
    if me.get("dy") is not None and med.get("dy") is not None:
        out.append(f"Dividend yield {me['dy'] * 100:.1f}% vs {med['dy'] * 100:.1f}%.")
    return out
