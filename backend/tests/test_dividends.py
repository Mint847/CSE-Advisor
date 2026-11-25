"""Dividends and corporate actions for every listed company (saved cse.lk responses), the DVD figures, the XD-day study,
PORT income (the ledger, profit by month, the cash balance) and the dividend alerts."""
import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from cse_advisor import dividends as D
from cse_advisor import income
from cse_advisor.db import AlertEvent, CashMove, CorpEvent, DividendReceipt, ListedMeta, MarketClose, Position, UserAlert, WatchlistItem

FIX = Path(__file__).parent / "fixtures" / "dividends"
APPROVED = json.loads((FIX / "approved.json").read_text())
TYPED = json.loads((FIX / "typed.json").read_text())
MELS_LIST = json.loads((FIX / "company_mels.json").read_text())
LISTED = ["MELS.N0000", "DIST.N0000", "PARA.N0000", "NHL.N0000", "ABC.N0000", "ABC.X0000"]


class FakeCSE:
    def __init__(self):
        self.typed_calls = 0

    def approved_announcements(self):
        return APPROVED

    def announcement_typed(self, aid):
        self.typed_calls += 1
        return TYPED.get(str(aid)) or TYPED.get(f"m{aid}") or {"reqBaseAnnouncement": {"id": aid, "dType": ""}}

    def announcement_detail(self, aid):                   # generic disclosures: a board notice, not about a stake
        return {"reqBaseAnnouncement": {"id": aid, "symbol": "MELS"}, "reqAnnouncementDocs": [{"fileUrl": "x/Board subcommittees_1.pdf"}]}

    def announcements(self, sym):
        return MELS_LIST if sym == "MELS.N0000" else []


@pytest.fixture()
def S():
    S = D.SessionLocal
    with S.begin() as s:
        for sym in LISTED:
            s.add(ListedMeta(symbol=sym, name=sym.split(".")[0] + " PLC", sector="Finance"))
    return S


def ev(sym, xd, dps, pay=None, aid=1, label=None, announced=None):
    return CorpEvent(announcement_id=aid, symbol=sym, category="CASH DIVIDEND", kind="cash_dividend", xd=xd, payment=pay, dps=dps,
                     label=label, announced=announced or xd - timedelta(days=14), event={})


# ---------------------------------------------------------------- reading cse.lk's records
def test_typed_dividend_and_dealing_become_rows():
    smap = D.symbol_map(LISTED)
    assert smap["ABC"] == {"N": "ABC.N0000", "X": "ABC.X0000"}
    mels = next(a for a in APPROVED if a["announcementId"] == 40125)
    rows = D.rows_from_typed(mels, TYPED["40125"], smap)
    assert len(rows) == 1 and rows[0]["symbol"] == "MELS.N0000" and rows[0]["dps"] == 2.75
    assert rows[0]["xd"] == date(2026, 12, 2) and rows[0]["payment"] == date(2026, 12, 18) and rows[0]["label"] == "First interim 2026/27"
    deal = next(a for a in APPROVED if a["announcementId"] == 40152)
    d = D.rows_from_typed(deal, TYPED["40152"], smap)
    assert d[0]["symbol"] == "PARA.N0000" and d[0]["kind"] == "dealing" and d[0]["event"]["kind"] == "dealing"
    assert D.rows_from_typed(mels, TYPED["40125"], {}) == []                     # not a listed share the app knows
    assert D.kind_of("CASH DIVIDEND (DATES TO BE NOTIFIED)") == "cash_dividend" and D.kind_of("RESIGNATION OF DIRECTORS") is None


def test_voting_and_non_voting_shares_each_get_a_row():
    base = {"reqBaseAnnouncement": {"dType": "CashDividendWithDates", "symbol": "ABC", "votingDivPerShare": 2.0, "nonVotingDivPerShare": 2.0,
                                    "xd": "02 Dec 2026", "payment": "18 Dec 2026", "typeFinalInt": True, "financialYear": "2025/26"}}
    rows = D.rows_from_typed({"announcementId": 9, "announcementCategory": "CASH DIVIDEND"}, base, D.symbol_map(LISTED))
    assert [r["symbol"] for r in rows] == ["ABC.N0000", "ABC.X0000"] and rows[0]["label"] == "Final 2025/26"


def test_poll_reads_each_announcement_once(S):
    c = FakeCSE()
    out = D.poll_recent(c)
    assert out["read"] >= 4 and out["new_rows"] >= 3
    with S() as s:
        kinds = {(e.symbol, e.kind) for e in s.scalars(select(CorpEvent))}
    assert ("MELS.N0000", "cash_dividend") in kinds and ("PARA.N0000", "dealing") in kinds
    calls = c.typed_calls
    assert D.poll_recent(c)["read"] == 0 and c.typed_calls == calls


def test_backfill_is_resumable_and_respects_the_lookback(S):
    c = FakeCSE()
    out = D.backfill(c, today=date(2026, 11, 24))
    assert out["companies"] == len(D.symbol_map(LISTED)) and out["left"] == 0
    with S() as s:
        divs = D.cash_dividends(s, "MELS.N0000")
        assert D.backfill_state(s)["finished"]
    assert [d["xd"] for d in divs] == [date(2025, 12, 3), date(2026, 3, 5), date(2026, 7, 8), date(2026, 12, 2)]
    assert D.backfill(c, today=date(2026, 11, 24))["companies"] == 0             # nothing left to do


# ---------------------------------------------------------------- DVD figures
def test_a_dividend_announced_twice_counts_once_and_the_ranking(S):
    t = date(2026, 11, 24)
    with S.begin() as s:
        s.add(ev("MELS.N0000", date(2026, 3, 5), 2.75, aid=1))
        s.add(ev("MELS.N0000", date(2026, 3, 5), 2.75, aid=2))                    # the same dividend, announced again
        s.add(ev("MELS.N0000", date(2026, 12, 2), 2.75, date(2026, 12, 18), aid=3, label="First interim 2026/27"))
        s.add(ev("DIST.N0000", date(2025, 6, 1), 9.0, aid=4))                     # over a year ago
        s.add(MarketClose(symbol="MELS.N0000", date=t, close=110.0))
        s.add(MarketClose(symbol="DIST.N0000", date=t, close=50.0))
    with S() as s:
        assert len(D.cash_dividends(s, "MELS.N0000")) == 2
        rk = {r["symbol"]: r for r in D.ranking(s, t)}
        up = D.upcoming(s, t, mine={"MELS.N0000"})
    assert rk["MELS.N0000"]["ttm_dps"] == 2.75 and rk["MELS.N0000"]["yield"] == pytest.approx(2.75 / 110)
    assert rk["MELS.N0000"]["next_xd"] == date(2026, 12, 2) and "DIST.N0000" not in rk          # nothing in 12 months, nothing coming
    assert len(up) == 1 and up[0]["mine"] and up[0]["sessions_to_xd"] == 6 and up[0]["last_cum_day"] == "2026-12-01"


def test_xd_drop_on_raw_closes():
    closes = [(date(2026, 3, 3), 100.0), (date(2026, 3, 4), 101.0), (date(2026, 3, 5), 98.5)]
    x = D.xd_drop(closes, date(2026, 3, 5), 2.75)
    assert x["drop"] == 2.5 and x["ratio"] == pytest.approx(2.5 / 2.75) and x["div_pct"] == pytest.approx(2.75 / 101)
    assert D.xd_drop(closes, date(2026, 3, 20), 2.75) is None                  # no close near the XD day
    assert D.xd_drop([(date(2026, 3, 4), 100.0), (date(2026, 3, 5), 50.0)], date(2026, 3, 5), 2.0) is None   # a split, not a dividend


def test_xd_study_skips_tiny_dividends(S):
    with S.begin() as s:
        s.add(ev("MELS.N0000", date(2026, 3, 5), 2.75, aid=1))
        s.add(ev("DIST.N0000", date(2026, 3, 5), 0.10, aid=2))                    # 0.1% of the price: the tick swamps it
        for sym, p0, p1 in (("MELS.N0000", 101.0, 98.5), ("DIST.N0000", 100.0, 99.0)):
            s.add(MarketClose(symbol=sym, date=date(2026, 3, 4), close=p0))
            s.add(MarketClose(symbol=sym, date=date(2026, 3, 5), close=p1))
    with S() as s:
        st = D.xd_study(s, today=date(2026, 11, 24))
    assert st["n"] == 1 and st["median_ratio"] == pytest.approx(2.5 / 2.75)


# ---------------------------------------------------------------- PORT income
def _book(s, uid="u"):
    s.add(Position(user_id=uid, symbol="MELS.N0000", entry_date=date(2025, 10, 1), entry_price=90.0, quantity=600))
    # a part sale stored as its own closed row: 400 sold on the XD day still get that dividend; sold before the next one
    s.add(Position(user_id=uid, symbol="MELS.N0000", entry_date=date(2025, 10, 1), entry_price=90.0, quantity=400, closed=True,
                   exit_date=date(2026, 3, 5), exit_price=105.0))


def test_shares_held_and_the_ledger(S):
    t = date(2026, 11, 24)
    with S.begin() as s:
        _book(s)
        s.add(ev("MELS.N0000", date(2026, 3, 5), 2.75, date(2026, 3, 20), aid=1))
        s.add(ev("MELS.N0000", date(2026, 7, 8), 3.25, date(2026, 7, 24), aid=2))
        s.add(ev("MELS.N0000", date(2026, 12, 2), 2.75, date(2026, 12, 18), aid=3))
        s.add(ev("MELS.N0000", date(2025, 9, 1), 5.0, aid=4))                      # before the first buy
    with S() as s:
        pos = income._positions(s, "u")
        assert income.held_on(pos, "MELS.N0000", date(2026, 3, 5)) == 1000
        assert income.held_on(pos, "MELS.N0000", date(2026, 7, 8)) == 600
        assert income.held_on(pos, "MELS.N0000", date(2025, 10, 1)) == 0           # bought on the XD day: no dividend
        led = income.ledger(s, "u", t)
    assert [(r["xd"], r["shares"], r["status"]) for r in led] == [
        (date(2026, 12, 2), 600, "expected"), (date(2026, 7, 8), 600, "paid"), (date(2026, 3, 5), 1000, "paid")]
    assert led[2]["gross"] == 2750 and led[2]["net"] == pytest.approx(2337.5)
    with S.begin() as s:
        s.add(DividendReceipt(user_id="u", symbol="MELS.N0000", xd=date(2026, 7, 8), status="not_received"))
    with S() as s:
        sm = income.summary(s, "u", t)
    assert sm["totals"]["all_time"] == pytest.approx(2337.5) and sm["totals"]["expected"] == pytest.approx(600 * 2.75 * 0.85)
    m = {r["period"]: r for r in sm["profit"]["months"]}
    f = income.fee()
    assert m["2026-03"]["realised"] == pytest.approx(400 * (105 * (1 - f) - 90 * (1 + f)), abs=0.01) and m["2026-03"]["dividends"] == pytest.approx(2337.5)
    assert "2026-07" not in m                                                      # marked not received
    assert sm["cash"] is None                                                      # no deposit recorded: no cash balance


def test_cash_balance_from_the_first_deposit(S):
    t = date(2026, 11, 24)
    with S.begin() as s:
        _book(s)
        s.add(CashMove(user_id="u", date=date(2025, 9, 30), kind="deposit", amount=100_000))
        s.add(CashMove(user_id="u", date=date(2026, 4, 1), kind="withdrawal", amount=10_000))
        s.add(ev("MELS.N0000", date(2026, 3, 5), 2.75, date(2026, 3, 20), aid=1))
    with S() as s:
        c = income.summary(s, "u", t)["cash"]
    f = income.fee()
    want = 100_000 - 10_000 - 1000 * 90 * (1 + f) + 400 * 105 * (1 - f) + 2337.5
    assert c["balance"] == pytest.approx(want, abs=0.01) and c["moves"][0]["kind"] == "withdrawal"


# ---------------------------------------------------------------- alerts
def test_xd_heads_up_and_payment_day(S):
    with S.begin() as s:
        _book(s)
        s.add(ev("MELS.N0000", date(2026, 12, 2), 2.75, date(2026, 12, 18), aid=3, label="First interim 2026/27"))
    with S() as s:
        held = income.shares_on_xd(s, "u")
        early = D.due_items(s, date(2026, 11, 24), {"MELS.N0000"}, held)          # 6 sessions away: too early
        due = D.due_items(s, date(2026, 11, 27), {"MELS.N0000"}, held)            # Fri -> XD Wed: 3 sessions
        pay = D.due_items(s, date(2026, 12, 18), {"MELS.N0000"}, held)
        other = D.due_items(s, date(2026, 11, 27), {"DIST.N0000"}, held)
    assert early == [] and other == []
    assert due[0]["text"] == ("MELS goes ex-dividend on Wed 02 Dec (LKR 2.75 a share, First interim 2026/27): buy by Tue 01 Dec to get it; "
                              "paid 18 Dec.")
    assert pay[0]["data"]["shares"] == 600 and "600 shares × LKR 2.75 = LKR 1,650.00, LKR 1,402.50 after 15% tax" in pay[0]["text"]


def test_alert_rule_for_my_lists_once_with_telegram(S, monkeypatch):
    from cse_advisor import accounts, alerts, telegram_bot
    monkeypatch.setattr(alerts, "SessionLocal", S)
    monkeypatch.setattr(accounts, "telegram_owner", lambda s: "u")
    sent: list[str] = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    with S.begin() as s:
        s.add(WatchlistItem(user_id="u", symbol="MELS.N0000"))
        s.add(ev("MELS.N0000", date(2026, 12, 2), 2.75, date(2026, 12, 18), aid=3))
        s.add(ev("DIST.N0000", date(2026, 12, 2), 1.0, date(2026, 12, 18), aid=4))
    out = D.alert_due(date(2026, 11, 27))
    assert out == {"events": 1, "telegram": 1} and "MELS goes ex-dividend" in sent[-1] and "DIST" not in sent[-1]
    with S() as s:
        assert s.scalar(select(UserAlert.symbol).where(UserAlert.kind == "dividend")) == "@lists"
        assert s.scalar(select(AlertEvent.kind).where(AlertEvent.user_id == "u")) == "dividend"
    assert D.alert_due(date(2026, 11, 27))["events"] == 0
