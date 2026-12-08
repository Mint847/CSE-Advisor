"""Sri Lanka's government yield curve, 3 months to 15 years, from market prices.

Source: TradingView carries every listed rupee treasury bond (exchange OTCB, ICE evaluated prices; ISIN LKB…), with
daily clean prices back to 2019. Each bond's yield to maturity is worked out from its price (semi-annual coupons, clean
price + accrued interest), and each day's yields are fitted with a Nelson-Siegel curve. Probed 6 Dec 2026: the 10-year
came out at 12.43%, the 5-year 11.49%, 15-year 12.69%, within 1 bp of worldgovernmentbonds.com's page that day.

- The 3- and 6-month points come from the weekly T-bill auction (lk_rates) when it is at most 10 days old: the primary
  market is the reference for bills, and few bonds are that short.
- Never extrapolated: a tenor is given only inside the maturities that day's bonds cover.
- Stored as MacroDaily lk_cm_3m … lk_cm_15y (and lk_cm_rms / lk_cm_n: the fit's error in bp and the bonds used). The
  benchmark series lk_y5 / lk_y7 / lk_y10 (used by the outlook, the MKT card and intrinsic value) are the curve's 5, 7
  and 10 years; EconomyNext's dealer quotes stay as lk_dy5 / lk_dy7 (twice a day, for the intraday alerts).
- Peer countries' 10-year yields (TradingView TVC) as glb_10y_<cc>.

Display and alerts only: no score or BUY rule uses any of it.
"""
from __future__ import annotations

import bisect
import calendar
import logging
import math
import re
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any, Callable

import httpx
import numpy as np
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .db import LkBond, LkBondPrice, MacroDaily, Preference, SessionLocal

log = logging.getLogger(__name__)
SEARCH_URL = "https://symbol-search.tradingview.com/symbol_search/v3/"
HEADERS = {"User-Agent": "Mozilla/5.0 (CSE Advisor personal tool)", "Origin": "https://www.tradingview.com", "Referer": "https://www.tradingview.com/"}
QUERIES = ("LKB0", "LKB1")
DESC = re.compile(r"Government of Sri Lanka\s+(\d+(?:\.\d+)?)%\s+(\d{1,2}-[A-Z]{3}-\d{4})", re.I)
ISIN = re.compile(r"^LKB\d{5}[A-Z]\d{3}$")
EXCHANGE = "OTCB"
# (years, code suffix, label)
TENORS: list[tuple[float, str, str]] = [(0.25, "3m", "3M"), (0.5, "6m", "6M"), (1, "1y", "1Y"), (2, "2y", "2Y"), (3, "3y", "3Y"), (4, "4y", "4Y"),
                                        (5, "5y", "5Y"), (6, "6y", "6Y"), (7, "7y", "7Y"), (8, "8y", "8Y"), (9, "9y", "9Y"), (10, "10y", "10Y"),
                                        (15, "15y", "15Y")]
CODE = {k: f"lk_cm_{k}" for _, k, _ in TENORS}
YEARS = {k: y for y, k, _ in TENORS}
LABEL = {k: lab for _, k, lab in TENORS}
RMS, NUSED = "lk_cm_rms", "lk_cm_n"
BENCH_FROM_CURVE = {"5y": "lk_y5", "7y": "lk_y7", "10y": "lk_y10"}
PEERS = {"us": ("US10Y", "United States"), "in": ("IN10Y", "India"), "cn": ("CN10Y", "China"), "id": ("ID10Y", "Indonesia"),
         "vn": ("VN10Y", "Vietnam"), "ph": ("PH10Y", "Philippines")}
STALE_RUN = 10                     # a price unchanged for this many sessions in a row is an old mark, not a market price
MIN_YEARS = 0.25                   # shorter bonds behave like bills (and pull to par): left out of the fit
MIN_BONDS = 6
BILL_FRESH_DAYS = 10
BACKFILLED = "lk_curve_backfilled"
MOVED = "lk_dealer_moved"
_lock = threading.Lock()
BUSY = ("database is locked", "QueuePool", "timed out", "busy")
WAITS = (10.0, 20.0, 40.0, 60.0, 90.0)            # a Raspberry Pi starting up has several jobs writing at once


def retry_locked(fn: Callable[[], Any], waits: tuple[float, ...] = WAITS) -> Any:
    """Run fn; when the database is busy (another write holds the lock, or every connection is in use) wait and try again,
    up to len(waits) more times. Any other error is raised at once. (The first Raspberry Pi load died on one 'locked'.)"""
    for i in range(len(waits) + 1):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            if i == len(waits) or not any(b in str(exc) for b in BUSY):
                raise
            log.warning("yield curve: database busy (%s), trying again in %.0f s", str(exc)[:60], waits[i])
            time.sleep(waits[i])
    return None


# ---------------------------------------------------------------- bond maths (pure)
def _months_back(d: date, months: int) -> date:
    m = d.month - months
    y = d.year + (m - 1) // 12
    m = (m - 1) % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def schedule(maturity: date, on: date) -> tuple[list[date], date]:
    """The coupon dates still to come after `on` (oldest first) and the last coupon date on or before `on`."""
    dates, k = [], 0
    c = maturity
    while c > on:
        dates.append(c)
        k += 1
        c = _months_back(maturity, 6 * k)
    return sorted(dates), c


def accrued(coupon: float, maturity: date, on: date) -> float:
    cfs, prev = schedule(maturity, on)
    if not cfs:
        return 0.0
    return coupon / 2 * (on - prev).days / (cfs[0] - prev).days


def price_at(y_pct: float, coupon: float, maturity: date, on: date) -> float:
    """Dirty price per 100 at yield y (% a year, compounded twice a year)."""
    cfs, prev = schedule(maturity, on)
    if not cfs:
        return 100.0
    period = (cfs[0] - prev).days
    f = (cfs[0] - on).days / period
    y = y_pct / 200
    return sum((coupon / 2 + (100 if i == len(cfs) - 1 else 0)) / (1 + y) ** (f + i) for i in range(len(cfs)))


def ytm(clean: float, coupon: float, maturity: date, on: date) -> float | None:
    """Yield to maturity, % a year (semi-annual), from a clean price per 100. None when it has matured or makes no sense."""
    if maturity <= on or not clean or clean <= 0:
        return None
    dirty = clean + accrued(coupon, maturity, on)
    lo, hi = -20.0, 150.0
    if not (price_at(hi, coupon, maturity, on) <= dirty <= price_at(lo, coupon, maturity, on)):
        return None
    for _ in range(80):
        mid = (lo + hi) / 2
        if price_at(mid, coupon, maturity, on) > dirty:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2, 4)


def par_sensitivity(y_pct: float, years: float) -> dict[str, float]:
    """A par bond (coupon = yield) of this many years: modified duration, and its price change if yields move ±0.5 / ±1 pp."""
    n = max(1, round(years * 2))
    c = y_pct / 2

    def px(yy: float) -> float:
        r = yy / 200
        return sum(c / (1 + r) ** i for i in range(1, n + 1)) + 100 / (1 + r) ** n
    mac = sum(i / 2 * (c if i < n else c + 100) / (1 + y_pct / 200) ** i for i in range(1, n + 1)) / 100
    return {"duration": round(mac / (1 + y_pct / 200), 2),
            **{k: round(px(y_pct + d) - 100, 2) for k, d in (("up_100", 1.0), ("up_50", 0.5), ("down_50", -0.5), ("down_100", -1.0))}}


def zero_price(y_pct: float, years: float) -> float:
    return round(100 / (1 + y_pct / 200) ** (2 * years), 2)


# ---------------------------------------------------------------- the Nelson-Siegel fit (pure)
TAUS = np.geomspace(0.3, 12, 40)


def _basis(t: np.ndarray, tau: float) -> np.ndarray:
    x = t / tau
    f1 = (1 - np.exp(-x)) / x
    return np.column_stack([np.ones_like(t), f1, f1 - np.exp(-x)])


BANDWIDTH = 0.4                    # years: the local smoother's reach (tested against the reference page 6 Dec 2026: 3 bp average)


def ns_fit(pts: list[tuple[float, float]]) -> dict[str, Any]:
    """Nelson-Siegel through (years, yield %): the best of a grid of decay times, each a linear least squares."""
    t = np.array([a for a, _ in pts], dtype=float)
    y = np.array([b for _, b in pts], dtype=float)
    best = None
    for tau in TAUS:
        X = _basis(t, tau)
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        err = float(np.sqrt(np.mean((X @ beta - y) ** 2)))
        if best is None or err < best[0]:
            best = (err, tau, beta)
    return {"b": [float(v) for v in best[2]], "tau": float(best[1])}


def ns_at(p: dict[str, Any], years: float) -> float:
    b0, b1, b2 = p["b"]
    x = max(years, 1e-6) / p["tau"]
    f1 = (1 - math.exp(-x)) / x
    return b0 + b1 * f1 + b2 * (f1 - math.exp(-x))


def local_at(pts: list[tuple[float, float]], years: float, h: float = BANDWIDTH) -> float:
    """Local-linear smoothing at `years`: nearby bonds weigh most (Gaussian, `h` years), widened until at least 4 bonds
    are within reach. Follows the market where bonds are dense and averages out a single bond's noise."""
    xs = np.array([a for a, _ in pts], dtype=float)
    ys = np.array([b for _, b in pts], dtype=float)
    while (np.abs(xs - years) <= 2 * h).sum() < min(4, len(xs)):
        h *= 1.3
    w = np.exp(-0.5 * ((xs - years) / h) ** 2)
    X = np.column_stack([np.ones_like(xs), xs - years])
    A = X.T @ (X * w[:, None])
    if abs(np.linalg.det(A)) < 1e-12:
        return float(np.sum(w * ys) / np.sum(w))
    return float(np.linalg.solve(A, X.T @ (w * ys))[0])


def fit(points: list[tuple[float, float]]) -> dict[str, Any] | None:
    """The day's curve through (years, yield %) points. A Nelson-Siegel fit finds bonds far off the rest (over 4 robust
    errors and 25 bp), which are left out; the curve itself is a local-linear smoother through the bonds kept (it matched
    the reference page within 3 bp on average, where Nelson-Siegel alone was up to 16 bp off). None with too few bonds."""
    pts = sorted((t, y) for t, y in points if t >= MIN_YEARS and y is not None and math.isfinite(y))
    if len(pts) < MIN_BONDS:
        return None
    ns = ns_fit(pts)
    res = [abs(ns_at(ns, t) - y) for t, y in pts]
    lim = max(4 * 1.4826 * float(np.median(res)), 0.25)       # the median error is not dragged up by the odd bond itself
    kept = [(t, y) for (t, y), r in zip(pts, res) if r <= lim]
    if len(kept) < MIN_BONDS:
        kept = pts
    out = {"pts": kept, "n": len(kept), "tmin": kept[0][0], "tmax": kept[-1][0], "dropped": len(pts) - len(kept)}
    err = [local_at(kept, t) - y for t, y in kept]
    out["rms_bp"] = round(float(np.sqrt(np.mean(np.square(err)))) * 100, 1)
    return out


def curve_at(p: dict[str, Any], years: float) -> float:
    """The curve's yield at `years`: the smoother through the day's bonds (or a Nelson-Siegel parameter set)."""
    return local_at(p["pts"], years) if "pts" in p else ns_at(p, years)


def covers(p: dict[str, Any], years: float) -> bool:
    """Inside the maturities the day's bonds span (a little either side), so nothing is extrapolated."""
    return p["tmin"] - 0.3 <= years <= p["tmax"] + 0.25


def stale_flags(closes: list[float]) -> list[bool]:
    """True for each price that had not changed for STALE_RUN sessions in a row (counting itself)."""
    out, run = [], 0
    for i, c in enumerate(closes):
        run = run + 1 if i and abs(c - closes[i - 1]) < 1e-9 else 1
        out.append(run >= STALE_RUN)
    return out


def spread_label(bp: float | None) -> str | None:
    if bp is None:
        return None
    return "inverted" if bp < -10 else "flat" if bp <= 10 else "normal"


# ---------------------------------------------------------------- finding the bonds
def parse_search(js: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for s in (js or {}).get("symbols") or []:
        sym = str(s.get("symbol") or "")
        m = DESC.search(str(s.get("description") or ""))
        if not ISIN.match(sym) or not m or (s.get("country") not in (None, "LK")):
            continue
        try:
            mat = datetime.strptime(m.group(2).title(), "%d-%b-%Y").date()
        except ValueError:
            continue
        out.append({"isin": sym, "coupon": float(m.group(1)), "maturity": mat, "description": str(s["description"])[:120]})
    return out


def _search(text: str, start: int = 0) -> dict[str, Any]:
    r = httpx.get(SEARCH_URL, params={"text": text, "hl": 0, "lang": "en", "search_type": "bond", "domain": "production", "start": start},
                  headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.json()


def discover(get: Callable[[str, int], dict[str, Any]] | None = None) -> dict[str, Any]:
    """Every listed LKR treasury bond from TradingView's symbol search, upserted; new issues appear by themselves."""
    get = get or _search
    found: dict[str, dict[str, Any]] = {}
    for q in QUERIES:
        start = 0
        for _ in range(10):
            js = get(q, start)
            got = parse_search(js)
            for b in got:
                found[b["isin"]] = b
            n = len(js.get("symbols") or [])
            if not n or not js.get("symbols_remaining"):
                break
            start += n
    today = date.today()

    def write() -> int:
        with SessionLocal.begin() as s:
            new = 0
            for b in found.values():
                row = s.get(LkBond, b["isin"])
                if row is None:
                    s.add(LkBond(**b, active=b["maturity"] > today))
                    new += 1
                else:
                    row.coupon, row.maturity, row.description, row.seen_at = b["coupon"], b["maturity"], b["description"], datetime.utcnow()
                    row.active = b["maturity"] > today
            for row in s.scalars(select(LkBond).where(LkBond.active.is_(True), LkBond.maturity <= today)):
                row.active = False
            s.merge(Preference(key="lk_curve_discovered", value=datetime.utcnow().isoformat(timespec="seconds")))
        return new
    return {"bonds": len(found), "new": retry_locked(write)}


# ---------------------------------------------------------------- prices
def _bars(isin: str, n: int) -> list[dict[str, Any]]:
    from .tv_client import fetch_bars
    return fetch_bars(isin, "1D", n, exchange=EXCHANGE)


def store_bars(s: Session, bond: LkBond, bars: list[dict[str, Any]]) -> int:
    """One bond's daily bars -> lk_bond_prices (clean price, yield, stale flag). Returns rows written."""
    rows = []
    for b in bars:
        d = b["ts"].date() if hasattr(b["ts"], "date") else date.fromisoformat(str(b["ts"])[:10])
        if b.get("close"):
            rows.append((d, float(b["close"])))
    rows.sort()
    dedup: dict[date, float] = {}
    for d, c in rows:
        dedup[d] = c
    days = sorted(dedup)
    flags = stale_flags([dedup[d] for d in days])
    have = {r.date: r for r in s.scalars(select(LkBondPrice).where(LkBondPrice.isin == bond.isin, LkBondPrice.date >= days[0]))} if days else {}
    n = 0
    for d, st in zip(days, flags):
        c = dedup[d]
        y = ytm(c, bond.coupon, bond.maturity, d)
        r = have.get(d)
        if r is None:
            s.add(LkBondPrice(isin=bond.isin, date=d, clean=c, ytm=y, stale=st))
            n += 1
        elif abs(r.clean - c) > 1e-9 or r.stale != st or (r.ytm is None) != (y is None):
            r.clean, r.ytm, r.stale = c, y, st
            n += 1
    return n


def refresh(n: int = 30, fetch: Callable[[str, int], list[dict[str, Any]]] | None = None, pause: float = 0.0) -> dict[str, Any]:
    """The last `n` daily prices of every live bond (n = 2000 for the history). One short transaction per bond."""
    fetch = fetch or _bars
    with SessionLocal() as s:
        bonds = [(b.isin, b.coupon, b.maturity) for b in s.scalars(select(LkBond).where(LkBond.active.is_(True)))]
    out: dict[str, Any] = {"bonds": len(bonds), "rows": 0, "failed": []}
    for isin, cpn, mat in bonds:
        try:
            bars = fetch(isin, n)
        except Exception as exc:  # noqa: BLE001 - one bond must not stop the rest
            out["failed"].append(f"{isin}: {str(exc)[:60]}")
            continue
        if bars:
            def write() -> int:
                with SessionLocal.begin() as s:
                    return store_bars(s, s.get(LkBond, isin), bars)
            try:
                out["rows"] += retry_locked(write)
            except Exception as exc:  # noqa: BLE001 - this bond is tried again next time; the rest go on
                out["failed"].append(f"{isin}: {str(exc)[:60]}")
        if pause:
            time.sleep(pause)
    return out


# ---------------------------------------------------------------- the daily constant-maturity curve
def _series(s: Session, code: str) -> tuple[list[date], list[float]]:
    rows = [(d, v) for d, v in s.execute(select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == code).order_by(MacroDaily.date)).all()
            if v is not None and v > 0]                       # the old CBSL T-bill series has zeros on days without a figure
    return [d for d, _ in rows], [v for _, v in rows]


def _asof(ser: tuple[list[date], list[float]], d: date, max_days: int | None = None) -> tuple[date, float] | None:
    ds, vs = ser
    i = bisect.bisect_right(ds, d) - 1
    if i < 0 or (max_days is not None and (d - ds[i]).days > max_days):
        return None
    return ds[i], vs[i]


def _bills(s: Session) -> dict[str, list[tuple[list[date], list[float]]]]:
    from . import lk_rates as L
    from .quant.rates import TBILL
    return {"3m": [_series(s, L.BILLS[3]), _series(s, TBILL)], "6m": [_series(s, L.BILLS[6])]}


def bill_point(bills: dict[str, list[tuple[list[date], list[float]]]], key: str, d: date) -> tuple[date, float] | None:
    for ser in bills.get(key, []):
        got = _asof(ser, d, BILL_FRESH_DAYS)
        if got:
            return got
    return None


def day_curve(p: dict[str, Any] | None, d: date, bills: dict[str, Any]) -> dict[str, tuple[float, str]]:
    """{tenor: (yield, source)} for one day: the fit inside its range, bills for 3M / 6M when fresh."""
    out: dict[str, tuple[float, str]] = {}
    for yrs, k, _ in TENORS:
        if k in ("3m", "6m") and (b := bill_point(bills, k, d)):
            out[k] = (round(b[1], 4), "auction")
        elif p is not None and covers(p, yrs):
            out[k] = (round(curve_at(p, yrs), 4), "fit")
    return out


def _put_many(s: Session, rows: list[tuple[str, date, float]]) -> None:
    if not rows:
        return
    codes = sorted({c for c, _, _ in rows})
    since = min(d for _, d, _ in rows)
    have = {(r.code, r.date): r for r in s.scalars(select(MacroDaily).where(MacroDaily.code.in_(codes), MacroDaily.date >= since))}
    for c, d, v in rows:
        r = have.get((c, d))
        if r is None:
            r = MacroDaily(code=c, date=d, close=float(v))
            s.add(r)
            have[(c, d)] = r
        else:
            r.close = float(v)


def write_rows(rows: list[tuple[str, date, float]], chunk: int = 3000) -> int:
    """MacroDaily rows in short transactions (a few thousand each), each retried while the database is busy."""
    rows = sorted(rows, key=lambda r: r[1])
    for i in range(0, len(rows), chunk):
        part = rows[i:i + chunk]

        def write() -> None:
            with SessionLocal.begin() as s:
                _put_many(s, part)
        retry_locked(write)
    return len(rows)


def bonds_on(s: Session, d: date) -> list[dict[str, Any]]:
    q = (select(LkBondPrice, LkBond).join(LkBond, LkBond.isin == LkBondPrice.isin).where(LkBondPrice.date == d))
    out = []
    for p, b in s.execute(q).all():
        if p.ytm is None:
            continue
        out.append({"isin": b.isin, "coupon": b.coupon, "maturity": str(b.maturity), "years": round((b.maturity - d).days / 365.25, 3),
                    "price": p.clean, "ytm": p.ytm, "stale": bool(p.stale)})
    return sorted(out, key=lambda x: x["years"])


def build_cm(since: date | None = None) -> dict[str, Any]:
    """Fit every day's bonds (from `since`, or all) and store the constant-maturity curve and the 5 / 7 / 10-year benchmarks."""
    with SessionLocal() as s:
        q = select(LkBondPrice.date, LkBondPrice.ytm, LkBond.maturity).join(LkBond, LkBond.isin == LkBondPrice.isin) \
            .where(LkBondPrice.ytm.is_not(None), LkBondPrice.stale.is_(False))
        if since:
            q = q.where(LkBondPrice.date >= since)
        by_day: dict[date, list[tuple[float, float]]] = {}
        for d, y, mat in s.execute(q).all():
            by_day.setdefault(d, []).append(((mat - d).days / 365.25, y))
        bills = _bills(s)
    rows: list[tuple[str, date, float]] = []
    days = 0
    for d in sorted(by_day):
        p = fit(by_day[d])
        if p is None:
            continue
        days += 1
        for k, (v, _) in day_curve(p, d, bills).items():
            rows.append((CODE[k], d, v))
        for k, code in BENCH_FROM_CURVE.items():
            if covers(p, YEARS[k]):
                rows.append((code, d, round(curve_at(p, YEARS[k]), 4)))
        rows += [(RMS, d, p["rms_bp"]), (NUSED, d, p["n"])]
    write_rows(rows)
    return {"days": days, "values": len(rows)}


def move_dealer_benchmarks() -> int:
    """Once: lk_y5 / lk_y7 used to be the dealer quotes' interpolation; those become lk_dy5 / lk_dy7 and lk_y5 / lk_y7 are
    rebuilt from the curve."""
    from . import lk_rates as L
    n = 0

    def write() -> int:
        with SessionLocal.begin() as s:
            if s.get(Preference, MOVED) is not None:                # a retry after a failed load must not copy the curve's own values
                return 0
            m = 0
            for yrs, dealer in L.DEALER.items():
                old = L.BENCH[yrs]
                # a value the curve itself wrote (same day and value as lk_cm_<n>y) is not a dealer quote: never copy it across.
                # (The Pi's first, failed load moved the dealer rows before this flag existed; a curve update may have run since.)
                cm = {r.date: r.close for r in s.scalars(select(MacroDaily).where(MacroDaily.code == CODE[f"{yrs}y"]))}
                rows = [(dealer, r.date, r.close) for r in s.scalars(select(MacroDaily).where(MacroDaily.code == old))
                        if not (r.date in cm and r.close is not None and cm[r.date] is not None and abs(cm[r.date] - r.close) < 1e-6)]
                _put_many(s, rows)
                m += len(rows)
                s.execute(delete(MacroDaily).where(MacroDaily.code == old))
            s.merge(Preference(key=MOVED, value=datetime.utcnow().isoformat(timespec="seconds")))
        return m
    return retry_locked(write)


# ---------------------------------------------------------------- peers
def refresh_peers(n: int = 30, fetch: Callable[[str, int], list[dict[str, Any]]] | None = None) -> int:
    from .tv_client import fetch_bars
    fetch = fetch or (lambda sym, k: fetch_bars(sym, "1D", k, exchange="TVC"))
    rows = []
    for cc, (sym, _) in PEERS.items():
        try:
            for b in fetch(sym, n) or []:
                d = b["ts"].date() if hasattr(b["ts"], "date") else date.fromisoformat(str(b["ts"])[:10])
                if b.get("close") is not None:
                    rows.append((f"glb_10y_{cc}", d, float(b["close"])))
        except Exception as exc:  # noqa: BLE001
            log.warning("peer 10y %s: %s", sym, exc)
    return write_rows(rows)


# ---------------------------------------------------------------- running it
def update(n: int = 30, alerts: bool = True) -> dict[str, Any]:
    """The daily refresh: new prices, the last 40 days of the curve rebuilt, the peers, then the curve's move alert."""
    if not _lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        out: dict[str, Any] = {"prices": refresh(n)}
        out["curve"] = build_cm(date.today() - timedelta(days=40))
        out["peers"] = refresh_peers(10)
        with SessionLocal.begin() as s:
            s.merge(Preference(key="lk_curve_updated", value=datetime.utcnow().isoformat(timespec="seconds")))
        if alerts:
            from . import rates_alerts
            out["alerts"] = rates_alerts.curve_moves()
        return out
    except Exception as exc:  # noqa: BLE001
        log.warning("yield curve update: %s", exc)
        return {"error": str(exc)[:200]}
    finally:
        _lock.release()


PROGRESS = "lk_curve_progress"


def progress(text: str | None) -> None:
    """What the first-time load is doing now (shown on the RATE page while there is no curve yet)."""
    try:
        with SessionLocal.begin() as s:
            s.merge(Preference(key=PROGRESS, value={"text": text, "at": datetime.utcnow().isoformat(timespec="seconds")} if text else None))
    except Exception as exc:  # noqa: BLE001 - never in the way of the load
        log.debug("curve progress: %s", exc)


def load_state(s: Session) -> dict[str, Any]:
    """For the page when there is no curve yet: how far the first-time load is."""
    p = s.get(Preference, PROGRESS)
    v = p.value if p is not None and isinstance(p.value, dict) else {}
    return {"text": v.get("text"), "at": v.get("at"), "bonds": s.scalar(select(func.count()).select_from(LkBond)) or 0,
            "prices": s.scalar(select(func.count()).select_from(LkBondPrice)) or 0}


def _done() -> None:
    with SessionLocal.begin() as s:
        s.merge(Preference(key=BACKFILLED, value=datetime.utcnow().isoformat(timespec="seconds")))


def resume() -> dict[str, Any]:
    """Every 20 minutes: finish the first-time load if it did not complete (a busy database, a TradingView hiccup). Does
    nothing once it has."""
    if _lock.locked():
        return {"skipped": "running"}
    with SessionLocal() as s:
        if s.get(Preference, BACKFILLED) is not None:
            return {"done": True}
    return catch_up()


def catch_up() -> dict[str, Any]:
    """At start-up: the first time, every bond's history since 2019 and the whole curve (a few minutes); afterwards the
    weekly search for new issues and the daily update."""
    out: dict[str, Any] = {}
    try:
        with SessionLocal() as s:
            done = s.get(Preference, BACKFILLED) is not None
            seen = s.get(Preference, "lk_curve_discovered")
        stale_list = seen is None or not seen.value or (datetime.utcnow() - datetime.fromisoformat(str(seen.value))).days >= 7
        if stale_list or not done:
            progress("Finding the listed bonds…")
            out["discover"] = discover()
        if not done:
            with _lock:
                # first a recent curve (the last 90 days: the page has something to show within a few minutes), then the history
                progress("Reading the latest bond prices (1 of 2)…")
                out["moved"] = move_dealer_benchmarks()
                out["recent"] = refresh(90)
                out["recent_curve"] = build_cm(date.today() - timedelta(days=120))
                out["recent_peers"] = refresh_peers(120)
                progress("Reading each bond's price history since 2019 (2 of 2)…")
                out["prices"] = refresh(2000)
                progress("Building the curve for every day since 2019…")
                out["curve"] = build_cm()
                out["peers"] = refresh_peers(1500)
            if out["prices"]["failed"] or out["recent"]["failed"]:
                progress(f"{len(out['prices']['failed'])} bonds could not be read (the database was busy); trying again in 20 minutes…")
                log.warning("yield curve first load incomplete: %s", (out["prices"]["failed"] or out["recent"]["failed"])[:3])
            else:
                retry_locked(lambda: _done())
                progress(None)
        else:
            out["update"] = update(alerts=False)
    except Exception as exc:  # noqa: BLE001
        log.warning("yield curve catch-up: %s", exc)
        out["error"] = str(exc)[:200]
        progress("The first load stopped (" + str(exc)[:60] + "); trying again in 20 minutes…")
    try:
        from . import lk_ratings
        out["ratings"] = lk_ratings.catch_up()
    except Exception as exc:  # noqa: BLE001
        log.warning("ratings catch-up: %s", exc)
    return out


# ---------------------------------------------------------------- the RATE page's view
def _cm_on(s: Session, d: date) -> tuple[date, dict[str, float]] | None:
    """The curve on the last curve day on or before d."""
    day = s.scalar(select(MacroDaily.date).where(MacroDaily.code == NUSED, MacroDaily.date <= d).order_by(MacroDaily.date.desc()).limit(1))
    if day is None:
        return None
    vals = {r.code: r.close for r in s.scalars(select(MacroDaily).where(MacroDaily.date == day, MacroDaily.code.in_(list(CODE.values()))))}
    return day, {k: vals[c] for k, c in CODE.items() if c in vals}


def _bp(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else round((a - b) * 100, 1)


def view(s: Session, today: date | None = None) -> dict[str, Any] | None:
    """Everything the RATE page's yield curve section shows."""
    from . import lk_rates as L
    today = today or date.today()
    now = _cm_on(s, today)
    if now is None:
        return None
    d0, cur = now
    back = {"w1": 7, "m1": 30, "m6": 182, "y1": 365}
    then = {k: _cm_on(s, d0 - timedelta(days=n)) for k, n in back.items()}
    bills = _bills(s)
    for k in ("3m", "6m"):                                      # an auction read after the curve was built still counts
        if (b := bill_point(bills, k, d0)):
            cur[k] = b[1]
    bonds = bonds_on(s, d0)
    p = fit([(b["years"], b["ytm"]) for b in bonds if not b["stale"]])
    for b in bonds:
        b["fit_gap_bp"] = round((b["ytm"] - curve_at(p, b["years"])) * 100, 1) if p and covers(p, b["years"]) and b["years"] >= MIN_YEARS else None
    opr = L.value_on_or_before(s, L.OPR, d0)
    table = []
    for yrs, k, lab in TENORS:
        if k not in cur:
            continue
        y = cur[k]
        src = "auction" if k in ("3m", "6m") and bill_point(bills, k, d0) else "fit"

        def change(t: tuple[date, dict[str, float]] | None) -> float | None:
            if not t:
                return None
            if k in ("3m", "6m") and (bill_point(bills, k, t[0]) is not None) != (src == "auction"):
                return None                                     # auction then, bonds now (or the reverse): not a market move
            return _bp(y, t[1].get(k))
        row = {"tenor": k, "label": lab, "years": yrs, "yield": y, "source": src, "zero_price": zero_price(y, yrs),
               **{f"ch_{name}": change(t) for name, t in then.items()},
               "vs_policy_bp": _bp(y, opr[1] if opr else None), **par_sensitivity(y, yrs)}
        if src == "auction":
            row["source_date"] = str(bill_point(bills, k, d0)[0])
        table.append(row)

    def spread(a: str, b: str, vals: dict[str, float] | None) -> float | None:
        return _bp(vals.get(a), vals.get(b)) if vals else None
    spreads = []
    for a, b in (("2y", "1y"), ("5y", "2y"), ("10y", "2y"), ("10y", "3m")):
        v = spread(a, b, cur)
        if v is None:
            continue
        m1 = spread(a, b, then["m1"][1]) if then["m1"] else None
        ch = None if m1 is None else round(v - m1, 1)
        spreads.append({"key": f"{a}_{b}", "label": f"{LABEL[a]} vs {LABEL[b]}", "bp": v, "shape": spread_label(v), "ch_m1": ch,
                        "trend": None if ch is None or abs(ch) < 10 else ("steepening" if ch > 0 else "flattening")})
    mx = [k for k in ("10y", "5y", "2y", "1y", "3m") if k in cur]
    matrix = {"tenors": [LABEL[k] for k in mx], "rows": [[_bp(cur[a], cur[b]) for b in mx] for a in mx]}

    # dealer quotes (EconomyNext) for the same day or newer, and how far they sit from the fit
    dealer = L.curve(s)
    dealer_out = None
    if dealer and date.fromisoformat(dealer["date"]) >= d0 - timedelta(days=3):
        gaps = [(q["mid"] - curve_at(p, q["years"])) * 100 for q in dealer["points"] if p and covers(p, q["years"])]
        dealer_out = {**dealer, "gap_bp": round(float(np.median(gaps)), 1) if gaps else None}

    return {"date": str(d0), "curves": {"now": {"date": str(d0), "points": _pts(cur)}, **{k: {"date": str(t[0]), "points": _pts(t[1])} for k, t in then.items() if t and t[0] < d0}},
            "table": table, "spreads": spreads, "matrix": matrix, "bonds": bonds, "dealer": dealer_out,
            "policy": {"value": opr[1], "date": str(opr[0])} if opr else None,
            "fit": {"rms_bp": p["rms_bp"], "n": p["n"], "dropped": p.get("dropped", 0)} if p else None,
            "line": [[round(t, 2), round(curve_at(p, t), 4)] for t in np.arange(max(MIN_YEARS, p["tmin"]), p["tmax"] + 1e-9, 0.1)] if p else [],
            "quality": {"bonds": len(bonds), "stale": sum(1 for b in bonds if b["stale"]), "ice_date": str(d0),
                        "dealer_date": dealer["date"] if dealer else None},
            "history": history(s, today), "spread_series": spread_series(s), "peers": peers(s, cur.get("10y"))}


def _pts(vals: dict[str, float]) -> list[dict[str, Any]]:
    return [{"tenor": k, "label": LABEL[k], "years": YEARS[k], "yield": vals[k]} for _, k, _ in TENORS if k in vals]


HISTORY_TENORS = ("3m", "6m", "1y", "2y", "3y", "5y", "7y", "10y")


def history(s: Session, today: date, first_year: int = 2017) -> list[dict[str, Any]]:
    """The curve at each year end (the last curve day in December), newest first; before the bond prices start, only the
    T-bill yields (auction) are there."""
    from . import lk_rates as L
    from .quant.rates import TBILL
    bills = {"3m": [_series(s, L.BILLS[3]), _series(s, TBILL)], "6m": [_series(s, L.BILLS[6])], "1y": [_series(s, L.BILLS[12])]}
    out = []
    for yr in range(today.year, first_year - 1, -1):
        end = min(date(yr, 12, 31), today)
        got = _cm_on(s, end)
        vals: dict[str, float] = {}
        day = None
        if got and got[0] >= end - timedelta(days=20):
            day, vals = got
        for k in ("3m", "6m", "1y"):
            if k not in vals:
                for ser in bills[k]:
                    b = _asof(ser, end, 25)
                    if b:
                        vals[k] = b[1]
                        day = day or b[0]
                        break
        if not vals:
            continue
        out.append({"year": yr, "date": str(day or end), "partial": yr == today.year, "values": {k: vals.get(k) for k in HISTORY_TENORS},
                    "spread_10_2": _bp(vals.get("10y"), vals.get("2y"))})
    return out


def spread_series(s: Session) -> list[list[Any]]:
    """10Y − 2Y in bp, one point a week (the week's last curve day)."""
    ten = dict(s.execute(select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == CODE["10y"])).all())
    two = dict(s.execute(select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == CODE["2y"])).all())
    week: dict[tuple[int, int], tuple[date, float]] = {}
    for d in sorted(set(ten) & set(two)):
        week[d.isocalendar()[:2]] = (d, round((ten[d] - two[d]) * 100, 1))
    return [[str(d), v] for d, v in sorted(week.values())]


def peers(s: Session, lk10: float | None) -> list[dict[str, Any]]:
    from . import lk_rates as L
    out = []
    for cc, (sym, name) in PEERS.items():
        code = f"glb_10y_{cc}"
        last = L.last(s, code)
        if not last:
            continue
        m1 = L.value_on_or_before(s, code, last[0] - timedelta(days=30))
        out.append({"cc": cc, "name": name, "symbol": sym, "yield": last[1], "date": str(last[0]), "ch_m1": _bp(last[1], m1[1] if m1 else None),
                    "lk_spread_bp": _bp(lk10, last[1])})
    return sorted(out, key=lambda x: -x["yield"])


def status(s: Session) -> dict[str, Any]:
    """For the health page: the curve's last day, the bonds used, stale prices."""
    last = s.scalar(select(MacroDaily.date).where(MacroDaily.code == NUSED).order_by(MacroDaily.date.desc()).limit(1))
    if last is None:
        return {}
    bonds = bonds_on(s, last)
    return {"date": last, "bonds": len(bonds), "stale": sum(1 for b in bonds if b["stale"])}
