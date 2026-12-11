"""Indices, currencies and commodities as securities you can load, the way Bloomberg treats `USDLKR Curncy` or `ASPI
Index`: a full chart with your drawings and alerts, a description and the news about it (Phase B, 10 Dec 2026).

Ids: an instrument's symbol is "^" + its code (^ASPI, ^USDLKR, ^BRENT), so it never clashes with a CSE symbol
(JKH.N0000) or a world stock (NASDAQ:NVDA); drawings are saved under draw:^ASPI, alerts under symbol ^ASPI.

Prices: TradingView daily bars (open, high, low, close) stored in the existing `global_prices` table under the
TradingView id (CSELK:ASI, FX_IDC:USDLKR...): 5,000 bars the first time, then a short top-up each evening. That table is
keyed by symbol only, so nothing here adds rows to the GLB list. A few series exist only as a monthly or derived close
(the World Bank tea price, INR/LKR): those come from `macro_daily` and are drawn as a line.

Display and alerts only. Nothing here feeds an engine score or a BUY.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import GlobalPrice, Headline, MacroDaily, MarketDaily, SessionLocal

log = logging.getLogger(__name__)

CLASSES = ("Index", "Curncy", "Comdty")          # Bloomberg's yellow keys for these
CLASS_LABEL = {"Index": "Index", "Curncy": "Currency", "Comdty": "Commodity"}

# code -> class, name, unit, TradingView id (or a macro_daily code for line-only series), what it touches on the CSE,
# the CSE industries it is about (for the links on the description), the macro_links.json key, and news words
REGISTRY: dict[str, dict[str, Any]] = {
    # ---- indices
    "ASPI": {"cls": "Index", "name": "All Share Price Index (CSE)", "unit": "points", "tv": "CSELK:ASI",
             "touches": "the whole Colombo market, every listed company weighted by market value", "industries": [], "news": ["ASPI", "All Share", "Colombo stocks", "CSE", "stock market"]},
    "SL20": {"cls": "Index", "name": "S&P Sri Lanka 20", "unit": "points", "tv": "SP:S&PSL20",
             "touches": "the 20 largest and most traded CSE companies", "industries": [], "news": ["S&P SL20", "SL20", "Colombo stocks", "CSE"]},
    "NDX": {"cls": "Index", "name": "Nasdaq-100", "unit": "points", "tv": "NASDAQ:NDX", "link": "ndx",
            "touches": "world risk appetite; the US technology shares", "industries": [], "news": ["Nasdaq", "Wall Street", "US stocks"]},
    "SPX": {"cls": "Index", "name": "S&P 500", "unit": "points", "tv": "SP:SPX", "link": "spx",
            "touches": "world risk appetite; a US fall of 2% or more has been followed by a weak next CSE session", "industries": [], "news": ["S&P 500", "Wall Street", "US stocks"]},
    "NIFTY": {"cls": "Index", "name": "Nifty 50 (India)", "unit": "points", "tv": "NSE:NIFTY", "link": "nifty",
              "touches": "the region's largest market; Indian investors and tourists", "industries": [], "news": ["Nifty", "Sensex", "India stocks"]},
    # ---- currencies (LKR per unit)
    "USDLKR": {"cls": "Curncy", "name": "US dollar / Sri Lanka rupee", "unit": "LKR", "tv": "FX_IDC:USDLKR", "link": "usdlkr",
               "touches": "every importer and exporter; the rupee's main rate", "industries": ["Apparel/Footwear", "Textiles", "Agricultural Commodities/Milling"],
               "news": ["rupee", "LKR", "dollar", "exchange rate", "forex"]},
    "EURLKR": {"cls": "Curncy", "name": "Euro / Sri Lanka rupee", "unit": "LKR", "tv": "FX_IDC:EURLKR",
               "touches": "Europe-bound exporters (apparel, rubber gloves), tourism from Europe", "industries": ["Apparel/Footwear", "Hotels/Resorts/Cruise lines"], "news": ["euro", "rupee"]},
    "GBPLKR": {"cls": "Curncy", "name": "Pound / Sri Lanka rupee", "unit": "LKR", "tv": "FX_IDC:GBPLKR",
               "touches": "UK tourists and apparel buyers", "industries": ["Apparel/Footwear", "Hotels/Resorts/Cruise lines"], "news": ["sterling", "pound", "rupee"]},
    "JPYLKR": {"cls": "Curncy", "name": "Yen / Sri Lanka rupee", "unit": "LKR", "tv": "FX_IDC:JPYLKR",
               "touches": "vehicle imports from Japan (motor trade)", "industries": ["Motor Vehicles", "Automotive Aftermarket"], "news": ["yen", "vehicle import", "rupee"]},
    "CNYLKR": {"cls": "Curncy", "name": "Yuan / Sri Lanka rupee", "unit": "LKR", "tv": "FX_IDC:CNYLKR",
               "touches": "imported goods and machinery from China", "industries": [], "news": ["yuan", "China", "rupee"]},
    "AUDLKR": {"cls": "Curncy", "name": "Australian dollar / Sri Lanka rupee", "unit": "LKR", "tv": "FX_IDC:AUDLKR",
               "touches": "Australian tourists, dairy imports", "industries": ["Hotels/Resorts/Cruise lines", "Food: Specialty/Candy"], "news": ["Australian dollar", "rupee"]},
    "AEDLKR": {"cls": "Curncy", "name": "UAE dirham / Sri Lanka rupee", "unit": "LKR", "tv": "FX_IDC:AEDLKR",
               "touches": "Gulf workers' remittances (banks)", "industries": ["Major Banks", "Regional Banks"], "news": ["remittance", "dirham", "Gulf", "rupee"]},
    "INRLKR": {"cls": "Curncy", "name": "Indian rupee / Sri Lanka rupee", "unit": "LKR", "derived": "inrlkr",
               "touches": "Indian tourists, imports from India", "industries": ["Hotels/Resorts/Cruise lines"], "news": ["Indian rupee", "India", "rupee"]},
    # ---- commodities
    "BRENT": {"cls": "Comdty", "name": "Brent crude oil", "unit": "USD/bbl", "tv": "TVC:UKOIL", "link": "brent",
              "touches": "fuel distributors (LIOC, LLUB), power and transport costs, inflation", "industries": ["Oil Refining/Marketing", "Electric Utilities"],
              "news": ["oil", "crude", "Brent", "fuel price", "petrol", "diesel"]},
    "GOLD": {"cls": "Comdty", "name": "Gold", "unit": "USD/oz", "tv": "TVC:GOLD", "link": "gold",
             "touches": "pawning (gold loans) at banks and finance companies", "industries": ["Finance/Rental/Leasing", "Major Banks"], "news": ["gold", "pawning"]},
    "CPO": {"cls": "Comdty", "name": "Crude palm oil (Bursa, front month)", "unit": "MYR/t", "tv": "MYX:FCPO1!",
            "touches": "oil-palm plantations", "industries": ["Agricultural Commodities/Milling"], "news": ["palm oil", "plantation"]},
    "RUBBER": {"cls": "Comdty", "name": "Rubber TSR20 (SGX, front month)", "unit": "US¢/kg", "tv": "SGX:TF1!",
               "touches": "rubber plantations; costs for tyre and glove makers", "industries": ["Agricultural Commodities/Milling", "Auto Parts: OEM"], "news": ["rubber"]},
    "SUGAR": {"cls": "Comdty", "name": "Sugar No.11 (front month)", "unit": "US¢/lb", "tv": "ICEUS:SB1!",
              "touches": "food and beverage makers' costs", "industries": ["Beverages: Non-Alcoholic", "Food: Specialty/Candy"], "news": ["sugar"]},
    "WHEAT": {"cls": "Comdty", "name": "Wheat (CBOT, front month)", "unit": "US¢/bu", "tv": "CBOT:ZW1!",
              "touches": "flour millers and bakers' costs", "industries": ["Food: Major Diversified"], "news": ["wheat", "flour"]},
    "WMP": {"cls": "Comdty", "name": "Whole milk powder (NZX, front month)", "unit": "USD/t", "tv": "NZX:WMP1!",
            "touches": "milk powder importers and dairy", "industries": ["Food: Specialty/Candy"], "news": ["milk powder", "dairy"]},
    "TEA": {"cls": "Comdty", "name": "Tea, Colombo auction (World Bank, monthly)", "unit": "USD/kg", "macro": "wb_tea_col",
            "touches": "tea plantations", "industries": ["Agricultural Commodities/Milling"], "news": ["tea", "tea auction", "plantation"]},
    "RSS3": {"cls": "Comdty", "name": "Rubber RSS3 (World Bank, monthly)", "unit": "USD/kg", "macro": "wb_rubber",
             "touches": "rubber plantations", "industries": ["Agricultural Commodities/Milling"], "news": ["rubber"]},
    "COCONUT": {"cls": "Comdty", "name": "Coconut oil (World Bank, monthly)", "unit": "USD/t", "macro": "wb_coconut",
                "touches": "coconut growers and food makers", "industries": ["Agricultural Commodities/Milling"], "news": ["coconut"]},
}
# other names people type
ALIASES = {"ASI": "ASPI", "SPSL20": "SL20", "S&PSL20": "SL20", "OIL": "BRENT", "UKOIL": "BRENT", "PALM": "CPO", "FCPO": "CPO",
           "SPY": "SPX", "SP500": "SPX", "NASDAQ": "NDX", "XAU": "GOLD", "USD": "USDLKR", "EUR": "EURLKR", "GBP": "GBPLKR"}
YELLOW = {"INDEX": "Index", "CURNCY": "Curncy", "COMDTY": "Comdty"}

HISTORY_BARS = 5000
TOP_UP_BARS = 30
GAP_S = 2.0                      # between TradingView requests


def code_of(text: str | None) -> str | None:
    """'^ASPI', 'aspi', 'ASI' -> 'ASPI'; None if it is not an instrument."""
    if not text:
        return None
    t = text.strip().upper().lstrip("^")
    t = ALIASES.get(t, t)
    return t if t in REGISTRY else None


def symbol_of(code: str) -> str:
    return "^" + code


def is_instrument(symbol: str | None) -> bool:
    return bool(symbol) and symbol.startswith("^") and code_of(symbol) is not None


def describe(code: str) -> dict[str, Any]:
    r = REGISTRY[code]
    return {"code": code, "symbol": symbol_of(code), "cls": r["cls"], "cls_label": CLASS_LABEL[r["cls"]], "name": r["name"], "unit": r["unit"],
            "tv": r.get("tv"), "line_only": not r.get("tv"), "monthly": bool(r.get("macro")), "touches": r["touches"],
            "industries": r.get("industries", [])}


def listing() -> list[dict[str, Any]]:
    return [describe(c) for c in REGISTRY]


# ------------------------------------------------------------------ prices
def _line(rows: list[tuple[date, float]]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["date", "close"])
    df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("date")))
    df["close"] = df["close"].astype(float)
    df["open"] = df["high"] = df["low"] = df["close"]
    df["volume"] = 0.0
    df["turnover"] = 0.0
    df["open_estimated"] = False
    return df[["open", "high", "low", "close", "volume", "turnover", "open_estimated"]]


def _macro(s: Session, code: str) -> list[tuple[date, float]]:
    return [(d, float(v)) for d, v in s.execute(select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == code).order_by(MacroDaily.date))]


def daily(s: Session, code: str) -> pd.DataFrame:
    """Daily bars (oldest first). OHLC from the stored TradingView bars; a line for the monthly or derived series."""
    r = REGISTRY[code]
    if r.get("tv"):
        from .globalstocks import frame
        df = frame(s, r["tv"])
        if df.empty and code == "ASPI":                  # before the first fetch: the ASPI closes the app records itself
            rows = s.execute(select(MarketDaily.date, MarketDaily.aspi).where(MarketDaily.aspi.is_not(None)).order_by(MarketDaily.date)).all()
            return _line([(d, float(v)) for d, v in rows])
        return df
    if r.get("macro"):
        return _line(_macro(s, r["macro"]))
    if r.get("derived") == "inrlkr":                     # INR/LKR = USD/LKR ÷ USD/INR, on the days both exist
        a, b = dict(_macro(s, "usdlkr")), dict(_macro(s, "usdinr"))
        return _line([(d, a[d] / b[d]) for d in sorted(set(a) & set(b)) if b[d]])
    return pd.DataFrame()


def closes(s: Session, code: str) -> list[tuple[str, float]]:
    df = daily(s, code)
    return [(str(ix.date()), float(c)) for ix, c in df["close"].items()] if not df.empty else []


def _stored(s: Session, tv: str) -> int:
    return s.scalar(select(func.count()).select_from(GlobalPrice).where(GlobalPrice.symbol == tv)) or 0


EVENING_NEXT_DAY = {"MYX", "SGX"}     # their evening session (stamped ~18:00 local) trades for the next weekday


def bar_date(ts: datetime, exchange: str) -> date:
    """The trading day of a TradingView daily bar. Its stamp (naive Colombo time) is the session start: the Colombo date
    is the trading day for every instrument here (FX and Brent open the evening before in UTC, but after midnight in
    Colombo; US indices open 19:00-20:00 Colombo), except the Bursa / SGX futures, whose evening session is the next
    weekday's (checked against the 25 Dec 2025 holiday). globalstocks.bars reads them in New York time, which put most of
    these a day early (Sunday-Thursday)."""
    d = ts.date()
    if exchange in EVENING_NEXT_DAY and ts.hour >= 15:
        d += timedelta(days=1)
        while d.weekday() >= 5:
            d += timedelta(days=1)
    return d


def daily_bars(tv: str, n: int) -> pd.DataFrame:
    from .tv_client import fetch_bars
    ex, _, t = tv.partition(":")
    raw = fetch_bars(t, "1D", n, exchange=ex)
    if not raw:
        return pd.DataFrame()
    df = pd.DataFrame([{"ts": pd.Timestamp(bar_date(r["ts"], ex)), "open": r["open"], "high": r["high"], "low": r["low"],
                        "close": r["close"], "volume": r.get("volume") or 0} for r in raw if r.get("close") is not None])
    df = df.drop_duplicates("ts", keep="last").set_index("ts").sort_index()
    df["volume"] = df["volume"].fillna(0)
    df["turnover"] = df["close"] * df["volume"]
    df["open_estimated"] = False
    return df


def fetch(code: str, n: int, retry_after: float = 5.0) -> pd.DataFrame:
    """TradingView daily bars for one instrument (network only, no database)."""
    tv = REGISTRY[code]["tv"]
    df = daily_bars(tv, n)
    if df.empty and retry_after:                         # TradingView sometimes closes the socket at once: one more try
        time.sleep(retry_after)
        df = daily_bars(tv, n)
    return df


def write(code: str, df: pd.DataFrame) -> int:
    """Store fetched bars: one short write, retried while the database is busy."""
    from .globalstocks import store_bars
    from .lk_curve import retry_locked
    if df.empty:
        return 0

    def go() -> int:
        with SessionLocal.begin() as s:
            return store_bars(s, REGISTRY[code]["tv"], df)
    return retry_locked(go)


_ensure_locks: dict[str, threading.Lock] = {}
_ensure_guard = threading.Lock()


def ensure(code: str) -> int:
    """The first time an instrument is opened before the evening run has stored it: fetch its history now. The page and
    its chart ask at the same moment: one fetch per instrument, the second request waits for it and then finds the bars."""
    r = REGISTRY[code]
    if not r.get("tv"):
        return 0
    with _ensure_guard:
        lock = _ensure_locks.setdefault(code, threading.Lock())
    with lock:
        with SessionLocal() as s:
            if _stored(s, r["tv"]) >= 60:
                return 0
        return write(code, fetch(code, HISTORY_BARS))


def update_all(fetcher: Any = None, sleep: Any = time.sleep) -> dict[str, Any]:
    """The evening top-up: every TradingView instrument, the full history the first time, then the last few bars.
    Network first, one short write per instrument (so the database is never held while TradingView answers)."""
    fetcher = fetcher or fetch
    out: dict[str, Any] = {"updated": 0, "bars": 0, "failed": []}
    with SessionLocal() as s:
        have = {c: _stored(s, r["tv"]) for c, r in REGISTRY.items() if r.get("tv")}
    for i, (code, n_have) in enumerate(have.items()):
        if i:
            sleep(GAP_S)
        try:
            df = fetcher(code, HISTORY_BARS if n_have < 60 else TOP_UP_BARS)
            n = write(code, df)
        except Exception as exc:  # noqa: BLE001 - one series failing must not stop the rest
            log.warning("instrument %s: %s", code, exc)
            out["failed"].append(code)
            continue
        if n:
            out["updated"] += 1
            out["bars"] += n
        else:
            out["failed"].append(code)
    return out


def repair_dates() -> list[str]:
    """Once: bars stored before bar_date existed sat a day early (Sunday-Thursday). An instrument with weekend-dated bars
    is cleared, so the catch-up reloads it."""
    from sqlalchemy import delete

    from .db import Preference
    key = "instruments_dates_fixed"
    with SessionLocal() as s:
        if s.get(Preference, key) is not None:
            return []
        bad = []
        for r in REGISTRY.values():
            tv = r.get("tv")
            if not tv:
                continue
            ds = s.scalars(select(GlobalPrice.date).where(GlobalPrice.symbol == tv).order_by(GlobalPrice.date.desc()).limit(60)).all()
            if sum(d.weekday() >= 5 for d in ds) >= 3:
                bad.append(tv)
    with SessionLocal.begin() as s:
        for tv in bad:
            s.execute(delete(GlobalPrice).where(GlobalPrice.symbol == tv))
        s.merge(Preference(key=key, value=datetime.utcnow().isoformat(timespec="seconds")))
    if bad:
        log.info("instruments: cleared day-early bars for %s", bad)
    return bad


def catch_up() -> dict[str, Any] | None:
    """At start-up: if any instrument has no history yet (a new install or a new instrument), load them now rather
    than waiting for the evening."""
    try:
        repair_dates()
        with SessionLocal() as s:
            missing = [c for c, r in REGISTRY.items() if r.get("tv") and _stored(s, r["tv"]) < 60]
        if not missing:
            return None
        out = update_all()
        log.info("instruments catch-up: %s", out)
        return out
    except Exception as exc:  # noqa: BLE001 - a start-up helper must never stop the app
        log.warning("instruments catch-up: %s", exc)
        return None


# ------------------------------------------------------------------ quote and statistics
_quote_cache: dict[str, tuple[float, dict[str, Any] | None]] = {}


def _scan(tv: str) -> dict[str, Any] | None:
    from .globalstocks import scan
    return scan([tv], timeout=10).get(tv)


def quote(s: Session, code: str) -> dict[str, Any]:
    """The latest price: TradingView's scanner where it answers (delayed), else the last stored bar."""
    df = daily(s, code)
    last = prev = None
    if not df.empty:
        last = {"date": str(df.index[-1].date()), "close": float(df["close"].iloc[-1])}
        if len(df) > 1:
            prev = float(df["close"].iloc[-2])
    out: dict[str, Any] = {"close": last["close"] if last else None, "date": last["date"] if last else None,
                           "change_pct": (last["close"] / prev - 1) * 100 if last and prev else None, "source": "last close", "delay_min": None}
    tv = REGISTRY[code].get("tv")
    if tv:
        hit = _quote_cache.get(tv)
        if hit is None or time.monotonic() - hit[0] > 120:
            try:
                q = _scan(tv)
            except Exception as exc:  # noqa: BLE001 - unofficial endpoint
                log.info("instrument quote %s: %s", tv, exc)
                q = None
            hit = (time.monotonic(), q)
            _quote_cache[tv] = hit
        q = hit[1]
        if q and q.get("close") is not None:
            out.update(close=float(q["close"]), change_pct=q.get("change"), source="TradingView", delay_min=q.get("delay_min"))
    return out


def stats(df: pd.DataFrame) -> dict[str, Any]:
    """Changes over the usual windows, and the 52-week range, from daily closes."""
    if df.empty:
        return {}
    c = df["close"].astype(float)
    last_day = df.index[-1]

    def back(days: int) -> float | None:
        before = c[c.index <= last_day - timedelta(days=days)]
        return (float(c.iloc[-1]) / float(before.iloc[-1]) - 1) * 100 if len(before) else None
    yr = df[df.index > last_day - timedelta(days=365)]
    ytd = c[c.index < pd.Timestamp(last_day.year, 1, 1)]
    return {"last": float(c.iloc[-1]), "date": str(last_day.date()), "w1": back(7), "m1": back(30), "m3": back(91), "y1": back(365),
            "ytd": (float(c.iloc[-1]) / float(ytd.iloc[-1]) - 1) * 100 if len(ytd) else None,
            "hi52": float(yr["high"].max()) if len(yr) else None, "lo52": float(yr["low"].min()) if len(yr) else None,
            "first": str(df.index[0].date()), "bars": int(len(df))}


def link_text(code: str) -> dict[str, Any] | None:
    """The measured link to the ASPI (macro_study.py), with its plain verdict; None if the study has no line for it."""
    key = REGISTRY[code].get("link")
    if not key:
        return None
    from .macro import links
    js = links()
    row = (js.get("series") or {}).get(key)
    if not row:
        return None
    return {"verdict": row.get("verdict"), "text": row.get("verdict_text"), "period": js.get("period"), "date": js.get("date")}


def market_today(s: Session) -> dict[str, Any] | None:
    """ASPI page extras: the last session's breadth, turnover and foreign trading, recorded from cse.lk."""
    m = s.scalar(select(MarketDaily).order_by(MarketDaily.date.desc()))
    if not m:
        return None
    return {"date": str(m.date), "turnover": m.turnover, "trades": m.trades, "advancers": m.advancers, "decliners": m.decliners,
            "foreign_buy": m.foreign_buy, "foreign_sell": m.foreign_sell, "per": m.per}


# ------------------------------------------------------------------ news
def news(s: Session, code: str, days: int = 120, limit: int = 40) -> list[dict[str, Any]]:
    """Headlines whose title names the instrument (keyword match on the stored macro and market news)."""
    words = [w.lower() for w in REGISTRY[code].get("news", [])]
    if not words:
        return []
    since = datetime.now() - timedelta(days=days)
    out = []
    for h in s.scalars(select(Headline).where(Headline.published >= since).order_by(Headline.published.desc()).limit(4000)):
        t = (h.title or "").lower()
        if any(_word_in(w, t) for w in words):
            out.append({"source": h.outlet or h.source, "title": h.title, "link": h.link, "published": h.published.isoformat() if h.published else None,
                        "tone": h.tone, "kind": h.kind})
            if len(out) >= limit:
                break
    return out


def _word_in(w: str, t: str) -> bool:
    import re
    return re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", t) is not None


# ------------------------------------------------------------------ chart pins
LK_CODES = {"ASPI", "SL20", "USDLKR", "EURLKR", "GBPLKR", "JPYLKR", "CNYLKR", "AUDLKR", "AEDLKR", "INRLKR"}


def events(s: Session, code: str, tf: str = "1D", years: int = 6) -> dict[str, Any]:
    """Pins for a Sri Lanka instrument: policy-rate decisions, inflation figures, rating actions and policy measures
    that touch every company. What happened next is measured on the instrument itself (and against the ASPI)."""
    from . import event_lens as EL
    from .db import CreditRating, PolicyEvent, RateEvent
    today = date.today()
    marks: list[dict[str, Any]] = []
    if code in LK_CODES:
        since = today - timedelta(days=365 * years)
        link = {"basis": "direct", "text": "a Sri Lanka market-wide event, measured on this chart"}
        for e in s.scalars(select(RateEvent).where(RateEvent.kind.in_(("decision", "cpi")), RateEvent.actual.is_not(None), RateEvent.date >= since).order_by(RateEvent.date)):
            if e.kind == "decision":
                ch = round((float(e.actual) - float(e.previous)) * 100) if e.previous is not None else 0
                verb = "raised" if ch > 0 else "cut" if ch < 0 else "kept"
                title = f"CBSL {verb} the policy rate" + (f" {abs(ch)} bp to" if ch else " at") + f" {float(e.actual):.2f}%"
                marks.append(EL._mark("rates", "decision", datetime.combine(e.date, datetime.min.time()).replace(hour=7, minute=30), title, scope="market",
                                      source="CBSL / TradingView calendar", importance=4 if ch else 2, key=e.id, link=link))
            else:
                gap = float(e.actual) - float(e.previous) if e.previous is not None else 0.0
                at = e.at + timedelta(hours=5, minutes=30) if e.at else datetime.combine(e.date, datetime.min.time()).replace(hour=15)
                marks.append(EL._mark("rates", "inflation", at, f"CCPI inflation {float(e.actual):.1f}%" + (f" ({gap:+.1f} pp)" if e.previous is not None else ""),
                                      scope="market", source="Department of Census and Statistics", importance=3 if abs(gap) >= 0.5 else 2, key=e.id, link=link))
        for r in s.scalars(select(CreditRating).where(CreditRating.hidden.is_(False), CreditRating.date >= since).order_by(CreditRating.date)):
            what = {"upgrade": "upgraded", "downgrade": "downgraded", "affirm": "affirmed", "new": "rated"}.get(r.action or "", "rated")
            marks.append(EL._mark("macro", "rating", datetime.combine(r.date, datetime.min.time()).replace(hour=12), f"{r.agency} {what} Sri Lanka {r.rating}"
                                  + (f", outlook {r.outlook}" if r.outlook else ""), scope="market", source=r.agency, url=r.url,
                                  importance=4 if r.action in ("upgrade", "downgrade") else 2, key=f"rating:{r.id}", timed=False, link=link))
        from .lk_imf import LABEL as IMF_LABEL
        for e in s.scalars(select(RateEvent).where(RateEvent.kind.in_(("imf_mission", "imf_sla", "imf_board", "imf_setback")), RateEvent.date >= since,
                                                   RateEvent.date <= today).order_by(RateEvent.date)):
            amt = f" US${e.actual:,.0f}mn" if e.kind == "imf_board" and e.actual else ""
            marks.append(EL._mark("macro", "imf", datetime.combine(e.date, datetime.min.time()).replace(hour=12), f"IMF {IMF_LABEL[e.kind].lower()}{amt}: {e.title}",
                                  scope="market", source="IMF (news headline)", importance={"imf_board": 4, "imf_sla": 3, "imf_setback": 3}.get(e.kind, 2),
                                  key=e.id, timed=False, link=link))
        for p in s.scalars(select(PolicyEvent).where(PolicyEvent.status.in_(("auto", "confirmed")), PolicyEvent.at >= datetime.combine(since, datetime.min.time()))
                           .order_by(PolicyEvent.at)):
            if not any(t.get("industry") == "*" or t.get("label") == "every company" for t in (p.targets or [])) and p.kind not in ("budget", "monetary"):
                continue
            marks.append(EL._mark("policy", p.kind, p.at, p.title, scope="market", source=p.source or "", url=p.url,
                                  importance=p.importance or 2, key=p.id, link=link))
    df = daily(s, code)
    cl = df["close"] if not df.empty else pd.Series(dtype=float)
    aspi = EL.aspi_series(s)
    for m in marks:
        m["future"] = False
        r = EL.realized(cl, aspi, datetime.fromisoformat(m["at"]), m["timed"]) if len(cl) else None
        m["realized"], m["session"] = r, (r["session"] if r else None)
        m["time"] = EL.bar_time(datetime.fromisoformat(m["at"]), m["session"], tf, m["timed"])
        m["expected"] = None
    fams: dict[str, int] = {}
    for m in marks:
        fams[m["family"]] = fams.get(m["family"], 0) + 1
    return {"symbol": symbol_of(code), "tf": tf, "events": marks, "families": fams, "asof": today.isoformat()}


# ------------------------------------------------------------------ alerts (checked after the evening top-up)
ALERT_KINDS = ("price_above", "price_below", "day_up", "day_down", "drawing")
