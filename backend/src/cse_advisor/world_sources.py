"""Free data sources for world stocks (GLB): SEC EDGAR, Finnhub and TradingView's scanner.

- SEC EDGAR (official, free, no key): every US-registered company's filings (10-K, 10-Q, 8-K, Form 4, S-1...), XBRL
  financials, and full-text search over filings (how a coming IPO is found weeks early). The SEC asks every program to
  send a contact email in its User-Agent: SEC_CONTACT in backend/.env. Empty = the SEC parts are off. At most 2 requests a
  second (the SEC allows 10).
- Finnhub (free key, FINNHUB_API_KEY): the IPO calendar, earnings dates with analysts' estimates and actuals, insider
  trades. Free tier about 60 calls a minute; we use at most 30. No key = those parts are skipped, nothing fails.
- TradingView's scanner (unofficial, already used for quotes): quarterly EPS / revenue / profit history, the last and next
  report dates, analysts' estimates and the surprise, P/E and the like, for every exchange.

Each call records its last success or error (Preference world_src:<name>) for the Data health panel. Nothing here
raises to a caller that asked `quiet=True`; tests use saved responses (tests/fixtures/world) and never the network.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timezone
from typing import Any

import httpx

from .config import env

log = logging.getLogger(__name__)

SEC_DATA = "https://data.sec.gov"
SEC_WWW = "https://www.sec.gov"
SEC_SEARCH = "https://efts.sec.gov/LATEST/search-index"
FINNHUB = "https://finnhub.io/api/v1"
TV_SCAN = "https://scanner.tradingview.com/global/scan"
TV_UA = "Mozilla/5.0 (CSE Advisor personal tool)"

# TradingView columns for the world earnings card and the list (checked 19 Nov 2026 on NVDA, ANT, SK Hynix, Toyota).
# *_fq / *_forecast_* are the latest reported quarter as compared with the estimate (for non-US stocks TradingView gives
# that pair in US dollars); *_fq_h are the history, newest first, in the company's own reporting currency.
TV_EARN_COLS = ["description", "close", "currency", "fundamental_currency_code", "sector", "industry", "market_cap_basic",
                "fiscal_period_end_fq", "earnings_release_date", "earnings_release_time", "earnings_release_next_date",
                "earnings_release_next_time", "earnings_per_share_fq", "earnings_per_share_forecast_fq", "eps_surprise_percent_fq",
                "revenue_fq", "revenue_forecast_fq", "revenue_surprise_percent_fq", "earnings_per_share_forecast_next_fq",
                "revenue_forecast_next_fq", "earnings_per_share_diluted_fq_h", "total_revenue_fq_h", "net_income_fq_h",
                "earnings_per_share_diluted_ttm", "price_earnings_ttm", "non_gaap_price_to_earnings_per_share_forecast_next_fy",
                "price_sales_current", "total_revenue_ttm", "net_income_ttm", "net_margin_ttm", "return_on_equity_fq",
                "debt_to_equity_fq", "total_shares_outstanding_fundamental", "recommendation_mark", "price_target_average",
                "dividend_yield_recent", "type", "subtype"]


# ---------------------------------------------------------------- bookkeeping
def _mark(name: str, ok: bool, error: str | None = None) -> None:
    """Remember the last success / error per source, for Data health. Never raises."""
    try:
        from .db import Preference, SessionLocal
        with SessionLocal.begin() as s:
            key = f"world_src:{name}"
            p = s.get(Preference, key) or Preference(key=key, value=None)
            v = dict(p.value or {}) if isinstance(p.value, dict) else {}
            now = datetime.utcnow().isoformat(timespec="seconds")
            if ok:
                v.update(ok_at=now, error=None)
            else:
                v.update(error_at=now, error=(error or "")[:200])
            p.value = v
            s.add(p)
    except Exception:  # noqa: BLE001
        pass


def status(name: str, s: Any = None) -> dict[str, Any]:
    from .db import Preference, SessionLocal
    if s is None:
        with SessionLocal() as s2:
            return status(name, s2)
    p = s.get(Preference, f"world_src:{name}")
    return dict(p.value) if p and isinstance(p.value, dict) else {}


class _Pace:
    """At most one call every `gap` seconds, across threads."""

    def __init__(self, gap: float) -> None:
        self.gap, self.last, self.lock = gap, 0.0, threading.Lock()

    def wait(self) -> None:
        with self.lock:
            d = self.last + self.gap - time.monotonic()
            if d > 0:
                time.sleep(d)
            self.last = time.monotonic()


_cache: dict[str, tuple[float, Any]] = {}
_cache_lock = threading.Lock()


def _cached(key: str, ttl: float, fetch) -> Any:
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1]
    val = fetch()
    with _cache_lock:
        _cache[key] = (time.monotonic(), val)
    return val


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


# ---------------------------------------------------------------- SEC EDGAR
_sec_pace = _Pace(0.5)


def sec_contact() -> str | None:
    c = env("SEC_CONTACT")
    return c.strip() if c and "@" in c else None


def sec_enabled() -> bool:
    return sec_contact() is not None


def _sec_get(url: str, params: dict[str, Any] | None = None, timeout: float = 30) -> Any:
    contact = sec_contact()
    if not contact:
        raise RuntimeError("SEC_CONTACT is not set in backend/.env")
    _sec_pace.wait()
    try:
        r = httpx.get(url, params=params, timeout=timeout, headers={"User-Agent": f"CSE-Advisor personal tool {contact}",
                                                                     "Accept-Encoding": "gzip, deflate"})
        r.raise_for_status()
        out = r.json()
    except Exception as exc:
        _mark("sec", False, str(exc))
        raise
    _mark("sec", True)
    return out


def cik10(cik: int | str) -> str:
    return str(int(cik)).zfill(10)


def sec_tickers() -> dict[str, dict[str, Any]]:
    """US ticker -> {cik, name} (the SEC's own list; cached for a day)."""
    def fetch() -> dict[str, dict[str, Any]]:
        raw = _sec_get(f"{SEC_WWW}/files/company_tickers.json")
        return parse_tickers(raw)
    return _cached("sec:tickers", 24 * 3600, fetch)


def parse_tickers(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in (raw or {}).values():
        t = str(row.get("ticker") or "").upper()
        if t and t not in out:
            out[t] = {"cik": int(row["cik_str"]), "name": row.get("title")}
    return out


def sec_cik(ticker: str) -> int | None:
    """A US ticker's CIK (BRK.B -> BRK-B as the SEC writes it), or None."""
    if not sec_enabled():
        return None
    t = ticker.upper()
    m = sec_tickers()
    hit = m.get(t) or m.get(t.replace(".", "-"))
    return hit["cik"] if hit else None


def sec_submissions(cik: int) -> dict[str, Any]:
    return _cached(f"sec:subs:{cik}", 1800, lambda: _sec_get(f"{SEC_DATA}/submissions/CIK{cik10(cik)}.json"))


def sec_facts(cik: int) -> dict[str, Any]:
    return _cached(f"sec:facts:{cik}", 12 * 3600, lambda: _sec_get(f"{SEC_DATA}/api/xbrl/companyfacts/CIK{cik10(cik)}.json", timeout=60))


def sec_search(q: str, forms: list[str], start: date, end: date) -> dict[str, Any]:
    """EDGAR full-text search (the same index as efts.sec.gov). `q` is searched as typed; quote a phrase for an exact name."""
    params = {"q": q, "forms": ",".join(forms), "dateRange": "custom", "startdt": start.isoformat(), "enddt": end.isoformat()}
    return _cached(f"sec:search:{q}:{params['forms']}:{start}:{end}", 3600, lambda: _sec_get(SEC_SEARCH, params))


def filing_url(cik: int | str, accession: str, doc: str | None = None) -> str:
    acc = accession.replace("-", "")
    base = f"{SEC_WWW}/Archives/edgar/data/{int(cik)}/{acc}"
    return f"{base}/{doc}" if doc else f"{base}/{accession}-index.htm"


# ---------------------------------------------------------------- Finnhub
_fh_pace = _Pace(2.0)                      # 30 a minute, half the free tier


def finnhub_key() -> str | None:
    return env("FINNHUB_API_KEY")


def finnhub_enabled() -> bool:
    return bool(finnhub_key())


def _fh_get(path: str, params: dict[str, Any]) -> Any:
    key = finnhub_key()
    if not key:
        raise RuntimeError("FINNHUB_API_KEY is not set in backend/.env")
    _fh_pace.wait()
    try:
        r = httpx.get(f"{FINNHUB}/{path}", params={**params, "token": key}, timeout=30)
        if r.status_code == 429:
            raise RuntimeError("Finnhub: too many requests (free-tier limit)")
        if r.status_code in (401, 403):
            raise RuntimeError(f"Finnhub refused the key or this endpoint on the free plan ({r.status_code})")
        r.raise_for_status()
        out = r.json()
    except Exception as exc:
        _mark("finnhub", False, str(exc).replace(key, "…"))
        raise
    _mark("finnhub", True)
    return out


def fh_ipo_calendar(start: date, end: date) -> list[dict[str, Any]]:
    """[{date, exchange, name, numberOfShares, price ('20.00-23.00' or '21.00'), status, symbol, totalSharesValue}]"""
    raw = _cached(f"fh:ipo:{start}:{end}", 1800, lambda: _fh_get("calendar/ipo", {"from": start.isoformat(), "to": end.isoformat()}))
    return list((raw or {}).get("ipoCalendar") or [])


def fh_earnings_calendar(start: date, end: date, symbol: str | None = None) -> list[dict[str, Any]]:
    """[{date, epsActual, epsEstimate, hour ('bmo' | 'amc' | 'dmh' | ''), quarter, revenueActual, revenueEstimate, symbol, year}]"""
    p = {"from": start.isoformat(), "to": end.isoformat(), **({"symbol": symbol} if symbol else {})}
    raw = _cached(f"fh:earncal:{start}:{end}:{symbol}", 900, lambda: _fh_get("calendar/earnings", p))
    return list((raw or {}).get("earningsCalendar") or [])


def fh_surprises(symbol: str) -> list[dict[str, Any]]:
    """The last four quarters: [{actual, estimate, period 'YYYY-MM-DD', quarter, surprise, surprisePercent, symbol, year}]"""
    raw = _cached(f"fh:surprise:{symbol}", 6 * 3600, lambda: _fh_get("stock/earnings", {"symbol": symbol}))
    return list(raw or [])


def fh_company_news(symbol: str, start: date, end: date) -> list[dict[str, Any]]:
    """US company headlines within minutes: [{category, datetime (unix), headline, id, image, related, source, summary, url}]"""
    raw = _cached(f"fh:news:{symbol}:{start}:{end}", 240, lambda: _fh_get("company-news", {"symbol": symbol, "from": start.isoformat(), "to": end.isoformat()}))
    return list(raw or [])


def fh_insiders(symbol: str, start: date) -> list[dict[str, Any]]:
    raw = _cached(f"fh:insider:{symbol}:{start}", 6 * 3600, lambda: _fh_get("stock/insider-transactions", {"symbol": symbol, "from": start.isoformat()}))
    return list((raw or {}).get("data") or [])


# ---------------------------------------------------------------- TradingView
def tv_scan(symbols: list[str], cols: list[str] | None = None, timeout: float = 30) -> dict[str, dict[str, Any]]:
    """{EXCHANGE:TICKER: {column: value}} for these stocks (unofficial endpoint)."""
    cols = cols or TV_EARN_COLS
    if not symbols:
        return {}
    try:
        r = httpx.post(TV_SCAN, json={"symbols": {"tickers": symbols}, "columns": cols}, timeout=timeout, headers={"User-Agent": TV_UA})
        r.raise_for_status()
        rows = r.json().get("data", [])
    except Exception as exc:
        _mark("tradingview", False, str(exc))
        raise
    _mark("tradingview", True)
    return {x["s"]: dict(zip(cols, x.get("d") or [])) for x in rows if len(x.get("d") or []) == len(cols)}


def tv_sector_pes(min_cap: float = 10e9, timeout: float = 60) -> dict[str, dict[str, Any]]:
    """Median trailing and forward P/E of US large caps (market cap >= min_cap) per TradingView sector: the world card's
    'peers'. One scanner request, cached for 12 hours."""
    def fetch() -> dict[str, dict[str, Any]]:
        import statistics
        cols = ["sector", "price_earnings_ttm", "non_gaap_price_to_earnings_per_share_forecast_next_fy", "market_cap_basic"]
        body = {"filter": [{"left": "market_cap_basic", "operation": "egreater", "right": min_cap},
                           {"left": "type", "operation": "equal", "right": "stock"},
                           {"left": "is_primary", "operation": "equal", "right": True}],
                "markets": ["america"], "columns": cols, "range": [0, 1500]}
        r = httpx.post("https://scanner.tradingview.com/america/scan", json=body, timeout=timeout, headers={"User-Agent": TV_UA})
        r.raise_for_status()
        by: dict[str, dict[str, list[float]]] = {}
        for x in r.json().get("data", []):
            d = dict(zip(cols, x.get("d") or []))
            sec = d.get("sector") or "Other"
            b = by.setdefault(sec, {"pe": [], "fwd": []})
            if d.get("price_earnings_ttm") and 0 < d["price_earnings_ttm"] < 300:
                b["pe"].append(d["price_earnings_ttm"])
            f = d.get("non_gaap_price_to_earnings_per_share_forecast_next_fy")
            if f and 0 < f < 300:
                b["fwd"].append(f)
        return {k: {"pe": statistics.median(v["pe"]) if v["pe"] else None, "fwd_pe": statistics.median(v["fwd"]) if v["fwd"] else None,
                    "n": len(v["pe"])} for k, v in by.items()}
    return _cached("tv:sector_pes", 12 * 3600, fetch)


def ts_utc(v: Any) -> datetime | None:
    """A TradingView unix time -> naive UTC datetime."""
    try:
        return datetime.fromtimestamp(float(v), tz=timezone.utc).replace(tzinfo=None) if v else None
    except (TypeError, ValueError, OSError):
        return None
