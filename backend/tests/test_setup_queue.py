"""Setting up newly added stocks (1 Dec 2026): one step at a time on one background thread, a failed analysis retried,
and the intraday download finished before anything is written (it used to hold the database's write lock)."""
import pytest

from cse_advisor import setup_queue


# ---------------------------------------------------------------- setting up new stocks
@pytest.fixture()
def Q(monkeypatch):
    monkeypatch.setattr(setup_queue, "ENABLED", True)
    monkeypatch.setattr(setup_queue, "WORKER", False)
    setup_queue.clear()
    ran = []
    fails = {"analyse": 1}

    def step(name):
        def f(sym):
            ran.append((name, sym))
            if fails.get(name):
                fails[name] -= 1
                raise RuntimeError("database is locked")
            return True
        return f
    monkeypatch.setattr(setup_queue, "STEPS", {k: step(k) for k in ("analyse", "intraday", "cashflow")})
    yield ran
    setup_queue.clear()


def test_new_stocks_are_set_up_one_step_at_a_time_and_a_failed_analysis_is_retried(Q):
    setup_queue.new_stock("AAA.N0000")
    setup_queue.new_stock("BBB.N0000", analysed=True)
    assert setup_queue.add("intraday", "AAA.N0000") is False                  # already waiting: not twice
    far = 10 ** 12
    while setup_queue.run_one(now=far):
        pass
    assert Q == [("analyse", "AAA.N0000"), ("intraday", "AAA.N0000"), ("cashflow", "AAA.N0000"),
                 ("intraday", "BBB.N0000"), ("cashflow", "BBB.N0000"), ("analyse", "AAA.N0000")]   # the busy one, again later
    assert setup_queue.pending() == []


def test_the_intraday_download_finishes_before_anything_is_written(monkeypatch):
    from cse_advisor import intraday, tv_client
    order = []
    import pandas as pd

    def fetch(sym, tf, n):
        order.append(("fetch", tf))
        return [{"ts": pd.Timestamp("2026-11-28 10:00"), "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}]
    monkeypatch.setattr(tv_client, "fetch_bars", fetch)
    monkeypatch.setattr(intraday, "cfg", lambda: {"tradingview": True, "tv_bars": 300, "tv_refresh_bars": 300})
    monkeypatch.setattr(intraday, "resample", lambda df, tf: df)
    monkeypatch.setattr(intraday, "_replace", lambda s, sym, tf, src, df: order.append(("write", tf)) or 1)
    intraday.backfill_intraday(None, "AAA.N0000", full=True)
    kinds = [k for k, _ in order]
    assert kinds.index("write") == kinds.count("fetch") and kinds.count("write") == kinds.count("fetch")
