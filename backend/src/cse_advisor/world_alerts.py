"""Alerts for world stocks and IPOs: new results, big moves, IPO stages.

Each is an alert rule (alerts.KINDS world_results / world_move / ipo) with symbol "*" (every GLB stock / every IPO the
app follows) or one GLB stock. An event goes to the inbox of every account whose rule matches (once: the `key`), and the
Telegram owner gets one grouped message per batch when the rule's `telegram` setting is on. The owner is given three rules
the first time (world results and IPOs to Telegram, big moves to the inbox only); deleting them is respected.
"""
from __future__ import annotations

import html
import logging
from datetime import datetime
from typing import Any

from sqlalchemy import select

from .db import Preference, SessionLocal, UserAlert

log = logging.getLogger(__name__)
DEFAULT_KEY = "world_default_rules_made"
WORLD_KINDS = ("world_results", "world_move", "ipo")
DEFAULTS = (("world_results", {"telegram": True}), ("ipo", {"telegram": True}), ("world_move", {"telegram": False}))


def ensure_default_rules() -> None:
    from . import accounts
    with SessionLocal.begin() as s:
        if s.get(Preference, DEFAULT_KEY) is not None:
            return
        owner = accounts.telegram_owner(s)
        have = set(s.scalars(select(UserAlert.kind).where(UserAlert.user_id == owner, UserAlert.kind.in_(WORLD_KINDS))))
        for kind, params in DEFAULTS:
            if kind not in have:
                s.add(UserAlert(user_id=owner, symbol="*", kind=kind, params=dict(params)))
        s.add(Preference(key=DEFAULT_KEY, value=True))


V2_KEY = "world_defaults_v2"


def ensure_v2_rules() -> None:
    """Once (the user's choice after the NVDA +34% day, 23 Nov 2026): big intraday moves and major news reach Telegram.
    The owner's world_move rule gets Telegram on (level alerts only; the nightly recap stays in the inbox) and a
    world_news rule is added."""
    from . import accounts
    ensure_default_rules()
    with SessionLocal.begin() as s:
        if s.get(Preference, V2_KEY) is not None:
            return
        owner = accounts.telegram_owner(s)
        for r in s.scalars(select(UserAlert).where(UserAlert.user_id == owner, UserAlert.kind == "world_move", UserAlert.symbol == "*")):
            r.params = {**(r.params or {}), "telegram": True}
        if s.scalar(select(UserAlert.id).where(UserAlert.user_id == owner, UserAlert.kind == "world_news")) is None:
            s.add(UserAlert(user_id=owner, symbol="*", kind="world_news", params={"telegram": True}))
        s.add(Preference(key=V2_KEY, value=True))


def _matches(rule: UserAlert, symbol: str | None) -> bool:
    return rule.symbol == "*" or (symbol is not None and rule.symbol == symbol)


TG_LEVELS = {"all": ("decision", "big", "routine"), "big": ("decision", "big"), "decisions": ("decision",), "none": ()}


def wants_telegram(rule: UserAlert, item: dict[str, Any]) -> bool:
    """A rule's `telegram` setting: yes/no for world and IPO alerts; for rates also a level (big = decisions + big moves).
    An item with a `tg_level` (decision | big | routine) is checked against it."""
    p = (rule.params or {}).get("telegram", True)
    lvl = item.get("tg_level")
    if lvl is None:
        return p not in (False, "no", "none")
    mode = p if isinstance(p, str) else ("big" if p else "none")
    return lvl in TG_LEVELS.get(mode, TG_LEVELS["big"])


def emit_many(items: list[dict[str, Any]], head: str | None = None) -> dict[str, Any]:
    """items: [{kind, symbol, inbox, key, data, telegram}]. Inbox events for every matching rule, then one Telegram
    message to the owner with the new ones whose rule has Telegram on (best first by `rank` when given)."""
    from . import accounts, alerts, telegram_bot
    if not items:
        return {"events": 0, "telegram": 0}
    ensure_v2_rules()
    kinds = {i["kind"] for i in items}
    with SessionLocal() as s:
        rules = list(s.scalars(select(UserAlert).where(UserAlert.kind.in_(kinds), UserAlert.active.is_(True))))
        owner = accounts.telegram_owner(s)
    events, tg = 0, []
    for it in items:
        to_tg = False
        with SessionLocal.begin() as s:
            for rule in rules:
                if rule.kind != it["kind"] or not _matches(rule, it.get("symbol")):
                    continue
                ev = alerts._emit(s, rule.user_id, it.get("symbol"), it["kind"], it["inbox"], it["key"], rule.id, data=it.get("data"))
                if ev is None:
                    continue
                events += 1
                rr = s.get(UserAlert, rule.id)
                rr.last_fired, rr.fired_count = datetime.utcnow(), (rr.fired_count or 0) + 1
                to_tg |= rule.user_id == owner and wants_telegram(rule, it)
        if to_tg:
            tg.append(it)
    sent = 0
    if tg and telegram_bot.enabled():
        tg.sort(key=lambda x: -(x.get("rank") or 0))
        top = (head.format(n=len(tg)) + "\n\n") if head and len(tg) > 1 else ""
        try:
            from .breakouts.deliver import world_tag     # every world alert starts with the same label as world breakouts
            body = "\n\n".join((f"{world_tag(x.get('symbol'))}\n" if not top else "")
                                 + (x.get("telegram") or html.escape(f"{x.get('symbol') or ''} {x['inbox']}")) for x in tg)
            telegram_bot.send_text((f"{world_tag(None)}\n" + top if top else "") + body)
            sent = len(tg)
        except Exception as exc:  # noqa: BLE001
            log.warning("world alert telegram: %s", exc)
    return {"events": events, "telegram": sent}
