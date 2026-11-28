"""PORT speed and safety (25 Nov 2026: one ACME buy was recorded three times because Add took seconds to answer):
writes answer without waiting for the position review, an identical add is refused, positions can be deleted in bulk,
and the shared positions build is cleared by every change."""
import threading
import time

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import accounts, ingest, review_queue
from cse_advisor.db import LOCAL_UID, Base, Note, Position, PositionReview, Security, WatchlistItem


@pytest.fixture()
def S():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, expire_on_commit=False)


@pytest.fixture()
def client(S, monkeypatch):
    from fastapi.testclient import TestClient
    from cse_advisor import main
    monkeypatch.delenv("FIREBASE_PROJECT_ID", raising=False)
    monkeypatch.setattr(main, "SessionLocal", S)
    monkeypatch.setattr(ingest, "SessionLocal", S)
    with S.begin() as s:
        for sym in ("ACME.N0000", "JKH.N0000"):
            s.add(Security(symbol=sym, cse_id=1, name=sym))
            s.add(WatchlistItem(user_id=LOCAL_UID, symbol=sym))
    return TestClient(main.app)


BUY = {"symbol": "ACME.N0000", "entry_date": "2026-11-25", "entry_price": 5.68, "quantity": 23500}


def test_add_answers_without_waiting_for_the_review(client, monkeypatch):
    monkeypatch.setattr(review_queue, "SYNC", False)
    started = threading.Event()

    def slow(s, uid, sym):
        started.set()
        time.sleep(1.5)
    monkeypatch.setattr(accounts, "refresh_review", slow)
    t0 = time.monotonic()
    r = client.post("/api/positions", json=BUY)
    assert r.status_code == 200 and r.json()["review"] == "updating"
    assert time.monotonic() - t0 < 1.0
    assert started.wait(2)
    row = client.get("/api/positions").json()[0]
    assert row["review_updating"] is True


def test_reviews_for_one_stock_collapse_into_one_run(monkeypatch):
    monkeypatch.setattr(review_queue, "SYNC", False)
    runs, gate = [], threading.Event()

    def rec(s, uid, sym):
        gate.wait(2)
        runs.append(sym)
    monkeypatch.setattr(accounts, "refresh_review", rec)

    class F:                                              # a session factory that does nothing
        def begin(self):
            import contextlib
            return contextlib.nullcontext(None)
    review_queue.queue_review("u", "BLOCK", F())         # occupies the worker
    for _ in range(5):
        review_queue.queue_review("u", "ACME", F())
    gate.set()
    for _ in range(50):
        if not review_queue.busy("u"):
            break
        time.sleep(0.05)
    assert runs.count("ACME") == 1 and runs.count("BLOCK") == 1


def test_an_identical_second_add_is_refused(client, monkeypatch):
    monkeypatch.setattr(accounts, "refresh_review", lambda s, uid, sym: None)
    assert client.post("/api/positions", json=BUY).status_code == 200
    r = client.post("/api/positions", json=BUY)
    assert r.status_code == 400 and "already recorded" in r.json()["detail"]
    assert client.post("/api/positions", json={**BUY, "quantity": 100}).status_code == 200     # a different lot is fine
    assert len(client.get("/api/positions").json()) == 2


def test_delete_all_by_scope_keeps_notes_and_drops_reviews(client, S, monkeypatch):
    monkeypatch.setattr(accounts, "refresh_review", lambda s, uid, sym: None)
    for body in (BUY, {**BUY, "quantity": 100}, {**BUY, "symbol": "JKH.N0000"}):
        assert client.post("/api/positions", json=body).status_code == 200
    pid = client.get("/api/positions").json()[0]["id"]
    assert client.post(f"/api/positions/{pid}/close", json={"exit_date": "2026-11-25", "exit_price": 6}).status_code == 200
    with S.begin() as s:
        s.add(Note(user_id=LOCAL_UID, symbol="ACME.N0000", position_id=pid, body="why I sold", tags=["review"]))
        s.add(PositionReview(user_id=LOCAL_UID, symbol="JKH.N0000", position_id=1, date=__import__("datetime").date(2026, 11, 25),
                             verdict="HOLD", score=1, recommendation={}))
    assert client.delete("/api/positions?scope=closed").json()["deleted"] == 1
    assert all(not p["closed"] for p in client.get("/api/positions").json())
    assert client.delete("/api/positions?scope=all").json()["deleted"] == 2
    assert client.get("/api/positions").json() == []
    with S() as s:
        assert s.scalar(select(Note.body)) == "why I sold"                     # the note stays, on the stock
        assert s.scalar(select(Note.position_id)) is None
        assert s.scalars(select(PositionReview)).all() == []
    assert client.delete("/api/positions?scope=everything").status_code == 422


def test_the_shared_build_is_cleared_by_a_change(client, monkeypatch):
    from cse_advisor import main
    monkeypatch.setattr(accounts, "refresh_review", lambda s, uid, sym: None)
    assert client.get("/api/positions").json() == []
    assert LOCAL_UID in main._POS_MEMO
    client.post("/api/positions", json=BUY)
    assert len(client.get("/api/positions").json()) == 1                      # not the empty list from the memo
    pid = client.get("/api/positions").json()[0]["id"]
    client.delete(f"/api/positions/{pid}")
    assert client.get("/api/positions").json() == []
