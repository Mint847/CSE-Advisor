"""PARK: where to keep money for a while, compared after tax and after inflation, for an amount and a period you choose.

- T-bills (3, 6, 12 months: the latest auction yields) and a Treasury bond for 3 years (today's quoted curve at 3
  years). Interest on them is tax-free for individuals (Inland Revenue PN/IT/2024-03; settings rates.signals.tbill_tax_pct).
- Bank fixed deposits: the rates you type in for your banks (saved per account); interest has 10% withholding tax
  (settings park.fd_tax_pct). The app has no free source for banks' FD rates, so it shows none until you add yours.
- Dividend shares: the CSE's market dividend yield, and your portfolio's, after the 15% dividend tax; the share price
  can move either way, so only the dividend is counted.
- A unit trust / money-market fund: the yield you type in (after the fund's fees).
The money at the end: simple interest up to a year (bills and FDs pay that way), compounded yearly beyond. Real return:
after the latest CCPI inflation. Figures to compare, not advice.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from . import lk_rates as L
from .config import settings
from .db import MarketDaily, UserPref

PREF_KEY = "park_rates"
TENORS = (3, 6, 12, 36)


def cfg() -> dict[str, Any]:
    from .rates_outlook import cfg as rcfg
    r = rcfg()
    return {"fd_tax_pct": 10.0, "tbill_tax_pct": float(r["tbill_tax_pct"]), "dividend_tax_pct": float(r["dividend_tax_pct"]),
            **(settings().get("park") or {})}


def end_value(amount: float, rate_pct: float, months: int) -> float:
    r = rate_pct / 100
    return amount * (1 + r * months / 12) if months <= 12 else amount * (1 + r) ** (months / 12)


def real_rate(net_pct: float, cpi_pct: float | None) -> float | None:
    return None if cpi_pct is None else ((1 + net_pct / 100) / (1 + cpi_pct / 100) - 1) * 100


def saved_rates(s: Session, uid: str) -> dict[str, Any]:
    p = s.get(UserPref, (uid, PREF_KEY))
    v = p.value if p and isinstance(p.value, dict) else {}
    return {"fd": [x for x in v.get("fd") or [] if isinstance(x, dict)], "fund": v.get("fund")}


def _gov(s: Session, months: int) -> tuple[str, float, str] | None:
    if months <= 12:
        tenor = 3 if months <= 3 else 6 if months <= 6 else 12
        v = L.last(s, L.BILLS[tenor])
        return (f"{tenor}-month T-bill", v[1], f"auction {v[0]}") if v else None
    cur = L.curve(s)
    if cur:
        y = L.interpolate(cur["points"], months / 12)
        if y is not None:
            return (f"{months // 12}-year Treasury bond", y, f"dealer quote {cur['date']}")
    v = L.last(s, L.BILLS[12])
    return ("12-month T-bill, rolled over", v[1], f"auction {v[0]} (no bond quote at this term)") if v else None


def compare(s: Session, uid: str, amount: float, months: int) -> dict[str, Any]:
    from .rates_outlook import portfolio_yield
    k = cfg()
    cpi = L.last(s, L.CPI)
    cpi_v = cpi[1] if cpi else None
    mine = saved_rates(s, uid)
    rows: list[dict[str, Any]] = []

    def add(kind: str, label: str, rate: float | None, tax_pct: float, source: str, risk: str, access: str, extra: str | None = None) -> None:
        if rate is None:
            return
        net = rate * (1 - tax_pct / 100)
        rows.append({"kind": kind, "label": label, "rate": round(rate, 3), "tax_pct": tax_pct, "net": round(net, 3),
                     "end": round(end_value(amount, net, months), 2), "gain": round(end_value(amount, net, months) - amount, 2),
                     "real": None if cpi_v is None else round(real_rate(net, cpi_v), 2), "source": source, "risk": risk, "access": access, "note": extra})

    g = _gov(s, months)
    if g:
        add("gov", g[0], g[1], k["tbill_tax_pct"], g[2], "Government of Sri Lanka: the lowest risk in rupees",
            "sell through a primary dealer before maturity at the market price" if months > 12 else "held to maturity; dealers buy them back early at the market rate")
    for fd in mine["fd"]:
        try:
            m, rate = int(fd.get("months")), float(fd.get("rate"))
        except (TypeError, ValueError):
            continue
        if m == months or (months == 36 and m >= 24):
            add("fd", f"{fd.get('bank') or 'Bank'} fixed deposit ({m} months)", rate, k["fd_tax_pct"], "your rate",
                "the bank (the CBSL's deposit insurance scheme covers deposits up to a limit per bank)", "breaking it early usually cuts the interest")
    md = s.query(MarketDaily).filter(MarketDaily.dy.isnot(None)).order_by(MarketDaily.date.desc()).first()
    if md:
        add("shares", "Dividend shares (the CSE's average)", md.dy, k["dividend_tax_pct"], f"CSE dividend yield {md.date}",
            "share prices can fall (or rise) much more than the dividend", "sell any trading day (T+2 settlement)",
            "only the dividend is counted, not any change in the share price")
    py = portfolio_yield(s, uid, date.today())
    if py and py.get("yield"):
        add("mine", "Your portfolio's dividends", py["yield"], k["dividend_tax_pct"], "last 12 months' dividends ÷ today's value",
            "your shares' prices move", "sell any trading day", "only the dividend is counted")
    if mine.get("fund"):
        try:
            add("fund", "Unit trust / money-market fund", float(mine["fund"]), 0.0, "your rate (after the fund's fees)",
                "the fund's holdings (usually bills, deposits, corporate debt)", "usually redeemable within a few days")
        except (TypeError, ValueError):
            pass
    rows.sort(key=lambda r: -r["net"])
    return {"amount": amount, "months": months, "rows": rows, "cpi": cpi_v, "cpi_date": str(cpi[0]) if cpi else None,
            "saved": mine, "fd_tax_pct": k["fd_tax_pct"], "tenors": list(TENORS),
            "missing_fd": not any(r["kind"] == "fd" for r in rows)}
