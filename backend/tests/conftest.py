"""Safety net for every test: the world modules (GLB results, world alerts, IPOs) get an empty in-memory database unless
a test gives them its own, so no test can write to the real one (it did once, 19 Nov 2026: a world_move alert)."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@pytest.fixture(autouse=True)
def _world_modules_use_a_test_database(monkeypatch, tmp_path):
    from cse_advisor import ask, brief, dividends, drivers, flows, fxcom, insiders, ipo_watch, llm, notify, lk_rates, rates_alerts, rates_sensitivity, rates_study, world_alerts, world_earnings, world_live
    from cse_advisor import world_sources as ws
    from cse_advisor import event_lens, factor_links, impact_alerts, policy, routed_study
    from cse_advisor import cashflow_data, value_store
    from cse_advisor import lk_curve, lk_ratings
    from cse_advisor import instruments, instruments_api
    from cse_advisor import admin_prices, econ_api, lk_econ, releases
    from cse_advisor import lk_imf, lk_isb
    from cse_advisor import earnings_api, earnings_data
    from cse_advisor.db import Base
    import pandas as _pd
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    for mod in (world_earnings, world_alerts, ipo_watch, lk_rates, rates_alerts, rates_study, world_live, rates_sensitivity, dividends, insiders, flows, drivers, fxcom,
                llm, notify, brief, ask, factor_links, impact_alerts, policy, cashflow_data, value_store, lk_curve, lk_ratings,
                instruments, instruments_api, admin_prices, econ_api, lk_econ, releases, lk_imf, lk_isb, earnings_api, earnings_data):
        monkeypatch.setattr(mod, "SessionLocal", S)
    monkeypatch.setattr(instruments, "fetch", lambda code, n, retry_after=0: _pd.DataFrame())   # never TradingView from a test
    monkeypatch.setattr(instruments, "_scan", lambda tv: None)
    monkeypatch.setattr(instruments, "_quote_cache", {})
    monkeypatch.setattr(lk_econ, "fetch", lambda sym, n=400: [])                                # never TradingView from a test
    monkeypatch.setattr(lk_isb, "fetch", lambda isin, n: _pd.DataFrame())                      # never TradingView from a test
    monkeypatch.setattr(instruments, "daily_bars", lambda tv, n: _pd.DataFrame())
    monkeypatch.setattr(lk_isb, "discover", lambda get=None: {"bonds": 0, "new": 0})          # no symbol search from a test
    monkeypatch.setattr(value_store, "BACKGROUND", False)               # no background statement downloads from a test
    from cse_advisor import setup_queue
    monkeypatch.setattr(setup_queue, "ENABLED", False)                  # no background stock set-up from a test
    setup_queue.clear()
    from cse_advisor.breakouts import deliver as brk_deliver, eod as brk_eod, levels as brk_levels, live as brk_live
    for mod in (brk_deliver, brk_eod, brk_levels, brk_live):
        monkeypatch.setattr(mod, "SessionLocal", S)
    monkeypatch.setattr(brk_live, "watcher", brk_live.Watcher())
    from cse_advisor.breakouts import study as brk_study
    monkeypatch.setattr(brk_study, "SessionLocal", S)
    monkeypatch.setattr(brk_study, "PATH", tmp_path / "breakout_study.json")
    monkeypatch.setattr(brk_study, "_saved", {})
    import pandas as _pd
    monkeypatch.setattr(brk_levels, "_untracked_bars", lambda s, sym, d: _pd.DataFrame())   # never TradingView from a test
    from cse_advisor import value_study
    monkeypatch.setattr(value_study, "PATH", tmp_path / "value_study.json")
    monkeypatch.setattr(value_study, "_saved", {})
    monkeypatch.setattr(value_study, "SessionLocal", S)
    from cse_advisor.analysis import cashflow as cash_reading
    monkeypatch.setattr(cash_reading, "_peer_cache", {})
    monkeypatch.setattr(routed_study, "PATH", tmp_path / "routed_events.json")
    monkeypatch.setattr(routed_study, "_saved", {})
    monkeypatch.setattr(routed_study, "SessionLocal", S)
    for mod in (rates_sensitivity, rates_study, factor_links):   # their saved JSON files: a fresh temporary one each test
        monkeypatch.setattr(mod, "PATH", tmp_path / f"{mod.__name__.rsplit('.', 1)[-1]}.json")
        monkeypatch.setattr(mod, "_cache", {})
    monkeypatch.setattr(ws, "_mark", lambda *a, **k: None)
    event_lens.forget()                                                   # the event layer's memo: never across tests
    monkeypatch.setattr(event_lens, "_pooled_cache", {})
    monkeypatch.setattr(notify, "KEY_FILE", tmp_path / "vapid.pem")     # never the real signing keys
    monkeypatch.setattr(notify, "_dev_cache", {"at": __import__("datetime").datetime.min, "n": 0})
    from cse_advisor import review_queue
    monkeypatch.setattr(review_queue, "SYNC", True)                      # position reviews inline, so tests see them at once
    import sys
    main = sys.modules.get("cse_advisor.main")
    if main is not None:                                                  # in-process caches must not leak between tests
        main._POS_MEMO.clear()
        main._EXIT_CACHE.clear()
        main._ROWS_MEMO.clear()
    yield
