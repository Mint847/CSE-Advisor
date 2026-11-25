"""Claude API use across the app (the morning brief, Ask AI, the news reader): one client, every call's tokens and cost
recorded in llm_usage, and a monthly spending cap (settings llm.monthly_cap_usd, default USD 5). At the cap every AI
feature stops until the next month (the brief falls back to its rules part); the cap is checked before each call, so
the last call of a month can go slightly over.

The key: ANTHROPIC_API_KEY in backend/.env (or an `ant auth login` profile). Without it, AI is simply off.
Prices are USD per million tokens (Anthropic's list prices, Nov 2026); cache writes cost 1.25x the input price.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Any

from sqlalchemy import func, select

from .config import settings
from .db import LlmUsage, SessionLocal

log = logging.getLogger(__name__)
# model -> (input, output, cache read) USD per million tokens
PRICES: dict[str, tuple[float, float, float]] = {
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
}


class CapReached(Exception):
    pass


class Off(Exception):
    pass


def cfg() -> dict[str, Any]:
    return {"enabled": False, "monthly_cap_usd": 5.0, "brief_model": "claude-haiku-5-5", "ask_model": "claude-sonnet-5-5",
            "ask_effort": "medium", "ask_max_rounds": 8, **(settings().get("llm") or {})}


def has_key() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def client() -> Any:
    import anthropic                      # optional dependency: pip install -e ".[llm]"
    return anthropic.Anthropic(max_retries=2, timeout=120.0)


def cost(model: str, usage: Any) -> float:
    """USD for one response's usage (input, output, cache reads and writes)."""
    pin, pout, pread = PRICES.get(model, PRICES["claude-sonnet-5-5"])
    get = (lambda k: int(getattr(usage, k, 0) or 0)) if not isinstance(usage, dict) else (lambda k: int(usage.get(k) or 0))
    return (get("input_tokens") * pin + get("output_tokens") * pout + get("cache_read_input_tokens") * pread
            + get("cache_creation_input_tokens") * pin * 1.25) / 1e6


def month_spend(now: datetime | None = None) -> float:
    now = now or datetime.utcnow()
    start = datetime(now.year, now.month, 1)
    with SessionLocal() as s:
        return float(s.scalar(select(func.coalesce(func.sum(LlmUsage.cost_usd), 0.0)).where(LlmUsage.at >= start)) or 0.0)


def status() -> dict[str, Any]:
    c = cfg()
    spent = month_spend()
    cap = float(c["monthly_cap_usd"])
    ready = has_key()
    return {"key": ready, "cap_usd": cap, "spent_usd": round(spent, 4), "left_usd": round(max(0.0, cap - spent), 4),
            "on": ready and spent < cap, "brief_model": c["brief_model"], "ask_model": c["ask_model"],
            "why_off": None if ready and spent < cap else ("no API key (ANTHROPIC_API_KEY in backend/.env)" if not ready else f"this month's cap of USD {cap:g} is reached")}


def check() -> None:
    """Raise Off / CapReached before a call that would cost money."""
    if not has_key():
        raise Off("No Claude API key: add ANTHROPIC_API_KEY to backend/.env to switch AI on.")
    c = cfg()
    if month_spend() >= float(c["monthly_cap_usd"]):
        raise CapReached(f"This month's AI spending cap (USD {float(c['monthly_cap_usd']):g}) is reached; AI is off until the 1st.")


def _row(purpose: str, model: str, usage: Any, user_id: str | None) -> LlmUsage:
    get = (lambda k: int(getattr(usage, k, 0) or 0)) if not isinstance(usage, dict) else (lambda k: int(usage.get(k) or 0))
    return LlmUsage(purpose=purpose, model=model, user_id=user_id, input_tokens=get("input_tokens"), output_tokens=get("output_tokens"),
                    cache_read=get("cache_read_input_tokens"), cache_write=get("cache_creation_input_tokens"), cost_usd=cost(model, usage))


def record(purpose: str, model: str, usage: Any, user_id: str | None = None) -> float:
    """Record one call in its own short transaction (call it with no other write open)."""
    row = _row(purpose, model, usage, user_id)
    with SessionLocal.begin() as s:
        s.add(row)
    return row.cost_usd


def record_in(s: Any, purpose: str, model: str, usage: Any, user_id: str | None = None) -> float:
    """Record one call in the caller's own session (for code already inside a write, e.g. the news reader)."""
    row = _row(purpose, model, usage, user_id)
    s.add(row)
    return row.cost_usd
