"""Breakout alerts to the inbox, the phone and Telegram, by priority.

High priority (a break with a volume spike, a fake-out or failure on your stocks): its own Telegram message at once
(never batched into the digest) and a loud phone notification that stays on screen. Normal (a heads-up, a break without
volume, the liquid market's smaller breaks): the inbox, and a quiet phone notification.

Rules (UserAlert kind "breakout"): symbol "@lists" = your lists and holdings (and the GLB stocks you follow), "*" = every
watched stock (adds the liquid market). params: stages (list), telegram ("high" | "all" | "none").
"""
from __future__ import annotations

import html
import logging
from typing import Any

from sqlalchemy import select

from ..db import Preference, SessionLocal, UserAlert

log = logging.getLogger(__name__)
KIND = "breakout"
STAGES = ("setup", "break", "break_novol", "confirmed", "weak", "fakeout", "failed")
# "weak": a TJR structure level the close went beyond on a weak candle (no displacement): not a BoS yet. It is part of
# the close's verdict, so a rule that asks for "confirmed" gets it too.
DEFAULT_KEY = "breakout_default_rules_made"

# the look shared with the app (frontend/src/alerts/breakoutStyle.ts): an emoji set used nowhere else
ICON = {("break", "up"): "🚨🟢 ⚡▲", ("break", "down"): "🚨🔴 ⚡▼", ("break_novol", "up"): "⚡▲", ("break_novol", "down"): "⚡▼",
        ("confirmed", "up"): "✅▲", ("confirmed", "down"): "✅▼", ("setup", "up"): "👀", ("setup", "down"): "👀",
        ("weak", "up"): "〰️▲", ("weak", "down"): "〰️▼",
        ("fakeout", "up"): "⚠️", ("fakeout", "down"): "⚠️", ("failed", "up"): "⚠️", ("failed", "down"): "⚠️"}


def label(stage: str, direction: str, kind: str) -> str:
    smc = kind in ("bos", "choch")
    word = {"bos": "BoS", "choch": "CHoCH"}.get(kind, "")
    if stage in ("break", "break_novol"):
        base = (f"{word} {'UP' if direction == 'up' else 'DOWN'}" if smc else "BREAKOUT" if direction == "up" else "BREAKDOWN")
        return base + (" (no volume yet)" if stage == "break_novol" else "")
    return {"setup": "SETUP: near a level", "confirmed": f"CONFIRMED on the close{' · ' + word if smc else ''}",
            "weak": f"WEAK CLOSE: not a {word or 'break'} yet",
            "fakeout": "FAKE-OUT: closed back inside", "failed": "FAILED BREAKOUT"}[stage]


def ensure_default_rules() -> None:
    """Once: the Telegram owner gets two rules, their stocks (every stage; Telegram for high priority) and the liquid
    market (breaks and confirmations only)."""
    from .. import accounts
    with SessionLocal.begin() as s:
        if s.get(Preference, DEFAULT_KEY) is not None:
            return
        owner = accounts.telegram_owner(s)
        have = {r.symbol for r in s.scalars(select(UserAlert).where(UserAlert.user_id == owner, UserAlert.kind == KIND))}
        if "@lists" not in have:
            s.add(UserAlert(user_id=owner, symbol="@lists", kind=KIND, params={"stages": list(STAGES), "telegram": "high"}, once=False, active=True))
        if "*" not in have:
            s.add(UserAlert(user_id=owner, symbol="*", kind=KIND, params={"stages": ["break", "confirmed", "fakeout", "failed"], "telegram": "high"},
                            once=False, active=True))
        s.add(Preference(key=DEFAULT_KEY, value=True))


def _matches(s: Any, rule: UserAlert, item: dict[str, Any], mine_cache: dict[str, set[str]]) -> bool:
    from .. import accounts
    wanted = (rule.params or {}).get("stages") or STAGES
    if item["stage"] not in wanted and not (item["stage"] == "weak" and "confirmed" in wanted):
        return False
    if rule.symbol == "*":
        return True
    if rule.symbol == "@lists":
        if item.get("market") == "glb":
            return True                                  # the GLB stocks are the ones you chose to follow
        if rule.user_id not in mine_cache:
            mine_cache[rule.user_id] = accounts.user_symbols(s, rule.user_id)
        return item["symbol"] in mine_cache[rule.user_id]
    return rule.symbol == item["symbol"]


def send(items: list[dict[str, Any]]) -> dict[str, int]:
    """items: [{symbol, market, stage, dir, kind, priority, inbox, telegram, key, data}]."""
    from .. import accounts, alerts, notify, telegram_bot
    if not items:
        return {"events": 0, "telegram": 0, "push": 0}
    ensure_default_rules()
    out = {"events": 0, "telegram": 0, "push": 0}
    with SessionLocal() as s:
        rules = list(s.scalars(select(UserAlert).where(UserAlert.kind == KIND, UserAlert.active.is_(True))))
        owner = accounts.telegram_owner(s)
    loud, quiet = [], []
    mine: dict[str, set[str]] = {}
    for it in items:
        to_owner, tg_mode = False, "none"
        with SessionLocal.begin() as s:
            for rule in rules:
                if not _matches(s, rule, it, mine):
                    continue
                ev = alerts._emit(s, rule.user_id, it["symbol"], KIND, it["inbox"], it["key"], rule.id,
                                  data={**(it.get("data") or {}), "priority": it["priority"], "stage": it["stage"], "dir": it["dir"]})
                if ev is None:
                    continue
                out["events"] += 1
                if rule.user_id == owner:
                    to_owner = True
                    p = (rule.params or {}).get("telegram", "high")
                    tg_mode = p if (p == "all" or tg_mode == "none") else tg_mode
        if not to_owner:
            continue
        if it["priority"] == "high" and tg_mode in ("high", "all"):
            loud.append(it)
        elif tg_mode == "all":
            loud.append({**it, "quiet_tg": True})
        else:
            quiet.append(it)
    for it in loud:                                      # one message each: a high-priority alert is never folded into another
        try:
            telegram_bot.send_text(it["telegram"], urgent=not it.get("quiet_tg"))
            out["telegram"] += 1
        except Exception as exc:                         # noqa: BLE001
            log.warning("breakout telegram: %s", exc)
    if quiet:
        try:
            with SessionLocal() as s:
                subs = notify.owner_subs(s)
            if subs:
                for it in quiet[:5]:
                    title, body = notify.plain(it["telegram"])
                    notify.push(subs, title, body, url=f"/stock/{it['symbol']}" if it.get("market") != "glb" else f"/global/{it['symbol']}")
                    out["push"] += 1
        except Exception as exc:                         # noqa: BLE001
            log.warning("breakout push: %s", exc)
    return out


def tg_text(it: dict[str, Any]) -> str:
    t = it["symbol"].split(".")[0] if it.get("market") != "glb" else it["symbol"].split(":")[-1]
    head = f"{ICON.get((it['stage'], it['dir']), '⚡')} <b>{html.escape(label(it['stage'], it['dir'], it['kind']))} · {html.escape(t)}</b>"
    if it.get("market") == "glb":                      # a world stock: said first, so it is never taken for a CSE one
        head = f"{world_tag(it['symbol'])}\n{head}"
    return head + "\n" + html.escape(it["inbox"])


def world_tag(symbol: str | None) -> str:
    """'🌍 WORLD · NASDAQ': the first line of every world (GLB) alert on Telegram and the phone (4 Dec 2026)."""
    exch = symbol.split(":")[0] if symbol and ":" in symbol else None
    return "🌍 <b>WORLD</b>" + (f" · {html.escape(exch)}" if exch else "")
