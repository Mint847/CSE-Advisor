"""Nightly snapshot of every listed company's intrinsic value and cash flow reading (intrinsic_values table): the screener's
"IV MoS %" and "FCF yield" columns read it, and so will the value study. Display only."""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import EarningsCompany, IntrinsicValue, ListedMeta, SessionLocal

log = logging.getLogger(__name__)
BACKGROUND = True                 # tests switch this off (no threads, no downloads)


def snapshot_one(s: Session, symbol: str, today: date | None = None) -> IntrinsicValue | None:
    from .analysis import cashflow as CF
    from .analysis.intrinsic import intrinsic
    today = today or date.today()
    v = intrinsic(s, symbol)
    c = CF.reading(s, symbol, v.get("price"))
    if not v.get("available") and not c.get("available"):
        return None
    row = s.scalar(select(IntrinsicValue).where(IntrinsicValue.symbol == symbol, IntrinsicValue.date == today))
    if row is None:
        row = IntrinsicValue(symbol=symbol, date=today)
        s.add(row)
    row.price, row.base, row.bear, row.bull = v.get("price"), v.get("base"), v.get("bear"), v.get("bull")
    row.mos = (v["mos_pct"] / 100) if v.get("mos_pct") is not None else None
    row.model, row.profile, row.grade = v.get("main_model"), v.get("profile"), v.get("grade")
    row.stage = (c.get("stage") or {}).get("key")
    row.fcf_yield = (c.get("ratios") or {}).get("fcf_yield_pct")
    row.implied_growth = (v.get("implied") or {}).get("pct") if (v.get("implied") or {}).get("what", "").startswith("growth") else None
    row.detail = {"overall": (c.get("overall") or {}).get("label"), "weights": v.get("weights"), "ke_pct": (v.get("inputs") or {}).get("ke_pct")}
    return row


def snapshot_all(symbols: list[str] | None = None) -> dict[str, Any]:
    """Every company TradingView lists (or `symbols`): one row each per day."""
    with SessionLocal() as s:
        syms = symbols or sorted({x for (x,) in s.execute(select(ListedMeta.symbol))} | {x for (x,) in s.execute(select(EarningsCompany.symbol))})
    done = failed = 0
    for sym in syms:
        try:
            with SessionLocal.begin() as s:
                if snapshot_one(s, sym) is not None:
                    done += 1
        except Exception as exc:                          # one company's odd figures never stop the rest
            failed += 1
            log.debug("intrinsic snapshot failed for %s: %s", sym, exc)
    return {"stored": done, "failed": failed, "of": len(syms)}


def latest_map(s: Session) -> dict[str, IntrinsicValue]:
    """The newest snapshot per company."""
    out: dict[str, IntrinsicValue] = {}
    for r in s.scalars(select(IntrinsicValue).order_by(IntrinsicValue.date)):
        out[r.symbol] = r
    return out


def on_add(symbol: str) -> None:
    """A stock was just added: read its recent statements' cash flow pages and value it, in the background."""
    if not BACKGROUND:
        return
    from . import setup_queue                             # one step at a time with every other stock being added
    setup_queue.add("cashflow", symbol)
