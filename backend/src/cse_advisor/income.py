"""PORT income and performance for one account: the dividends it received (from every company's announced dividends
and the shares it held before each XD date), profit by month and year, and an optional cash balance.

Shares held for a dividend: bought before the XD date and not sold before it (a sale on or after the XD date keeps the
dividend). A part sale is stored as its own closed row (position_ops.close_position), so the rows add up correctly.
Dividends are shown after the withholding tax (settings dividends.dividend_tax_pct, 15%); a row can be marked as not
received, or its amount corrected. Fees: costs.brokerage_pct_per_side on each buy and sale, as on PORT.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import dividends as D
from .config import settings
from .db import CashMove, DividendReceipt, Position


def fee() -> float:
    return float(settings()["costs"]["brokerage_pct_per_side"]) / 100


def tax() -> float:
    return float(D.cfg()["dividend_tax_pct"]) / 100


def _positions(s: Session, uid: str) -> list[Position]:
    return list(s.scalars(select(Position).where(Position.user_id == uid).order_by(Position.entry_date, Position.id)))


def held_on(pos: list[Position], symbol: str, xd: date) -> int:
    """Shares of `symbol` entitled to a dividend with this XD date."""
    return sum(int(p.quantity) for p in pos if p.symbol == symbol and p.entry_date < xd and not (p.closed and p.exit_date and p.exit_date < xd))


def shares_on_xd(s: Session, uid: str) -> dict[str, dict[date, int]]:
    pos = _positions(s, uid)
    out: dict[str, dict[date, int]] = {}
    for sym in {p.symbol for p in pos}:
        first = min(p.entry_date for p in pos if p.symbol == sym)
        for d in D.cash_dividends(s, sym, since=first):
            q = held_on(pos, sym, d["xd"])
            if q:
                out.setdefault(sym, {})[d["xd"]] = q
    return out


def ledger(s: Session, uid: str, today: date | None = None) -> list[dict[str, Any]]:
    """Every dividend this account was entitled to, newest first: gross, tax, net, and paid / expected / not received."""
    today = today or date.today()
    pos = _positions(s, uid)
    notes = {(r.symbol, r.xd): r for r in s.scalars(select(DividendReceipt).where(DividendReceipt.user_id == uid))}
    t = tax()
    rows = []
    for sym in sorted({p.symbol for p in pos}):
        first = min(p.entry_date for p in pos if p.symbol == sym)
        for d in D.cash_dividends(s, sym, since=first):
            q = held_on(pos, sym, d["xd"])
            if not q:
                continue
            gross = q * d["dps"]
            note = notes.get((sym, d["xd"]))
            paid_day = d["payment"] or d["xd"]
            status = note.status if note else ("paid" if paid_day <= today else "expected")
            net = 0.0 if status == "not_received" else (note.amount if note and note.amount is not None else gross * (1 - t))
            rows.append({"symbol": sym, "xd": d["xd"], "payment": d["payment"], "dps": d["dps"], "label": d["label"], "shares": q,
                         "gross": round(gross, 2), "tax": round(gross * t, 2), "net": round(net, 2), "status": status,
                         "edited": note is not None})
    return sorted(rows, key=lambda r: (r["payment"] or r["xd"]), reverse=True)


def _month(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


def profit(s: Session, uid: str, today: date | None = None, led: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Realised profit (by the month of each sale, after fees both ways), dividends received (by payment month), and the
    unrealised profit of what is held now at the latest close."""
    today = today or date.today()
    f = fee()
    pos = _positions(s, uid)
    led = led if led is not None else ledger(s, uid, today)
    months: dict[str, dict[str, float]] = defaultdict(lambda: {"realised": 0.0, "dividends": 0.0})
    for p in pos:
        if p.closed and p.exit_date and p.exit_price:
            months[_month(p.exit_date)]["realised"] += p.quantity * (p.exit_price * (1 - f) - p.entry_price * (1 + f))
    for r in led:
        if r["status"] in ("paid", "received"):
            months[_month(r["payment"] or r["xd"])]["dividends"] += r["net"]
    px = D.last_closes(s, sorted({p.symbol for p in pos if not p.closed}))
    unreal, cost = 0.0, 0.0
    for p in pos:
        if not p.closed and p.symbol in px:
            unreal += p.quantity * (px[p.symbol][1] * (1 - f) - p.entry_price * (1 + f))
            cost += p.quantity * p.entry_price * (1 + f)
    years: dict[str, dict[str, float]] = defaultdict(lambda: {"realised": 0.0, "dividends": 0.0})
    for m, v in months.items():
        for k in ("realised", "dividends"):
            years[m[:4]][k] += v[k]
    def rows(d: dict[str, dict[str, float]]) -> list[dict[str, Any]]:
        return [{"period": k, "realised": round(v["realised"], 2), "dividends": round(v["dividends"], 2),
                 "total": round(v["realised"] + v["dividends"], 2)} for k, v in sorted(d.items(), reverse=True)]
    return {"months": rows(months)[:24], "years": rows(years), "unrealised": round(unreal, 2), "open_cost": round(cost, 2)}


def cash(s: Session, uid: str, today: date | None = None, led: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """Only once a deposit is recorded: deposits - withdrawals - buys (with fees) + sales (after fees) + dividends
    received, counting trades and dividends from the first recorded deposit on."""
    moves = list(s.scalars(select(CashMove).where(CashMove.user_id == uid).order_by(CashMove.date, CashMove.id)))
    if not moves:
        return None
    today = today or date.today()
    start = moves[0].date
    f = fee()
    dep = sum(m.amount for m in moves if m.kind == "deposit")
    wd = sum(m.amount for m in moves if m.kind == "withdrawal")
    buys = sales = 0.0
    for p in _positions(s, uid):
        if p.entry_date >= start:
            buys += p.quantity * p.entry_price * (1 + f)
        if p.closed and p.exit_date and p.exit_price and p.exit_date >= start:
            sales += p.quantity * p.exit_price * (1 - f)
    led = led if led is not None else ledger(s, uid, today)
    divs = sum(r["net"] for r in led if r["status"] in ("paid", "received") and (r["payment"] or r["xd"]) >= start)
    return {"since": str(start), "deposits": round(dep, 2), "withdrawals": round(wd, 2), "buys": round(buys, 2), "sales": round(sales, 2),
            "dividends": round(divs, 2), "balance": round(dep - wd - buys + sales + divs, 2),
            "moves": [{"id": m.id, "date": str(m.date), "kind": m.kind, "amount": m.amount, "note": m.note} for m in reversed(moves)]}


def summary(s: Session, uid: str, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    led = ledger(s, uid, today)
    got = [r for r in led if r["status"] in ("paid", "received")]
    year = str(today.year)
    return {"ledger": led, "profit": profit(s, uid, today, led), "cash": cash(s, uid, today, led),
            "totals": {"this_year": round(sum(r["net"] for r in got if str(r["payment"] or r["xd"])[:4] == year), 2),
                       "last_12m": round(sum(r["net"] for r in got if (today - (r["payment"] or r["xd"])).days <= 365), 2),
                       "all_time": round(sum(r["net"] for r in got), 2),
                       "expected": round(sum(r["net"] for r in led if r["status"] == "expected"), 2)},
            "tax_pct": tax() * 100, "fee_pct_per_side": fee() * 100}
