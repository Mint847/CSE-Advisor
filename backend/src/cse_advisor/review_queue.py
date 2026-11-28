"""Position reviews (HOLD / TRIM / SELL and the suggested stop for an account's own position) are a full engine run on years
of prices: several seconds on the Raspberry Pi. Adding, editing, selling or deleting a position used to wait for it, so the
PORT page looked frozen and a second press of Add recorded the position twice (25 Nov 2026).

Now the write answers at once and the review runs here, on one background thread. Requests for the same account and
stock that arrive while one is waiting collapse into one run. `SYNC` makes it run inline (the tests)."""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable

log = logging.getLogger(__name__)

SYNC = False
_cv = threading.Condition()
_pending: dict[tuple[str, str], Any] = {}        # (uid, symbol) -> the session factory to use
_running: set[tuple[str, str]] = set()
_thread: threading.Thread | None = None
listeners: list[Callable[[str, str], None]] = []   # called after each review (e.g. to clear a cache)


def _run(uid: str, symbol: str, factory: Any) -> None:
    from . import accounts
    for attempt in (1, 2):           # a delete can remove the review row while this one runs: then it is simply done again
        try:
            with factory.begin() as s:
                accounts.refresh_review(s, uid, symbol)
            break
        except Exception as exc:  # noqa: BLE001 - the evening run will redo it
            if attempt == 2 or type(exc).__name__ != "StaleDataError":
                log.warning("position review %s %s: %s", uid, symbol, exc)
                break
    for f in listeners:
        try:
            f(uid, symbol)
        except Exception:  # noqa: BLE001
            pass


def _worker() -> None:
    while True:
        with _cv:
            while not _pending:
                _cv.wait()
            key = next(iter(_pending))
            factory = _pending.pop(key)
            _running.add(key)
        try:
            _run(key[0], key[1], factory)
        finally:
            with _cv:
                _running.discard(key)


def queue_review(uid: str, symbol: str, factory: Any) -> None:
    """Review this account's position in `symbol` soon (with sessions from `factory`)."""
    global _thread
    if SYNC:
        _run(uid, symbol, factory)
        return
    with _cv:
        _pending[(uid, symbol)] = factory
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_worker, daemon=True, name="position-reviews")
            _thread.start()
        _cv.notify()


def busy(uid: str) -> list[str]:
    """Stocks whose review for this account is waiting or running."""
    with _cv:
        return sorted({k[1] for k in list(_pending) + list(_running) if k[0] == uid})
