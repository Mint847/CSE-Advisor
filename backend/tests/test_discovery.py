"""INSD, FLOW and RV: director dealings (rows, ranking, clusters, what followed, alerts once), ownership notices, crossings
from the trade summary (the "crossing" totals minus the regular volume), the market's foreign flow, and peer comparison."""
from datetime import date, datetime, timedelta

import pandas as pd
import pytest
from sqlalchemy import select

from cse_advisor import dividends as D
from cse_advisor import earnings_data, flows, insiders, peers
from cse_advisor.db import (AlertEvent, CorpEvent, EarningsCompany, EarningsQuarter, ListedMeta, MarketClose, MarketDaily, UserAlert,
                            WatchlistItem)


def dealing(aid, sym, day, director, trades, role="Director"):
    net = sum(q * p * (1 if side == "buy" else -1) for side, q, p in trades)
    return CorpEvent(announcement_id=aid, symbol=sym, category="DEALINGS BY DIRECTORS", kind="dealing", announced=day,
                     event={"kind": "dealing", "director": director, "role": role, "own_account": True, "net_value": net,
                            "trades": [{"side": side, "date": str(day), "qty": q, "price": p, "value": q * p} for side, q, p in trades]})


@pytest.fixture()
def S():
    return insiders.SessionLocal


# ---------------------------------------------------------------- director dealings
def test_trades_ranking_and_clusters(S):
    t = date(2026, 11, 24)
    with S.begin() as s:
        s.add(ListedMeta(symbol="CARG.N0000", name="CARGILLS", market_cap=1.7e11))
        s.add(dealing(1, "CARG.N0000", date(2026, 11, 16), "V. R. Page", [("sell", 7_000_000, 637.0)]))
        s.add(dealing(2, "CARG.N0000", date(2026, 10, 20), "L. R. Page", [("buy", 22_857, 650.0)]))
        s.add(dealing(3, "DIMO.N0000", date(2026, 10, 16), "A", [("buy", 100_000, 1000.0)]))
        s.add(dealing(4, "DIMO.N0000", date(2026, 10, 18), "B", [("buy", 50_000, 1000.0)]))
        s.add(dealing(5, "DIMO.N0000", date(2025, 1, 1), "A", [("sell", 1, 1.0)]))           # outside 90 days
    with S() as s:
        rk = insiders.ranking(s, 90, t)
        rows = insiders.trades(s)
    assert [r["symbol"] for r in rk] == ["DIMO.N0000", "CARG.N0000"]
    assert rk[0]["net"] == 150_000_000 and rk[0]["buyers"] == 2 and rk[1]["net"] == round(22_857 * 650 - 7_000_000 * 637)
    assert rk[1]["of_mcap"] == pytest.approx(rk[1]["net"] / 1.7e11)
    cl = insiders.clusters(rows, 1_000_000)
    dimo = [c for c in cl if c["symbol"] == "DIMO.N0000" and c["side"] == "buy"]
    assert len(dimo) == 1 and dimo[0]["net"] == 150_000_000 and dimo[0]["date"] == date(2026, 10, 18)   # two buys in a week: one event


def test_after_is_against_the_aspi_and_skips_gaps():
    days = pd.bdate_range("2026-01-01", periods=80)
    px = pd.Series([100.0 + i for i in range(80)], index=days)
    bench = pd.Series([1000.0] * 80, index=days)
    r = insiders.after(px, bench, days[9].date(), [20])
    assert r[20] == pytest.approx((100 + 30) / (100 + 10) - 1)           # first close after the announcement day
    gap = pd.Series([100.0, 101.0], index=[pd.Timestamp("2026-01-02"), pd.Timestamp("2026-06-01")])
    assert insiders.after(gap, bench, date(2026, 1, 1), [1]) == {}


def test_insider_alert_for_my_lists_once(S, monkeypatch):
    from cse_advisor import accounts, alerts, telegram_bot
    monkeypatch.setattr(alerts, "SessionLocal", S)
    monkeypatch.setattr(accounts, "telegram_owner", lambda s: "u")
    sent: list[str] = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    t = date(2026, 11, 24)
    with S.begin() as s:
        s.add(WatchlistItem(user_id="u", symbol="DIMO.N0000"))
        s.add(WatchlistItem(user_id="u", symbol="CARG.N0000"))
        s.add(dealing(1, "DIMO.N0000", t - timedelta(days=1), "A. Director", [("buy", 10_000, 1000.0)], role="Chairman"))
        s.add(dealing(2, "CARG.N0000", t - timedelta(days=1), "B", [("sell", 7_000_000, 637.0)]))     # a sale: not wanted by default
        s.add(dealing(3, "DIMO.N0000", t - timedelta(days=2), "C", [("buy", 10, 10.0)]))              # under LKR 1 mn
    out = insiders.alert_new(t)
    assert out == {"events": 1, "telegram": 1}
    assert "DIMO: director A. Director (Chairman) bought 10,000 shares, net LKR 10,000,000" in sent[-1]
    assert insiders.alert_new(t)["events"] == 0
    with S() as s:
        assert s.scalar(select(UserAlert.params).where(UserAlert.kind == "insider")) == {"side": "buy", "telegram": True}


def test_ownership_disclosure_kept_only_when_about_a_stake():
    smap = D.symbol_map(["SING.N0000", "AEL.N0000"])
    ann = {"announcementId": 7, "announcementCategory": "CORPORATE DISCLOSURE", "dateOfAnnouncement": "23 Nov 2026"}
    mo = {"reqBaseAnnouncement": {"symbol": "SING", "dateOfAnnouncement": "23 Nov 2026"},
          "reqAnnouncementDocs": [{"fileUrl": "cmt/upload/Standard Capital-Mandatory offer document_1795435460000.pdf"}]}
    rows = D.rows_from_typed(ann, mo, smap)
    assert rows[0]["kind"] == "ownership" and rows[0]["symbol"] == "SING.N0000" and rows[0]["label"] == "Standard Capital-Mandatory offer document"
    board = {"reqBaseAnnouncement": {"symbol": "AEL"}, "reqAnnouncementDocs": [{"fileUrl": "x/Reconstitution of the Board Subcommittees_17954.pdf"}]}
    assert D.rows_from_typed(ann, board, smap) == []
    assert D.kind_of("ISSUE OF SHARES BY PRIVATE PLACEMENT") == "placement" and D.kind_of("CORPORATE DISCLOSURE") == "disclosure"


# ---------------------------------------------------------------- crossings
def test_crossings_are_the_totals_minus_the_regular_volume(S, monkeypatch):
    monkeypatch.setattr(earnings_data, "SessionLocal", S, raising=False)
    ms = int(datetime(2026, 11, 23, 14, 30).timestamp() * 1000)
    rows = [{"symbol": "WLTH.N0000", "closingPrice": 10.5, "lastTradedTime": ms, "sharevolume": 2_253_957, "crossingVolume": 4_253_957,
             "tradevolume": 71, "crossingTradeVol": 72, "turnover": 4.5e7},
            {"symbol": "ABAN.N0000", "closingPrice": 1013.75, "lastTradedTime": ms, "sharevolume": 930, "crossingVolume": 930,
             "tradevolume": 56, "crossingTradeVol": 56}]
    with S.begin() as s:
        earnings_data.record_closes(s, rows)
    with S() as s:
        got = {r.symbol: (r.crossing_volume, r.crossing_trades) for r in s.scalars(select(MarketClose))}
    assert got == {"WLTH.N0000": (2_000_000, 1), "ABAN.N0000": (0, 0)}


def test_unusual_crossing_against_its_usual_size(S):
    with S.begin() as s:
        s.add(ListedMeta(symbol="WLTH.N0000", name="WEALTH", market_cap=5e9))
        for i, d in enumerate(pd.bdate_range("2026-10-01", "2026-11-20")):
            s.add(MarketClose(symbol="WLTH.N0000", date=d.date(), close=10.0, volume=100_000, crossing_volume=100_000 if i % 5 == 0 else 0, crossing_trades=1))
        s.add(MarketClose(symbol="WLTH.N0000", date=date(2026, 11, 23), close=10.5, volume=2_253_957, crossing_volume=2_000_000, crossing_trades=1))
    with S() as s:
        c = flows.crossings(s, mine={"WLTH.N0000"})
    r = c["rows"][0]
    assert c["day"] == date(2026, 11, 23) and r["value"] == 21_000_000 and r["vs_usual"] == pytest.approx(20) and r["unusual"] and r["mine"]
    assert r["share_of_volume"] == pytest.approx(2_000_000 / 4_253_957)


def test_market_foreign_flow(S):
    with S.begin() as s:
        for i, d in enumerate(pd.bdate_range("2026-10-01", periods=25)):
            s.add(MarketDaily(date=d.date(), foreign_buy=100.0 + i, foreign_sell=100.0))
    with S() as s:
        f = flows.foreign(s)
    assert f["last"]["net"] == 24 and f["net_5"] == 20 + 21 + 22 + 23 + 24 and f["net_20"] == sum(range(5, 25))


# ---------------------------------------------------------------- peers
def _co(s, sym, industry, price, eps_q, nav, mcap, sector="Finance"):
    s.add(ListedMeta(symbol=sym, name=sym, sector=sector, industry=industry, market_cap=mcap))
    s.add(MarketClose(symbol=sym, date=date(2026, 11, 23), close=price))
    s.add(MarketClose(symbol=sym, date=date(2025, 11, 21), close=price / 1.2))
    for p in (date(2025, 12, 31), date(2026, 3, 31), date(2026, 6, 30), date(2026, 9, 30)):
        s.add(EarningsQuarter(symbol=sym, period_end=p, eps=eps_q, source="tv", status="verified", nav_per_share=nav))
    s.add(EarningsCompany(symbol=sym, debt_to_equity=1.0))


def test_peer_comparison(monkeypatch):
    S = insiders.SessionLocal
    monkeypatch.setattr(peers, "_cache", {"key": None, "at": 0.0, "v": None})
    with S.begin() as s:
        _co(s, "COMB.N0000", "Regional Banks", 100.0, 5.0, 100.0, 9e10)      # P/E 5, P/BV 1.0, ROE 20%
        _co(s, "HNB.N0000", "Regional Banks", 300.0, 10.0, 300.0, 8e10)      # P/E 7.5, P/BV 1.0, ROE 13.3%
        _co(s, "SAMP.N0000", "Regional Banks", 120.0, 2.0, 200.0, 7e10)      # P/E 15, P/BV 0.6, ROE 4%
        _co(s, "NTB.N0000", "Regional Banks", 400.0, 20.0, 400.0, 6e10)      # P/E 5, ROE 20%
        _co(s, "LOFC.N0000", "Finance/Rental/Leasing", 5.0, 0.2, 5.0, 1e9)  # another industry, same sector
    with S() as s:
        c = peers.compare(s, "COMB.N0000", date(2026, 11, 24))
    assert c["by"] == "industry" and c["group"] == "Regional Banks" and len(c["rows"]) == 4
    me = c["me"]
    assert me["pe"] == pytest.approx(5.0) and me["pbv"] == pytest.approx(1.0) and me["roe"] == pytest.approx(0.2) and me["ret_1y"] == pytest.approx(0.2)
    assert c["median"]["pe"] == pytest.approx(6.25) and c["best"]["pbv"] == "SAMP.N0000" and c["rank"]["pe"] == {"better_than": 2, "of": 3}
    assert c["words"][0] == "P/E 5.0 vs the peers' 6.2: 20% cheaper on earnings."
    with S() as s:
        small = peers.compare(s, "LOFC.N0000", date(2026, 11, 24))
    assert small["by"] == "sector" and len(small["rows"]) == 5
