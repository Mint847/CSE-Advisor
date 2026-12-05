"""The earnings card's value table and P/E history (4 Dec 2026): forward EPS when it's a profit, the last 12 months when
only the forward figure is a loss (KZOO), book value for a loss-maker (ACME, DOCK), a reason when quarters are missing
(WLTH); and the P/E at each quarter-end with gaps for loss-making 12 months."""
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor.analysis import earnings as E
from cse_advisor.analysis.eps_reader import q_back
from cse_advisor.db import Base, MarketClose

LATEST = date(2026, 9, 30)


def quarters(*eps):
    """EPS for consecutive quarters ending at LATEST (oldest first)."""
    n = len(eps)
    return {q_back(LATEST, n - 1 - i): v for i, v in enumerate(eps)}


def test_forward_profit_uses_the_forward_eps():
    c = E.card(quarters(1.0, 1.0, 1.0, 1.5), LATEST, 40.0)
    out = E.values_at(c, 40.0, [], SimpleNamespace(eps=1.5), None, None, "X")
    assert out["grid_basis"] == "forward" and out["grid"] and out["grid_note"] is None
    assert out["grid"][0]["value"] == pytest.approx(c["fwd_ttm"] * c["pe"], rel=1e-3)


def test_only_the_forward_figure_a_loss_values_on_the_last_12_months():
    # KZOO-like: a profitable year, then a loss-making quarter that the forward figure assumes repeats
    c = E.card(quarters(0.5, 0.4, 0.3, -0.6), LATEST, 7.5)
    assert c["fwd_ttm"] < 0 < c["ttm"]
    out = E.values_at(c, 7.5, [], SimpleNamespace(eps=-0.6), None, None, "KZOO")
    assert out["grid_basis"] == "ttm" and out["grid"] and "last 12 months" in out["grid_note"]
    assert all(g["value"] == pytest.approx(c["ttm"] * g["per"], abs=0.01) for g in out["grid"])


def test_a_loss_maker_is_valued_on_book():
    c = E.card(quarters(-0.3, -0.4, -0.2, -0.5), LATEST, 4.3)
    out = E.values_at(c, 4.3, [], SimpleNamespace(eps=-0.5), {"value": 0.694, "period_end": date(2026, 9, 30)}, 1.3, "ACME")
    assert out["grid"] == [] and out["grid_basis"] == "book" and "made a loss" in out["grid_note"]
    labels = {g["label"]: g for g in out["book_grid"]}
    assert labels["Book value"]["value"] == pytest.approx(0.69, abs=0.01) and labels["CSE market P/BV"]["per"] == 1.3
    out = E.values_at(c, 4.3, [], SimpleNamespace(eps=-0.5), None, 1.3, "ACME")                      # no book value either
    assert out["book_grid"] == [] and "no book value" in out["grid_note"]


def test_missing_quarters_say_which():
    c = E.card({LATEST: 0.2, q_back(LATEST, 3): 0.1}, LATEST, 10.3)
    out = E.values_at(c, 10.3, [], SimpleNamespace(eps=0.2), None, None, "WLTH")
    assert out["grid"] == [] and out["grid_basis"] is None and "2026-06-30" in out["grid_note"]


def test_pe_history_at_each_quarter_end_with_gaps_for_losses():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    eps = quarters(1.0, 1.0, 1.0, 1.0, -5.0, 1.0, 1.0, 1.0, 1.0)     # a big loss in the 5th quarter: four 12-month windows are losses
    for i in range(12):
        q = q_back(LATEST, 11 - i)
        s.add(MarketClose(symbol="X", date=q, close=40.0 + i, volume=1000.0))
    s.commit()
    h = E.pe_history(s, "X", eps, LATEST, 12, 50.0)
    pts = {p["period"]: p for p in h["points"]}
    assert len(h["points"]) == 6                                    # 9 quarters of EPS give 6 full 12-month windows
    for k in (4, 3, 2, 1):                                          # every 12 months that includes the loss quarter
        assert pts[str(q_back(LATEST, k))]["loss"] and pts[str(q_back(LATEST, k))]["pe"] is None
    assert not pts[str(q_back(LATEST, 5))]["loss"] and pts[str(q_back(LATEST, 5))]["pe"] is not None
    last = pts[str(LATEST)]
    assert last["ttm"] == 4.0 and last["price"] == 51.0 and last["pe"] == pytest.approx(51.0 / 4.0, abs=0.01)
    assert h["now"] == pytest.approx(50.0 / 4.0, abs=0.01)
