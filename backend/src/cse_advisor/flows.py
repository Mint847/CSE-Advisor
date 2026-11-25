"""FLOW: crossings (negotiated block trades) per stock, and foreign buying and selling for the whole market.

Crossings come from the CSE's daily trade summary: its "crossing" volume and trade count are the day's totals including
crossings, its share volume and trade count leave them out, so the difference is the crossings (stored each evening in
market_closes from 24 Nov 2026 on; there is no history before that). Their value is estimated at the day's close (the
crossing price itself isn't published).

Foreign flow: the CSE publishes foreign purchases and sales for the whole market only (dailyMarketSummery); per-company
foreign figures are not published (checked 24 Nov 2026: the company record's foreign-holding fields are empty). No
engine uses any of it.
"""
from __future__ import annotations

import statistics
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import settings
from .dividends import short
from .db import ListedMeta, MarketClose, MarketDaily, Preference, SessionLocal, UserAlert

DEFAULT_KEY = "crossing_default_rule_made"


def cfg() -> dict[str, Any]:
    return {"unusual_mult": 3.0, "min_value_lkr": 10_000_000, "min_history_days": 20, **(settings().get("flows") or {})}


def last_day(s: Session) -> date | None:
    return s.scalar(select(func.max(MarketClose.date)).where(MarketClose.crossing_volume.is_not(None)))


def crossings(s: Session, day: date | None = None, mine: set[str] | None = None) -> dict[str, Any]:
    """The day's crossings (biggest first) and the last 5 sessions', each against the stock's usual crossing size."""
    k = cfg()
    day = day or last_day(s)
    if day is None:
        return {"day": None, "rows": [], "week": [], "history_days": 0}
    days = [d for (d,) in s.execute(select(MarketClose.date).where(MarketClose.crossing_volume.is_not(None)).distinct()
                                    .order_by(MarketClose.date.desc()).limit(61))]
    hist = {}
    for sym, cv in s.execute(select(MarketClose.symbol, MarketClose.crossing_volume).where(MarketClose.date.in_(days[1:]), MarketClose.crossing_volume > 0)):
        hist.setdefault(sym, []).append(cv)
    week = days[:5]
    rows = list(s.execute(select(MarketClose).where(MarketClose.date.in_(week), MarketClose.crossing_volume > 0)).scalars())
    meta = {m.symbol: m for m in s.scalars(select(ListedMeta).where(ListedMeta.symbol.in_({r.symbol for r in rows})))}
    out_day, agg = [], {}
    for r in rows:
        value = (r.crossing_volume or 0) * r.close
        total_vol = (r.volume or 0) + (r.crossing_volume or 0)
        h = hist.get(r.symbol) or []
        usual = statistics.median(h) if len(h) >= 3 else None
        m = meta.get(r.symbol)
        item = {"symbol": r.symbol, "name": m.name if m else None, "sector": m.sector if m else None, "date": r.date, "shares": r.crossing_volume,
                "trades": r.crossing_trades, "value": round(value), "share_of_volume": (r.crossing_volume / total_vol) if total_vol else None,
                "of_mcap": (value / m.market_cap) if m and m.market_cap else None, "close": r.close, "mine": bool(mine and r.symbol in mine),
                "vs_usual": (r.crossing_volume / usual) if usual else None,
                "unusual": bool(usual and r.crossing_volume >= k["unusual_mult"] * usual and value >= k["min_value_lkr"])}
        if r.date == day:
            out_day.append(item)
        a = agg.setdefault(r.symbol, {"symbol": r.symbol, "name": item["name"], "value": 0, "shares": 0.0, "days": 0, "mine": item["mine"]})
        a["value"] += item["value"]
        a["shares"] += r.crossing_volume or 0
        a["days"] += 1
    return {"day": day, "rows": sorted(out_day, key=lambda x: -x["value"]), "week": sorted(agg.values(), key=lambda x: -x["value"])[:30],
            "history_days": len(days), "week_from": week[-1] if week else None}


def foreign(s: Session, days: int = 120) -> dict[str, Any]:
    """Foreign purchases and sales for the whole market, each day, with the net and its 20-session sum."""
    rows = [(d, b, sl) for d, b, sl in s.execute(select(MarketDaily.date, MarketDaily.foreign_buy, MarketDaily.foreign_sell)
                                                 .where(MarketDaily.foreign_buy.is_not(None)).order_by(MarketDaily.date.desc()).limit(days))][::-1]
    pts, run = [], []
    for d, b, sl in rows:
        net = (b or 0) - (sl or 0)
        run.append(net)
        pts.append({"date": d, "buy": b, "sell": sl, "net": net, "net_20": sum(run[-20:])})
    last = pts[-1] if pts else None
    return {"points": pts, "last": last, "net_5": sum(p["net"] for p in pts[-5:]) if pts else None, "net_20": last["net_20"] if last else None}


# ---------------------------------------------------------------- alerts: an unusual crossing in your stocks
def ensure_default_rule() -> None:
    from . import accounts
    from .alerts import MY_LISTS
    with SessionLocal.begin() as s:
        if s.get(Preference, DEFAULT_KEY) is not None:
            return
        owner = accounts.telegram_owner(s)
        if s.scalar(select(UserAlert.id).where(UserAlert.user_id == owner, UserAlert.kind == "crossing")) is None:
            s.add(UserAlert(user_id=owner, symbol=MY_LISTS, kind="crossing", params={"telegram": True}))
        s.add(Preference(key=DEFAULT_KEY, value=True))


def alert_unusual() -> dict[str, Any]:
    """After the evening's trade summary: a crossing at least 3x the stock's usual size and LKR 10 mn, once per day."""
    import html
    from . import accounts, alerts, telegram_bot
    from .alerts import MARKET, MY_LISTS
    ensure_default_rule()
    events, tg = 0, []
    with SessionLocal() as s:
        c = crossings(s)
        if c["history_days"] < int(cfg()["min_history_days"]):
            return {"skipped": f"{c['history_days']} days of crossings stored; alerts start at {cfg()['min_history_days']}"}
        rules = list(s.scalars(select(UserAlert).where(UserAlert.kind == "crossing", UserAlert.active.is_(True))))
        owner = accounts.telegram_owner(s)
        plans = [(r, accounts.user_symbols(s, r.user_id) if r.symbol == MY_LISTS else None if r.symbol == MARKET else {r.symbol}) for r in rules]
    hits = [x for x in c["rows"] if x["unusual"]]
    for r, syms in plans:
        with SessionLocal.begin() as s:
            for x in hits:
                if syms is not None and x["symbol"] not in syms:
                    continue
                text = (f"{short(x['symbol'])}: crossing of {x['shares']:,.0f} shares (about LKR {x['value']:,.0f} at the close) on {x['date']:%d %b}, "
                        f"{x['vs_usual']:.1f}× its usual crossing size; {x['share_of_volume'] * 100:.0f}% of the day's volume.")
                if alerts._emit(s, r.user_id, x["symbol"], "crossing", text, f"xing:{x['symbol']}:{x['date']}", r.id, data={"value": x["value"]}) is None:
                    continue
                events += 1
                if r.user_id == owner and (r.params or {}).get("telegram", True):
                    tg.append(text)
    if tg and telegram_bot.enabled():
        telegram_bot.send_text("🔀 <b>Crossings</b>\n" + "\n".join(f"• {html.escape(t)}" for t in tg[:10]))
    return {"events": events, "telegram": len(tg)}
