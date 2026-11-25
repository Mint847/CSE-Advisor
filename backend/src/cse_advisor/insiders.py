"""Director dealings and ownership changes for every listed company (INSD page, the card on a stock, insider alerts).

From the corporate actions read for the whole market (dividends.py): each "Dealings by Directors" announcement's typed
record (who, acquisition / disposal, shares, price) and ownership notices (private placements, share swaps, mandatory
offers, and disclosures whose document is about a stake). Director dealings go back a year (the backfill); ownership
disclosures from when this was added.

Studied: what the price did after a company's directors were net buyers (or sellers) of LKR 1 mn or more in a week,
against the ASPI over the same sessions. A record of the past with its n, not a forecast. No engine uses any of it.
"""
from __future__ import annotations

import statistics
from datetime import date, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .dividends import short
from .db import CorpEvent, ListedMeta, MarketClose, MarketDaily, Preference, SessionLocal, UserAlert

DEFAULT_KEY = "insider_default_rule_made"


def cfg() -> dict[str, Any]:
    return {"min_net_lkr": 1_000_000, "study_horizons": [20, 60], **(settings().get("insiders") or {})}


def _d(v: Any) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


# ---------------------------------------------------------------- dealings, one row per trade
def trades(s: Session, since: date | None = None, symbol: str | None = None) -> list[dict[str, Any]]:
    q = select(CorpEvent).where(CorpEvent.kind == "dealing")
    if since:
        q = q.where(CorpEvent.announced >= since)
    if symbol:
        q = q.where(CorpEvent.symbol == symbol)
    out = []
    for e in s.scalars(q.order_by(CorpEvent.announced.desc(), CorpEvent.id.desc())):
        ev = e.event or {}
        for t in ev.get("trades") or []:
            if t.get("side") not in ("buy", "sell") or not t.get("qty"):
                continue
            out.append({"symbol": e.symbol, "announced": e.announced, "date": _d(t.get("date")) or e.announced, "director": ev.get("director") or "",
                        "role": ev.get("role"), "own_account": ev.get("own_account"), "side": t["side"], "qty": float(t["qty"]),
                        "price": float(t.get("price") or 0), "value": float(t.get("value") or 0), "announcement_id": e.announcement_id})
    return out


def _names(s: Session, syms: set[str]) -> dict[str, ListedMeta]:
    return {m.symbol: m for m in s.scalars(select(ListedMeta).where(ListedMeta.symbol.in_(list(syms))))}


def ranking(s: Session, days: int = 90, today: date | None = None) -> list[dict[str, Any]]:
    """Net director buying per company over `days` (by announcement date), biggest net buying first."""
    today = today or date.today()
    by: dict[str, dict[str, Any]] = {}
    for t in trades(s, since=today - timedelta(days=days)):
        r = by.setdefault(t["symbol"], {"symbol": t["symbol"], "bought": 0.0, "sold": 0.0, "buyers": set(), "sellers": set(), "last": None, "n": 0})
        r["bought" if t["side"] == "buy" else "sold"] += t["value"]
        (r["buyers"] if t["side"] == "buy" else r["sellers"]).add(t["director"])
        r["last"] = max(r["last"] or t["announced"], t["announced"])
        r["n"] += 1
    meta = _names(s, set(by))
    out = []
    for sym, r in by.items():
        m = meta.get(sym)
        net = r["bought"] - r["sold"]
        out.append({"symbol": sym, "name": m.name if m else None, "sector": m.sector if m else None, "bought": round(r["bought"]), "sold": round(r["sold"]),
                    "net": round(net), "buyers": len(r["buyers"]), "sellers": len(r["sellers"]), "trades": r["n"], "last": r["last"],
                    "of_mcap": (net / m.market_cap) if m and m.market_cap else None})
    return sorted(out, key=lambda x: -x["net"])


def ownership(s: Session, since: date | None = None, symbol: str | None = None) -> list[dict[str, Any]]:
    from .dividends import OWNERSHIP_KINDS
    q = select(CorpEvent).where(CorpEvent.kind.in_(OWNERSHIP_KINDS + ("ownership",)))
    if since:
        q = q.where(CorpEvent.announced >= since)
    if symbol:
        q = q.where(CorpEvent.symbol == symbol)
    return [{"symbol": e.symbol, "announced": e.announced, "kind": e.kind, "category": e.category, "label": e.label,
             "url": (e.event or {}).get("url"), "announcement_id": e.announcement_id}
            for e in s.scalars(q.order_by(CorpEvent.announced.desc()).limit(300))]


def for_symbol(s: Session, symbol: str, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    ts = trades(s, since=today - timedelta(days=730), symbol=symbol)
    def net(days: int) -> float:
        return sum((t["value"] if t["side"] == "buy" else -t["value"]) for t in ts if t["announced"] and t["announced"] >= today - timedelta(days=days))
    return {"symbol": symbol, "trades": ts[:40], "net_90": round(net(90)), "net_365": round(net(365)),
            "ownership": ownership(s, since=today - timedelta(days=730), symbol=symbol)[:20]}


# ---------------------------------------------------------------- what followed net buying / selling
def clusters(rows: list[dict[str, Any]], min_net: float) -> list[dict[str, Any]]:
    """Net director buying or selling of at least min_net per company within one week (by announcement): one event each."""
    out: list[dict[str, Any]] = []
    by: dict[str, list[dict[str, Any]]] = {}
    for t in rows:
        by.setdefault(t["symbol"], []).append(t)
    for sym, ts in by.items():
        ts = sorted(ts, key=lambda x: x["announced"])
        i = 0
        while i < len(ts):
            start = ts[i]["announced"]
            group = [x for x in ts[i:] if (x["announced"] - start).days <= 7]
            net = sum(x["value"] if x["side"] == "buy" else -x["value"] for x in group)
            if abs(net) >= min_net:
                out.append({"symbol": sym, "date": group[-1]["announced"], "net": net, "side": "buy" if net > 0 else "sell"})
            i += len(group)
    return out


def after(px: pd.Series, bench: pd.Series, d: date, horizons: list[int]) -> dict[int, float]:
    """From the first close after the announcement day (it may come after the market closes) to h sessions later, minus
    the ASPI over the same dates."""
    px = px.dropna().sort_index()
    i = int(px.index.searchsorted(pd.Timestamp(d), side="right"))
    out = {}
    for h in horizons:
        if i + h >= len(px) or i == 0:
            continue
        a, b = px.index[i], px.index[i + h]
        if (a - pd.Timestamp(d)).days > 10 or (b - a).days > h * 2.5:
            continue
        r = float(px.iloc[i + h]) / float(px.iloc[i]) - 1
        ba, bb = bench.asof(a), bench.asof(b)
        if abs(r) <= 1.5 and pd.notna(ba) and pd.notna(bb) and ba:
            out[h] = r - (float(bb) / float(ba) - 1)
    return out


def study(s: Session) -> dict[str, Any]:
    k = cfg()
    hz = [int(h) for h in k["study_horizons"]]
    ev = clusters(trades(s), float(k["min_net_lkr"]))
    bench = pd.Series({pd.Timestamp(d): v for d, v in s.execute(select(MarketDaily.date, MarketDaily.aspi).where(MarketDaily.aspi.is_not(None)))}).sort_index()
    res: dict[str, dict[int, list[float]]] = {"buy": {h: [] for h in hz}, "sell": {h: [] for h in hz}}
    for sym in {e["symbol"] for e in ev}:
        px = pd.Series({pd.Timestamp(d): c for d, c in s.execute(select(MarketClose.date, MarketClose.close).where(MarketClose.symbol == sym)) if c}).sort_index()
        for e in (x for x in ev if x["symbol"] == sym):
            for h, v in after(px, bench, e["date"], hz).items():
                res[e["side"]][h].append(v)
    def st(xs: list[float]) -> dict[str, Any]:
        return {"n": len(xs), "median": statistics.median(xs) if xs else None, "beat": (sum(x > 0 for x in xs) / len(xs)) if xs else None}
    return {"horizons": hz, "min_net": k["min_net_lkr"], "buy": {str(h): st(v) for h, v in res["buy"].items()},
            "sell": {str(h): st(v) for h, v in res["sell"].items()}, "events": len(ev)}


# ---------------------------------------------------------------- alerts
def ensure_default_rule() -> None:
    from . import accounts
    from .alerts import MY_LISTS
    with SessionLocal.begin() as s:
        if s.get(Preference, DEFAULT_KEY) is not None:
            return
        owner = accounts.telegram_owner(s)
        if s.scalar(select(UserAlert.id).where(UserAlert.user_id == owner, UserAlert.kind == "insider")) is None:
            s.add(UserAlert(user_id=owner, symbol=MY_LISTS, kind="insider", params={"side": "buy", "telegram": True}))
        s.add(Preference(key=DEFAULT_KEY, value=True))


def items_for(rows: list[dict[str, Any]], symbols: set[str], side: str, min_net: float) -> list[dict[str, Any]]:
    """One alert per director dealing announcement in these stocks (net value at least min_net, the side wanted)."""
    by: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for t in rows:
        if t["symbol"] in symbols:
            by.setdefault((t["symbol"], t["announcement_id"]), []).append(t)
    out = []
    for (sym, aid), ts in by.items():
        net = sum(t["value"] if t["side"] == "buy" else -t["value"] for t in ts)
        if abs(net) < min_net or (side == "buy" and net <= 0) or (side == "sell" and net >= 0):
            continue
        t0 = ts[0]
        qty = sum(t["qty"] * (1 if t["side"] == "buy" else -1) for t in ts)
        word = "bought" if net > 0 else "sold"
        role = f" ({t0['role']})" if t0.get("role") else ""
        text = (f"{short(sym)}: director {t0['director'] or '?'}{role} {word} "
                f"{abs(qty):,.0f} shares, net LKR {abs(net):,.0f} (announced {t0['announced']:%d %b}).")
        out.append({"symbol": sym, "key": f"insd:{aid}:{sym}", "text": text, "data": {"net": round(net), "announcement_id": aid}})
    return out


def alert_new(today: date | None = None) -> dict[str, Any]:
    """After each read of the market's announcements: director dealings announced in the last 3 days, once each."""
    import html
    from . import accounts, alerts, telegram_bot
    from .alerts import MARKET, MY_LISTS
    today = today or date.today()
    ensure_default_rule()
    k = cfg()
    events, tg = 0, []
    with SessionLocal() as s:
        rows = trades(s, since=today - timedelta(days=3))
        rules = list(s.scalars(select(UserAlert).where(UserAlert.kind == "insider", UserAlert.active.is_(True))))
        owner = accounts.telegram_owner(s)
        plans = []
        for r in rules:
            p = r.params or {}
            syms = accounts.user_symbols(s, r.user_id) if r.symbol == MY_LISTS else {t["symbol"] for t in rows} if r.symbol == MARKET else {r.symbol}
            plans.append((r, items_for(rows, set(syms), p.get("side", "buy"), float(p.get("min_value", k["min_net_lkr"])))))
    for r, items in plans:
        with SessionLocal.begin() as s:
            for it in items:
                if alerts._emit(s, r.user_id, it["symbol"], "insider", it["text"], it["key"], r.id, data=it["data"]) is None:
                    continue
                events += 1
                if r.user_id == owner and (r.params or {}).get("telegram", True):
                    tg.append(it["text"])
    if tg and telegram_bot.enabled():
        telegram_bot.send_text("👔 <b>Director dealings</b>\n" + "\n".join(f"• {html.escape(t)}" for t in tg[:15]))
    return {"events": events, "telegram": len(tg)}
