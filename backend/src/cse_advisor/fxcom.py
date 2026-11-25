"""FX: the rupee against the main currencies, and the commodities that move Sri Lankan companies (FX page).

Daily closes from TradingView's chart feed (the same client and storage as macro.py; USD/LKR, Brent and gold are already
kept there): LKR against EUR, GBP, JPY, CNY, AUD and AED, USD/INR (INR/LKR is worked out from it and USD/LKR: TradingView
has no INR/LKR), and the nearest futures for palm oil, rubber, sugar, wheat and whole milk powder. Monthly: the World
Bank's Colombo tea auction price and coconut oil (drivers.py stores them). Futures are the front contract, so a roll
to the next month can show as a small jump. Display only.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import MacroDaily, SessionLocal

log = logging.getLogger(__name__)

# code -> TradingView symbol, name, unit, and which CSE companies it touches
SERIES: dict[str, dict[str, str]] = {
    "eurlkr": {"symbol": "EURLKR", "exchange": "FX_IDC", "name": "EUR / LKR", "unit": "LKR", "group": "fx", "touches": "Europe-bound exporters (apparel, rubber gloves), tourism from Europe"},
    "gbplkr": {"symbol": "GBPLKR", "exchange": "FX_IDC", "name": "GBP / LKR", "unit": "LKR", "group": "fx", "touches": "UK tourists and apparel buyers"},
    "jpylkr": {"symbol": "JPYLKR", "exchange": "FX_IDC", "name": "JPY / LKR", "unit": "LKR", "group": "fx", "touches": "vehicle imports from Japan (motor trade)"},
    "cnylkr": {"symbol": "CNYLKR", "exchange": "FX_IDC", "name": "CNY / LKR", "unit": "LKR", "group": "fx", "touches": "imported goods and machinery from China"},
    "audlkr": {"symbol": "AUDLKR", "exchange": "FX_IDC", "name": "AUD / LKR", "unit": "LKR", "group": "fx", "touches": "Australian tourists, dairy imports"},
    "aedlkr": {"symbol": "AEDLKR", "exchange": "FX_IDC", "name": "AED / LKR", "unit": "LKR", "group": "fx", "touches": "Gulf workers' remittances (banks)"},
    "usdinr": {"symbol": "USDINR", "exchange": "FX_IDC", "name": "USD / INR", "unit": "INR", "group": "hidden", "touches": ""},
    "palm": {"symbol": "FCPO1!", "exchange": "MYX", "name": "Palm oil (Bursa, front month)", "unit": "MYR/t", "group": "com", "touches": "oil-palm plantations"},
    "rubber_sgx": {"symbol": "TF1!", "exchange": "SGX", "name": "Rubber TSR20 (SGX, front month)", "unit": "US¢/kg", "group": "com", "touches": "rubber plantations; costs for tyre and glove makers"},
    "sugar": {"symbol": "SB1!", "exchange": "ICEUS", "name": "Sugar No.11 (front month)", "unit": "US¢/lb", "group": "com", "touches": "food and beverage makers' costs"},
    "wheat": {"symbol": "ZW1!", "exchange": "CBOT", "name": "Wheat (CBOT, front month)", "unit": "US¢/bu", "group": "com", "touches": "flour millers and bakers' costs"},
    "wmp": {"symbol": "WMP1!", "exchange": "NZX", "name": "Whole milk powder (NZX, front month)", "unit": "USD/t", "group": "com", "touches": "milk powder importers and dairy (LMF)"},
}
# kept by macro.py (daily) and drivers.py (monthly), shown here too
OTHERS: dict[str, dict[str, str]] = {
    "usdlkr": {"name": "USD / LKR", "unit": "LKR", "group": "fx", "touches": "every importer and exporter; the rupee's main rate"},
    "brent": {"name": "Brent crude", "unit": "USD/bbl", "group": "com", "touches": "fuel distributors (LIOC, LLUB), power and transport costs, inflation"},
    "gold": {"name": "Gold", "unit": "USD/oz", "group": "com", "touches": "pawning (gold loans) at banks and finance companies"},
    "wb_tea_col": {"name": "Tea, Colombo auction (monthly)", "unit": "USD/kg", "group": "com", "touches": "tea plantations"},
    "wb_coconut": {"name": "Coconut oil (monthly)", "unit": "USD/t", "group": "com", "touches": "coconut growers and food makers"},
    "wb_rubber": {"name": "Rubber RSS3 (monthly)", "unit": "USD/kg", "group": "com", "touches": "rubber plantations"},
}


def _bars(code: str, n: int) -> list[dict[str, Any]]:
    from . import tv_client
    sp = SERIES[code]
    return tv_client.fetch_bars(sp["symbol"], "1D", n, exchange=sp["exchange"])


def top_up(n: int = 20, fetch: Any = None) -> dict[str, int]:
    """Each series: about 5 years the first time, then the last `n` bars. Network first, then one short write."""
    from .macro import store
    fetch = fetch or _bars
    with SessionLocal() as s:
        have = {c: s.scalar(select(func.count()).select_from(MacroDaily).where(MacroDaily.code == c)) or 0 for c in SERIES}
    got: dict[str, list[dict[str, Any]]] = {}
    for code in SERIES:
        try:
            got[code] = fetch(code, 1300 if have[code] < 200 else n)
        except Exception as exc:  # noqa: BLE001 - one series failing must not stop the others
            log.warning("fx/commodity %s: %s", code, exc)
            got[code] = []
    with SessionLocal.begin() as s:
        return {code: store(s, code, bars) for code, bars in got.items()}


def _pts(s: Session, code: str, since: date) -> list[tuple[date, float]]:
    return [(d, v) for d, v in s.execute(select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == code, MacroDaily.date >= since)
                                         .order_by(MacroDaily.date))]


def _back(pts: list[tuple[date, float]], days: int) -> float | None:
    if not pts:
        return None
    cut = pts[-1][0] - timedelta(days=days)
    old = [v for d, v in pts if d <= cut]
    return old[-1] if old else None


def row(code: str, meta: dict[str, str], pts: list[tuple[date, float]]) -> dict[str, Any] | None:
    if not pts:
        return None
    d, v = pts[-1]
    monthly = code.startswith("wb_")
    chg = {k: (v / b - 1) if (b := _back(pts, days)) else None for k, days in (("d1", 1 if not monthly else 0), ("m1", 28), ("y1", 360))}
    if monthly:
        chg["d1"] = None
    return {"code": code, "name": meta["name"], "unit": meta["unit"], "group": meta["group"], "touches": meta["touches"], "value": v, "date": d,
            **chg, "points": [[str(a), b] for a, b in pts[-260:]] if not monthly else [[str(a), b] for a, b in pts[-36:]]}


def view(s: Session, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    since = today - timedelta(days=4 * 365)
    out: list[dict[str, Any]] = []
    for code, meta in {**OTHERS, **SERIES}.items():
        if meta["group"] == "hidden":
            continue
        r = row(code, meta, _pts(s, code, since))
        if r:
            out.append(r)
    usd_lkr, usd_inr = _pts(s, "usdlkr", since), dict(_pts(s, "usdinr", since))
    inr = [(d, v / usd_inr[d]) for d, v in usd_lkr if usd_inr.get(d)]
    r = row("inrlkr", {"name": "INR / LKR (from USD rates)", "unit": "LKR", "group": "fx", "touches": "imports from India, Indian tourists"}, inr)
    if r:
        out.append(r)
    order = ["usdlkr", "eurlkr", "gbplkr", "inrlkr", "cnylkr", "jpylkr", "audlkr", "aedlkr"]
    fx = sorted([x for x in out if x["group"] == "fx"], key=lambda x: order.index(x["code"]) if x["code"] in order else 99)
    return {"fx": fx, "commodities": [x for x in out if x["group"] == "com"]}
