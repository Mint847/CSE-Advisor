"""Alerts for market-wide events routed to the owner's stocks (alert kind `impact`; event layer phase E4, 28 Nov 2026).

- policy(ids): a new law / budget measure / regulation (policy.py) whose targets include stocks in the owner's lists or
  portfolio. Inbox always; Telegram (setting "big", the default) when it is material (importance >= 4), not just a
  proposal, and either has a direction or was read by Claude / corrected by the owner.
- shocks(): each morning before the CSE opens (08:20 Colombo), a world shock from the last US / weekly session (a US fall of
  2%+, Brent ±8% on the week, the rupee ±1.5% on the week) and the owner's stocks with a measured link to it
  (factor_links), with which way they usually move the next session.

Rate decisions keep their own rates alert (rates_alerts), which already names the owner's rate-sensitive stocks.
Display and alerts only: nothing is scored into the engines.
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import ListedMeta, PolicyEvent, Position, Preference, SessionLocal, UserAlert

DEFAULT_KEY = "impact_default_rule_made"


def ensure_default_rule() -> None:
    from . import accounts
    with SessionLocal.begin() as s:
        if s.get(Preference, DEFAULT_KEY) is not None:
            return
        owner = accounts.telegram_owner(s)
        if s.scalar(select(UserAlert.id).where(UserAlert.user_id == owner, UserAlert.kind == "impact")) is None:
            s.add(UserAlert(user_id=owner, symbol="*", kind="impact", params={"telegram": "big"}))
        s.add(Preference(key=DEFAULT_KEY, value=True))


def send(items: list[dict[str, Any]]) -> dict[str, Any]:
    from . import world_alerts
    if not items:
        return {"events": 0, "telegram": 0}
    ensure_default_rule()
    return world_alerts.emit_many(items, head="🧭 <b>{n} events that touch your stocks</b>")


def mine(s: Session) -> dict[str, str | None]:
    """The owner's stocks (lists and open positions) -> industry."""
    from . import accounts
    owner = accounts.telegram_owner(s)
    syms = set(accounts.watchlist_symbols(s, owner))
    syms |= set(s.scalars(select(Position.symbol).where(Position.user_id == owner, Position.closed.is_(False))))
    meta = {m.symbol: m.industry for m in s.scalars(select(ListedMeta).where(ListedMeta.symbol.in_(list(syms))))} if syms else {}
    return {x: meta.get(x) for x in syms}


def _short(sym: str) -> str:
    return sym.split(".")[0]


def policy(ids: list[str]) -> dict[str, Any]:
    items = []
    with SessionLocal() as s:
        own = mine(s)
        for pid in ids:
            e = s.get(PolicyEvent, pid)
            if e is None or e.status not in ("auto", "confirmed"):
                continue
            hit: dict[str, dict[str, Any]] = {}
            every = False
            for t in e.targets or []:
                if t.get("removed"):
                    continue
                if t.get("industry") == "*":
                    every = True
                    continue
                for sym, ind in own.items():
                    if t.get("symbol") == sym or (t.get("industry") and t["industry"] == ind):
                        prev = hit.get(sym)
                        if prev is None or {"you": 3, "llm": 2}.get(t.get("by"), 1) > {"you": 3, "llm": 2}.get(prev.get("by"), 1):
                            hit[sym] = t
            if not hit and not (every and (e.importance or 0) >= 4):
                continue
            dirs = {t.get("dir") for t in hit.values()}
            way = ("likely positive" if dirs == {"up"} else "likely negative" if dirs == {"down"} else "direction unclear") if hit else ""
            names = ", ".join(_short(x) for x in sorted(hit)) if hit else "every company"
            why = "; ".join(dict.fromkeys(t.get("why") or "" for t in hit.values() if t.get("why")))[:200]
            stage = {"proposed": " (a proposal)", "announced": " (announced, not yet in force)"}.get(e.stage, "")
            text = f"{e.title}{stage} → {names}" + (f": {way}" if way else "") + (f" ({why})" if why else "") + "."
            big = ((e.importance or 0) >= 4 and e.stage != "proposed"
                   and ("up" in dirs or "down" in dirs or any(t.get("by") in ("llm", "you") for t in hit.values())))
            items.append({"kind": "impact", "symbol": None, "inbox": text, "key": f"impact:{e.id}", "tg_level": "big" if big else "routine",
                          "rank": 60 + (e.importance or 0) * 5, "data": {"type": "policy", "id": e.id, "symbols": sorted(hit), "url": e.url},
                          "telegram": f"⚖️ <b>Policy</b> {html.escape(text)}" + (f"\n{html.escape(e.url)}" if e.url else "")})
    return send(items)


def shocks(today: date | None = None) -> dict[str, Any]:
    """Morning check: the latest world shock and the owner's stocks that usually move with it."""
    from .factor_links import SHOCKS, for_symbol, shock_events
    today = today or date.today()
    items = []
    with SessionLocal() as s:
        own = mine(s)
        evs = shock_events(s, today - timedelta(days=8))
    for kind, lst in evs.items():
        for d, mv in lst:
            if (today - d).days > 4:                            # only the last session / week, never old news
                continue
            movers = []
            for sym in own:
                sh = ((for_symbol(sym) or {}).get("shocks") or {}).get(kind) or {}
                if sh.get("clear"):
                    movers.append((sym, sh))
            if not movers:
                continue
            movers.sort(key=lambda x: -abs(x[1]["median"] or 0))
            parts = [f"{_short(sym)} {sh['median'] * 100:+.1f}%" for sym, sh in movers[:6]]
            label = {"us_down": f"The US market fell {abs(mv):.1%}", "oil_up": f"Brent rose {mv:.1%} on the week",
                     "oil_down": f"Brent fell {abs(mv):.1%} on the week", "rupee_weak": f"The rupee weakened {mv:.1%} on the week",
                     "rupee_strong": f"The rupee strengthened {abs(mv):.1%} on the week"}[kind]
            text = (f"{label} ({d:%a %d %b}). Your stocks with a measured habit after {SHOCKS[kind]['label'].lower()} "
                    f"(median next-session move vs the ASPI): {', '.join(parts)}.")
            items.append({"kind": "impact", "symbol": None, "inbox": text, "key": f"impact:shock:{kind}:{d}", "tg_level": "big", "rank": 70,
                          "data": {"type": "shock", "shock": kind, "date": str(d), "symbols": [m[0] for m in movers]},
                          "telegram": f"🌐 <b>World shock</b> {html.escape(text)}"})
    return send(items)
