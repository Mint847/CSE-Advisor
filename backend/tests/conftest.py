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
    from cse_advisor.db import Base
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    for mod in (world_earnings, world_alerts, ipo_watch, lk_rates, rates_alerts, rates_study, world_live, rates_sensitivity, dividends, insiders, flows, drivers, fxcom,
                llm, notify, brief, ask, factor_links, impact_alerts, policy):
        monkeypatch.setattr(mod, "SessionLocal", S)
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
    yield
