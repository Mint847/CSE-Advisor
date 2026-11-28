"""DRV: the outside figures that move particular CSE sectors, each beside its sector, with how they have moved together.

The drivers (monthly):
- tourist arrivals, car registrations, exports, imports, trade balance: TradingView economics (LKTA, LKCAR, LKEXP,
  LKIMP, LKBOT), CBSL / SLTDA figures;
- worker remittances: EconomyNext's monthly report headline ("worker remittances up 3.3-pct to US$735.6mn in Oct");
- Colombo tea auction, rubber (RSS3), coconut oil, palm oil: the World Bank's monthly commodity prices (its "Pink
  Sheet" spreadsheet, linked from worldbank.org/en/research/commodity-markets; read again when a new one is posted);
- Brent crude and whole milk powder: month-end of the daily closes (macro.py, fxcom.py).

The sectors: an equal-weighted basket of the companies in a TradingView industry (or a named list), from the CSE's
daily closes since 2012; the S&P/CSE sector indices themselves have no history the app can read.

The link: the correlation of the driver's change (on the month, or on the same month a year before for seasonal ones
like tourist arrivals) with the basket's return the same month and the next month, with n; "clear" only when |r| is
at least 2/sqrt(n). A record of the past, not a forecast. No engine uses any of it.
"""
from __future__ import annotations

import io
import logging
import math
import re
import time
from datetime import date, datetime, timedelta
from typing import Any

import httpx
import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import ListedMeta, MacroDaily, MarketClose, Preference, SessionLocal

log = logging.getLogger(__name__)
UA = {"User-Agent": "CSE Advisor personal tool"}
TV_MONTHLY = {"LKTA": "lk_tourists", "LKCAR": "lk_cars", "LKEXP": "lk_exports", "LKIMP": "lk_imports", "LKBOT": "lk_trade_bal"}
WB_PAGE = "https://www.worldbank.org/en/research/commodity-markets"
WB_COLS = {"Tea, Colombo": "wb_tea_col", "Rubber, RSS3": "wb_rubber", "Coconut oil": "wb_coconut", "Palm oil": "wb_palm"}
WB_KEY = "drivers_wb_url"
REMIT_KEY = "drivers_remit_backfilled"
MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}

DRIVERS: list[dict[str, Any]] = [
    {"id": "tea", "label": "Colombo tea auction price", "code": "wb_tea_col", "unit": "USD/kg", "change": "mom",
     "basket": {"industries": ["Agricultural Commodities/Milling"]}, "basket_label": "Plantations", "phrase": "the Colombo tea auction price",
     "why": "tea is most of what the plantation companies sell"},
    {"id": "rubber", "label": "Rubber price (RSS3)", "code": "wb_rubber", "unit": "USD/kg", "change": "mom",
     "basket": {"industries": ["Agricultural Commodities/Milling"]}, "basket_label": "Plantations", "phrase": "the rubber price", "why": "low-country plantations grow rubber"},
    {"id": "tourists", "label": "Tourist arrivals", "code": "lk_tourists", "unit": "arrivals", "change": "yoy",
     "basket": {"industries": ["Hotels/Resorts/Cruise lines"]}, "basket_label": "Hotels", "phrase": "tourist arrivals", "why": "hotel occupancy and rates follow arrivals"},
    {"id": "cars", "label": "Car registrations", "code": "lk_cars", "unit": "cars", "change": "yoy",
     "basket": {"symbols": ["DIMO.N0000", "UML.N0000", "SMOT.N0000", "AUTO.N0000", "ASHO.N0000", "TYRE.N0000"]}, "basket_label": "Motor trade", "phrase": "car registrations",
     "why": "vehicle sales, service and tyres follow new registrations"},
    {"id": "remit", "label": "Worker remittances", "code": "lk_remit", "unit": "USD mn", "change": "yoy",
     "basket": {"industries": ["Major Banks", "Regional Banks"]}, "basket_label": "Banks", "phrase": "worker remittances", "why": "remittances arrive as deposits and dollars at banks"},
    {"id": "exports", "label": "Merchandise exports", "code": "lk_exports", "unit": "USD", "change": "yoy",
     "basket": {"symbols": ["TJL.N0000", "HEXP.N0000", "MGT.N0000", "DIPD.N0000"]}, "basket_label": "Apparel & glove exporters", "phrase": "exports",
     "why": "apparel and rubber gloves are the biggest listed exporters"},
    {"id": "brent", "label": "Brent crude", "code": "brent", "unit": "USD/bbl", "change": "mom",
     "basket": {"symbols": ["LIOC.N0000", "LLUB.N0000"]}, "basket_label": "Fuel & lubricants", "phrase": "Brent crude", "why": "fuel prices and margins follow oil"},
    {"id": "wmp", "label": "Whole milk powder (NZX)", "code": "wmp", "unit": "USD/t", "change": "mom",
     "basket": {"symbols": ["LMF.N0000"]}, "basket_label": "Lanka Milk Foods", "phrase": "the milk powder price", "basket_phrase": "Lanka Milk Foods", "why": "milk powder is a big part of its costs"},
]


def drivers() -> list[dict[str, Any]]:
    return (settings().get("drivers") or {}).get("list") or DRIVERS


# ---------------------------------------------------------------- parsing (pure)
AMOUNT = re.compile(r"(?:US\$|USD|\$)\s?([\d,]+(?:\.\d+)?)\s?(mn|million|bn|bln|billion)\b", re.I)
MONTH = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?:\s+(\d{4}))?\b", re.I)
NOT_A_MONTH = re.compile(r"first|half|jan-|months|last year|in 20\d\d\s*[;:,]|record number|\bcross|\breach", re.I)   # totals, not a month


def parse_remittance(title: str, published: datetime | None) -> tuple[date, float] | None:
    """One month's worker remittances from an EconomyNext headline, in USD mn:
    'worker remittances up 3.3-pct to US$735.6mn in Oct' / 'up 27-pct to USD 673.4mn in November 2025' /
    'Sri Lanka September remittances up 15.2-pct to $555.6mn, $4.8 bn to date' / 'remittances $587.7mn in October'.
    Year-to-date and yearly totals are skipped. The year is in the headline or the publishing year (December's figure
    published in January belongs to the year before)."""
    t = title or ""
    if published is None or not re.search(r"remittance", t, re.I):
        return None
    a, m = AMOUNT.search(t), MONTH.search(t)
    if not a or not m or NOT_A_MONTH.search(t):
        return None
    v = float(a.group(1).replace(",", "")) * (1000 if a.group(2).lower().startswith("b") else 1)
    if not 50 <= v <= 1500:                                   # a month's remittances (the record is under USD 1 bn), not a total
        return None
    mo = MONTHS[m.group(1).lower()[:3]]
    yr = int(m.group(2)) if m.group(2) else (published.year if mo <= published.month else published.year - 1)
    return (pd.Timestamp(yr, mo, 1) + pd.offsets.MonthEnd(0)).date(), v


def wb_series(content: bytes) -> dict[str, list[tuple[date, float]]]:
    """The World Bank monthly prices sheet -> {code: [(month end, value)]} for the columns in WB_COLS."""
    df = pd.read_excel(io.BytesIO(content), "Monthly Prices", header=None)
    head = [str(v).strip() for v in df.iloc[4].tolist()]
    out: dict[str, list[tuple[date, float]]] = {}
    for name, code in WB_COLS.items():
        if name not in head:
            continue
        j = head.index(name)
        pts = []
        for lab, v in zip(df.iloc[6:, 0].tolist(), df.iloc[6:, j].tolist()):
            m = re.match(r"^(\d{4})M(\d{2})$", str(lab))
            try:
                x = float(v)
            except (TypeError, ValueError):
                continue
            if m and not math.isnan(x):
                pts.append(((pd.Timestamp(int(m.group(1)), int(m.group(2)), 1) + pd.offsets.MonthEnd(0)).date(), x))
        out[code] = pts
    return out


# ---------------------------------------------------------------- fetching
def _put(s: Session, code: str, pts: list[tuple[date, float]]) -> int:
    have = {r.date: r for r in s.scalars(select(MacroDaily).where(MacroDaily.code == code))}
    for d, v in pts:
        r = have.get(d)
        if r is None:                                   # seen_at: when the market learnt it (the event layer's pin), not the month it covers
            s.add(MacroDaily(code=code, date=d, close=float(v), seen_at=datetime.utcnow() if have else None))
        else:
            r.close = float(v)
    return len(pts)


def _wb_link() -> str | None:
    r = httpx.get(WB_PAGE, headers=UA, timeout=30, follow_redirects=True)
    r.raise_for_status()
    links = re.findall(r"https?://[^\"'\s]+CMO-Historical-Data-Monthly\.xlsx", r.text)
    return links[0] if links else None


def poll(force: bool = False) -> dict[str, Any]:
    """Each evening: TradingView's monthly figures; the World Bank sheet when a new one is linked (checked weekly);
    the latest remittance report (and a year or two of them the first time)."""
    out: dict[str, Any] = {}
    from .tv_client import fetch_bars
    got: dict[str, list[tuple[date, float]]] = {}
    for sym, code in TV_MONTHLY.items():                       # network first
        try:
            got[code] = [(pd.Timestamp(b["ts"]).date(), float(b["close"])) for b in fetch_bars(sym, "1D", 200, exchange="ECONOMICS") if b.get("close") is not None]
        except Exception as exc:  # noqa: BLE001
            log.warning("drivers %s: %s", sym, exc)
    with SessionLocal() as s:
        p = s.get(Preference, WB_KEY)
        state = dict(p.value) if p and isinstance(p.value, dict) else {}
        remit_done = s.get(Preference, REMIT_KEY) is not None
    try:
        if force or not state.get("checked") or (datetime.utcnow() - datetime.fromisoformat(state["checked"])).days >= 7:
            link = _wb_link()
            state["checked"] = datetime.utcnow().isoformat(timespec="seconds")
            if link and (force or link != state.get("url")):
                r = httpx.get(link, headers=UA, timeout=90, follow_redirects=True)
                r.raise_for_status()
                got.update(wb_series(r.content))
                state["url"] = link
    except Exception as exc:  # noqa: BLE001
        log.warning("drivers World Bank: %s", exc)
        out["wb_error"] = str(exc)[:160]
    remit: list[tuple[date, float]] = []
    try:
        from .lk_rates import feed_items, fetch_feed
        for page in range(1, 1 + (1 if remit_done else 12)):
            items = feed_items(fetch_feed(page, "worker remittances"))
            if not items:
                break
            remit += [x for x in (parse_remittance(i["title"], i.get("published")) for i in items) if x]
            time.sleep(1.5)
    except Exception as exc:  # noqa: BLE001
        log.warning("drivers remittances: %s", exc)
    if remit:
        got["lk_remit"] = sorted(dict(remit).items())
    with SessionLocal.begin() as s:                            # ... then one short write
        out["stored"] = {code: _put(s, code, pts) for code, pts in got.items() if pts}
        s.merge(Preference(key=WB_KEY, value=state))
        if remit and not remit_done:
            s.merge(Preference(key=REMIT_KEY, value=datetime.utcnow().isoformat(timespec="seconds")))
    return out


# ---------------------------------------------------------------- the maths (pure)
def monthly(points: list[tuple[date, float]]) -> pd.Series:
    """Month-end values (the last value of each month), on a full monthly calendar: a month with no figure is NaN,
    so "a year before" is always the same calendar month."""
    if not points:
        return pd.Series(dtype=float)
    x = pd.Series({pd.Timestamp(d): v for d, v in points}).sort_index()
    return x.resample("ME").last()


def change(m: pd.Series, how: str) -> pd.Series:
    """'mom': on the month before; 'yoy': on the same month a year before (seasonal series). Fractions; only where
    both months have a figure."""
    return (m / m.shift(12 if how == "yoy" else 1) - 1).replace([np.inf, -np.inf], np.nan).dropna()


def basket_returns(closes: dict[str, pd.Series], min_members: int = 1) -> pd.Series:
    """Equal-weighted monthly return of the members (a month's move beyond ±50% is a split, not counted)."""
    rets = []
    for px in closes.values():
        mm = px.sort_index().resample("ME").last().dropna()
        r = mm.pct_change()
        rets.append(r[r.abs() <= 0.5])
    if not rets:
        return pd.Series(dtype=float)
    df = pd.concat(rets, axis=1)
    ok = df.notna().sum(axis=1) >= min_members
    return df.mean(axis=1)[ok].dropna()


def link(drv: pd.Series, basket: pd.Series, lag: int) -> dict[str, Any]:
    """Correlation of the driver's change with the basket's return `lag` months later (0 = the same month)."""
    b = basket.shift(-lag)
    d = pd.concat([drv.rename("d"), b.rename("b")], axis=1).dropna()
    n = len(d)
    if n < 12 or d["d"].std() == 0 or d["b"].std() == 0:
        return {"n": n, "r": None, "clear": False}
    r = float(d["d"].corr(d["b"]))
    return {"n": n, "r": r, "clear": abs(r) >= 2 / math.sqrt(n), "from": str(d.index[0].date()), "to": str(d.index[-1].date())}


def words(dr: dict[str, Any], same: dict[str, Any], nxt: dict[str, Any]) -> str:
    what = "grew faster than a year before" if dr.get("change") == "yoy" else "rose on the month"
    dr = {**dr, "label": dr.get("phrase") or dr["label"], "basket_label": dr.get("basket_phrase") or dr["basket_label"].lower()}
    best = max((x for x in (("the same month", same), ("the next month", nxt)) if x[1].get("r") is not None), key=lambda x: abs(x[1]["r"]), default=None)
    if best is None:
        return "Not enough months of both to compare yet."
    when, x = best
    if not x["clear"]:
        return f"No clear link: when {dr['label']} {what}, {dr['basket_label']} shares didn't move consistently either way (r = {x['r']:+.2f}, n = {x['n']} months)."
    dirn = "do better" if x["r"] > 0 else "do worse"
    return f"When {dr['label']} {what}, {dr['basket_label']} shares tended to {dirn} {when} (r = {x['r']:+.2f}, n = {x['n']} months: clear, but a loose link)."


# ---------------------------------------------------------------- the page
def members(s: Session, basket: dict[str, Any]) -> list[str]:
    if basket.get("symbols"):
        return list(basket["symbols"])
    return list(s.scalars(select(ListedMeta.symbol).where(ListedMeta.industry.in_(basket.get("industries") or []))))


def _closes(s: Session, syms: list[str], since: date) -> dict[str, pd.Series]:
    out: dict[str, pd.Series] = {}
    for sym, d, c in s.execute(select(MarketClose.symbol, MarketClose.date, MarketClose.close).where(MarketClose.symbol.in_(syms), MarketClose.date >= since)):
        if c:
            out.setdefault(sym, {})[pd.Timestamp(d)] = c
    return {k: pd.Series(v).sort_index() for k, v in out.items()}


def view(s: Session, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    out = []
    for dr in drivers():
        pts = [(d, v) for d, v in s.execute(select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == dr["code"]).order_by(MacroDaily.date))]
        full = monthly(pts)
        m = full.dropna()
        if m.empty:
            out.append({**dr, "available": False})
            continue
        ch = change(full, dr["change"])
        syms = members(s, dr["basket"])
        bk = basket_returns(_closes(s, syms, date(2012, 1, 1)), min_members=1 if len(syms) <= 2 else 2)
        same, nxt = link(ch, bk, 0), link(ch, bk, 1)
        idx = (1 + bk).cumprod() * 100 if not bk.empty else bk
        last3 = float((1 + bk.iloc[-3:]).prod() - 1) if len(bk) >= 3 else None
        last12 = float((1 + bk.iloc[-12:]).prod() - 1) if len(bk) >= 12 else None
        out.append({**dr, "available": True, "value": float(m.iloc[-1]), "date": str(pts[-1][0]),
                    "change_now": float(ch.iloc[-1]) if len(ch) else None, "change_date": str(ch.index[-1].date()) if len(ch) else None,
                    "points": [[str(d.date()), float(v)] for d, v in m.iloc[-36:].items()],
                    "basket_points": [[str(d.date()), float(v)] for d, v in idx.iloc[-36:].items()] if len(idx) else [],
                    "basket_members": len(syms), "basket_3m": last3, "basket_12m": last12, "same": same, "next": nxt, "words": words(dr, same, nxt)})
    return {"drivers": out}
