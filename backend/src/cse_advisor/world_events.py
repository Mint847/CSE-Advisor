"""The event layer for world (GLB) stocks (phase E6, 28 Nov 2026): results with the surprise against consensus, big-move
days, and major news (leadership, deals, guidance, probes, bans, distress: world_live's classifier), each with the move that
followed against the US index (Nasdaq-100 for Nasdaq stocks, the S&P 500 otherwise; raw for other exchanges).

Times: headlines are stored in Colombo wall time; a US session's close (16:00 New York) is about 02:30 next morning in
Colombo, so an item is placed on the US session that could react to it. SEC filings are read live by the FIL tab and are
not put on the chart (no request to the SEC on every chart load). Display only.
"""
from __future__ import annotations

from datetime import date, datetime, time as dtime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import event_lens as EL
from .db import GlobalEarnings, GlobalHeadline, GlobalMove, MacroDaily

import re

# fund filings ("X LLC acquires 32,195 shares of ..."), opinion and stock-picking pieces: not company events
NOISE = re.compile(r"\b(acquires|buys|sells|purchases|trims|boosts|raises|lowers|cuts) (?:new )?(?:stake|position|holdings?|[\d,.]+ shares)|"
                   r"shares (?:sold|bought) by|\$[A-Z]{1,5}\b|^opinion\b|\bopinion \||may be (?:reasonable|undervalued|overvalued)|should you|"
                   r"is it time|motley fool|\bprice target\b", re.I)
NY_OFFSET = timedelta(hours=10, minutes=30)          # Colombo - New York (EST); a half-hour off in US summer time is fine here


def _bench(s: Session, symbol: str) -> pd.Series:
    code = "ndx" if symbol.upper().startswith("NASDAQ:") else "spx" if symbol.split(":")[0].upper() in ("NYSE", "AMEX", "NYSEARCA") else None
    if code is None:
        return pd.Series(dtype=float)
    rows = s.execute(select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == code)).all()
    return pd.Series({pd.Timestamp(d): float(v) for d, v in rows}).sort_index()


def _ny(at_colombo: datetime) -> datetime:
    """Colombo wall time -> New York wall time; at or after 16:00 there the next session reacts (event_lens's 14:30 rule
    is the CSE's, so the time is shifted to put the US close at 14:30)."""
    ny = at_colombo - NY_OFFSET
    return ny - timedelta(hours=1, minutes=30)                  # 16:00 NY -> 14:30 for the shared session rule


def marks(s: Session, symbol: str, tf: str = "1D", today: date | None = None) -> dict[str, Any]:
    from .globalstocks import frame
    from .world_live import MAJOR_LABEL, classify
    today = today or date.today()
    df = frame(s, symbol)
    closes = df["close"].astype(float) if not df.empty else pd.Series(dtype=float)
    bench = _bench(s, symbol)
    since = datetime.combine(today - timedelta(days=365 * 6), dtime())
    out: list[dict[str, Any]] = []
    for q in s.scalars(select(GlobalEarnings).where(GlobalEarnings.symbol == symbol, GlobalEarnings.reported_at.is_not(None))):
        at_c = q.reported_at + timedelta(hours=5, minutes=30)     # UTC -> Colombo
        sur = None
        if q.eps_actual is not None and q.eps_estimate:
            sur = (q.eps_actual - q.eps_estimate) / abs(q.eps_estimate)
        title = f"Results {q.period_end:%b %Y}" + (f": EPS {q.eps_actual:,.2f} vs {q.eps_estimate:,.2f} expected ({sur:+.0%})" if sur is not None else "")
        out.append(EL._mark("company", "results", at_c, title, source="TradingView / Finnhub", importance=4 if sur is not None and abs(sur) >= 0.1 else 3,
                            tone=None if sur is None else max(-0.8, min(0.8, sur * 4)), key=str(q.period_end), timed=True,
                            grade=("BEAT" if sur and sur > 0.02 else "MISS" if sur is not None and sur < -0.02 else "IN LINE") if sur is not None else None))
    moves = {m.date: m.pct for m in s.scalars(select(GlobalMove).where(GlobalMove.symbol == symbol, GlobalMove.date >= since.date()))}
    for d, pct in moves.items():
        out.append(EL._mark("company", "shock", datetime.combine(d, dtime(20, 0)), f"Big move: {pct:+.1f}% on the day", source="TradingView",
                            importance=4 if abs(pct) >= 10 else 3, tone=0.6 if pct > 0 else -0.6, key=str(d), timed=False,
                            detail="the NEWS tab lists the headlines around it"))
    seen: set[str] = set()
    for h in s.scalars(select(GlobalHeadline).where(GlobalHeadline.symbol == symbol, GlobalHeadline.published >= since)
                       .order_by(GlobalHeadline.published)):
        k = classify(h.title)
        if k is None or h.published is None or NOISE.search(h.title):
            continue
        key = f"{h.published.date()}:{k}"
        if key in seen:                                          # the same event in several outlets that day: once
            continue
        seen.add(key)
        out.append(EL._mark("company", "news", h.published, h.title, url=h.link, source=h.outlet or "Google News", importance=4 if k in ("deal", "distress", "leadership") else 3,
                            tone=h.tone, key=h.id, timed=True, detail=MAJOR_LABEL.get(k, k)))
    out = [m for m in out if m["at"] >= since.isoformat()]
    for m in out:
        at = datetime.fromisoformat(m["at"])
        r = EL.realized(closes, bench, _ny(at) if m["timed"] else at, m["timed"])
        m["realized"], m["session"], m["future"] = r, (r["session"] if r else None), False
    EL._expect(out)
    for m in out:
        m["time"] = EL.bar_time(datetime.fromisoformat(m["at"]), m.get("session"), tf, False) if tf in EL.INTRADAY else (m.get("session") or m["at"][:10])
        if m.get("expected") and m["expected"]["basis"] == "pooled":
            m["expected"] = None                                 # the pooled study is the CSE's
    out.sort(key=lambda m: m["at"])
    fams: dict[str, int] = {}
    for m in out:
        fams[m["family"]] = fams.get(m["family"], 0) + 1
    return {"symbol": symbol, "tf": tf, "events": out, "families": fams, "asof": today.isoformat(), "benchmark": "vs the US index" if len(bench) else "raw"}
