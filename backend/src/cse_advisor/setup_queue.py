"""Setting up newly added stocks, one step at a time on one background thread (1 Dec 2026).

Adding a stock used to start its slow background work at once, on a thread of its own: the intraday bars from
TradingView and the cash flow pages of its statements. Adding four banks in a row ran eight of those side by side on the
Raspberry Pi; they fought over the database's write lock, and stocks whose save waited past 20 s were left without a
price history or an analysis (N/A on the watchlist) until the evening run. Nothing retried a failed first analysis.

Now every such step goes through this queue and runs one after another:
- "analyse": the stock's first analysis, fetching its daily history first when it has too little. Skipped once the
  stock has an analysis. Retried after 1, 3 and 10 minutes when the database is busy or the CSE doesn't answer.
- "intraday": its TradingView intraday bars (skipped when it already has them).
- "cashflow": its statements' cash flow pages, then its intrinsic value.
- "earnings": its statement list, then the statements of any of its last 8 quarters TradingView hasn't got, so its EPS,
  P/E and fiscal-year sections are complete from the start (LWL, 14 Dec 2026: two quarters were missing for good).
A step already waiting is not queued twice. A stock taken off every list meanwhile is skipped. `ENABLED` is off in tests.
"""
from __future__ import annotations

import heapq
import itertools
import logging
import threading
import time
from typing import Any, Callable

log = logging.getLogger(__name__)

ENABLED = True
WORKER = True                            # off in the queue's own tests, which run the steps with run_one()
RETRY_DELAYS = (60, 180, 600)            # seconds before each retry of a step that failed
_cv = threading.Condition()
_heap: list[tuple[float, int, str, str, int]] = []      # (due, order, step, symbol, attempt)
_queued: set[tuple[str, str]] = set()
_order = itertools.count()
_thread: threading.Thread | None = None
current: dict[str, Any] = {}             # what is running now (for the log / a status line)


def _tracked(symbol: str) -> bool:
    from . import ingest
    from .db import SessionLocal
    with SessionLocal() as s:
        return symbol in set(ingest.watchlist_symbols(s))


def step_analyse(symbol: str) -> bool:
    """The first analysis; fetches the daily history first when there is too little. True = done (or not needed)."""
    from sqlalchemy import func, select

    from . import engine as eng
    from . import ingest
    from .db import Analysis, Security, SessionLocal
    if not _tracked(symbol):
        return True
    with SessionLocal() as s:
        if s.scalar(select(func.count()).select_from(Analysis).where(Analysis.symbol == symbol)):
            return True
    with SessionLocal.begin() as s:
        r = eng.analyze_symbol(s, symbol)
    if r is not None:
        return True
    # too little history: fetch it (cse.lk's year, then TradingView's older years), then try again
    with SessionLocal.begin() as s:
        sec = s.get(Security, symbol)
        if sec is None:
            return True
        ingest.backfill_history(s, sec)
    with SessionLocal.begin() as s:
        sec = s.get(Security, symbol)
        if sec is not None and not ingest.has_deep_history(s, symbol):
            ingest.backfill_deep_history(s, sec)
    with SessionLocal.begin() as s:
        r = eng.analyze_symbol(s, symbol)
    return r is not None


def step_intraday(symbol: str) -> bool:
    from . import intraday
    from .db import SessionLocal
    if not _tracked(symbol):
        return True
    with SessionLocal() as s:
        if intraday.has_intraday(s, symbol):
            return True
    with SessionLocal.begin() as s:
        got = intraday.backfill_intraday(s, symbol, full=True)
    intraday._CACHE.clear()
    log.info("intraday backfill %s: %s", symbol, got)
    return True


def step_cashflow(symbol: str) -> bool:
    from . import cashflow_data, value_store
    got = cashflow_data.backfill([symbol], max_reads=10)
    value_store.snapshot_all([symbol])
    log.info("cash flows for new stock %s: %s", symbol, got)
    return True


def step_earnings(symbol: str) -> bool:
    from . import earnings_data, ingest
    from .db import SessionLocal
    with SessionLocal.begin() as s:
        ingest.sync_reports(s, symbol)
    got = earnings_data.fill_gaps([symbol], max_reads=12)
    log.info("statements for new stock %s: %s", symbol, [(r.get("period"), r.get("status"), r.get("eps")) for r in got["read"]])
    return True


STEPS: dict[str, Callable[[str], bool]] = {"analyse": step_analyse, "intraday": step_intraday, "cashflow": step_cashflow,
                                           "earnings": step_earnings}


def add(step: str, symbol: str, delay: float = 0.0, attempt: int = 0) -> bool:
    """Queue one step for one stock. False when the queue is off or the step is already waiting."""
    global _thread
    if not ENABLED or step not in STEPS:
        return False
    with _cv:
        if (step, symbol) in _queued:
            return False
        _queued.add((step, symbol))
        heapq.heappush(_heap, (time.monotonic() + delay, next(_order), step, symbol, attempt))
        if WORKER and (_thread is None or not _thread.is_alive()):
            _thread = threading.Thread(target=_worker, daemon=True, name="stock-setup")
            _thread.start()
        _cv.notify()
    return True


def new_stock(symbol: str, analysed: bool = False) -> None:
    """Everything a newly added stock still needs, in order: its analysis (unless done), intraday bars, cash flows."""
    if not analysed:
        add("analyse", symbol)
    add("intraday", symbol)
    add("earnings", symbol)
    add("cashflow", symbol)


def pending() -> list[dict[str, Any]]:
    with _cv:
        return [{"step": st, "symbol": sym, "in_s": max(0, round(due - time.monotonic())), "attempt": a} for due, _, st, sym, a in sorted(_heap)]


def run_one(now: float | None = None) -> tuple[str, str, bool] | None:
    """Run the first step that is due (the worker's loop body; the tests call it directly)."""
    with _cv:
        if not _heap or _heap[0][0] > (now if now is not None else time.monotonic()):
            return None
        _, _, step, sym, attempt = heapq.heappop(_heap)
        _queued.discard((step, sym))
        current.update(step=step, symbol=sym, attempt=attempt)
    try:
        ok = STEPS[step](sym)
    except Exception as exc:  # noqa: BLE001 - "database is locked", the CSE not answering: tried again later
        log.warning("stock setup %s %s (attempt %d): %s", step, sym, attempt + 1, exc)
        ok = False
    finally:
        current.clear()
    if not ok:
        if attempt < len(RETRY_DELAYS):
            with _cv:                                     # re-queued directly: add() would refuse while ENABLED is off
                if (step, sym) not in _queued:
                    _queued.add((step, sym))
                    heapq.heappush(_heap, (time.monotonic() + RETRY_DELAYS[attempt], next(_order), step, sym, attempt + 1))
                    _cv.notify()
        else:
            log.warning("stock setup %s %s gave up after %d attempts: the evening run will do it", step, sym, attempt + 1)
    return step, sym, ok


def _worker() -> None:
    while True:
        with _cv:
            while not _heap or _heap[0][0] > time.monotonic():
                _cv.wait(None if not _heap else max(0.5, _heap[0][0] - time.monotonic()))
        run_one()


def clear() -> None:
    with _cv:
        _heap.clear()
        _queued.clear()
