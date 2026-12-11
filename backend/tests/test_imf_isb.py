"""Phase D (11 Dec 2026): the IMF programme read from headlines, Sri Lanka's dollar bonds (ISBs) from Bonds.com, IMF and
rating pins on the Sri Lanka instrument charts, and the instruments' trading-day dates. No network: every fetch is a fake.
The headlines are real ones (EconomyNext and the stored news, 2016-2026)."""
from datetime import date, datetime, timedelta

import pandas as pd
import pytest
from sqlalchemy import select

from cse_advisor import econ_api, instruments, lk_imf as M, lk_isb as B, releases, telegram_bot
from cse_advisor.auth import User
from cse_advisor.db import AlertEvent, GlobalPrice, Preference, RateEvent
from cse_advisor.lk_isb import discover as real_discover, fetch as real_isb_fetch   # conftest replaces the module copies (no network)

ME = User(uid="local", admin=True)
D = date(2026, 12, 3)


@pytest.fixture()
def S(monkeypatch):
    monkeypatch.setattr(telegram_bot, "enabled", lambda: False)
    return M.SessionLocal


# ---------------------------------------------------------------- IMF: reading headlines
@pytest.mark.parametrize("title,kind", [
    ("IMF approves $340mn for Sri Lanka despite reserve target miss", "imf_board"),
    ("IMF clears Sri Lanka double review, despite import controls, treasury hacking", "imf_board"),
    ("IMF approves US$206mn emergency loan for Sri Lanka", "imf_board"),
    ("IMF approves Sri Lanka review, calls for monetary policy for stability", "imf_board"),
    ("IMF clears Sri Lanka review for US$334 disbursement", "imf_board"),
    ("Sri Lanka reaches staff-level agreement with IMF on 7th review ahead of budget", "imf_sla"),
    ("IMF reaches Staff-Level Agreement Sri Lanka’s 5th, 6th reviews of EFF", "imf_sla"),
    ("Sri Lanka IMF staff-level agreement reached on fifth review of EFF", "imf_sla"),
    ("IMF Reaches Staff-Level Agreement on the Seventh Review under the Extended Fund Facility with Sri Lanka", "imf_sla"),
    ("IMF team in Sri Lanka for two reviews on reforms", "imf_mission"),
    ("IMF mission conducting fifth review of Sri Lanka program", "imf_mission"),
    ("Sri Lanka commences IMF second review", "imf_mission"),
    ("IMF staff concludes Sri Lanka visit; says to discuss policies for next EFF review", "imf_mission"),
    ("Sri Lanka breaches IMF benchmark after regulator cuts electricity prices", "imf_setback"),
    ("Sri Lanka jacks up sugar price sharply after failing to meet IMF revenue target", "imf_setback"),
    ("IMF to review Sri Lanka program on December 15", "imf_sched"),
])
def test_imf_events_are_read_from_real_headlines(title, kind):
    c = M.classify(title, D)
    assert c and c["kind"] == kind, (title, c)


@pytest.mark.parametrize("title", [
    "Sri Lanka stocks open 0.38-pct higher after IMF approves $340mn payout",          # a reaction story
    "Sri Lanka on track to reach IMF staff level deal soon: report",                   # hedged
    "Sri Lanka expects IMF staff level agreement by Nov 23: President",
    "IMF says talks ongoing to reach staff-level deal on Sri Lanka review",
    "Sri Lanka program’s IMF board review likely in June, after power tariff adjustment",
    "Lanka likely to enter new IMF agreement – Deputy Minister",
    "Sri Lanka may get over U$700mn in IMF double review",
    "IMF Managing Director to visit Sri Lanka",                                          # a person's visit, not a review mission
    "IMF approves yet another program for Pakistan",                                    # another country
    "IMF Executive Board approves 50-pct quota hike",
    "Sri Lanka parliament approves controversial IMF backed central bank law",
    "Ceylon Chamber welcomes IMF staff-level agreement",
    "Refusing to work with IMF’s Sri Lanka DSA will derail program for months or years: FinMin",
    "Sri Lanka halts Port City, SDP tax breaks, laws to be changed in IMF benchmark",
    "Sri Lanka beats IMF June fiscal targets with room to spare",
    "Sri Lanka to seek central bank dollars for debt repayment if IMF tranche delayed",
    "EXPLAINER – What does the latest IMF review mean for Sri Lankans?",
    "IMF warns Sri Lanka central bank must stay ready to hike rates as inflation hits 9.4-pct",
])
def test_not_imf_programme_events(title):
    assert M.classify(title, D, local=True) is None


def test_amounts_reviews_and_board_dates():
    assert M.amount_mn("IMF approves $340mn for Sri Lanka") == 340
    assert M.amount_mn("IMF approves US$3.0bn program, first tranche $333mn") == 333      # the money released now
    assert M.amount_mn("Sri Lankan rupee firm as IMF approves $1.5 bln loan") == 1500
    assert M.amount_mn("IMF clears Sri Lanka review for US$334 disbursement") == 334
    assert M.review_no("staff-level agreement on 7th review") == "7"
    assert M.review_no("IMF mission conducting fifth review") == "5"
    assert M.review_no("Staff-Level Agreement Sri Lanka's 5th, 6th reviews of EFF") == "5+6"
    c = M.classify("IMF meeting on Sri Lanka Rapid Finance loan on Dec 19", date(2025, 12, 17))
    assert c["kind"] == "imf_sched" and c["on"] == date(2025, 12, 19)
    c = M.classify("IMF to review Sri Lanka program on January 10", date(2026, 12, 20))
    assert c["on"] == date(2027, 1, 10)                                                     # written in December: next year


def test_a_headline_without_sri_lanka_counts_only_from_a_sri_lanka_outlet():
    t = "IMF approves US$3.0bn program, first tranche $333mn"
    assert M.classify(t, D) is None
    assert M.classify(t, D, local=True)["kind"] == "imf_board"


# ---------------------------------------------------------------- IMF: storing and alerting
def _item(title, day, url="https://economynext.com/x"):
    return {"title": title, "url": url, "published": datetime.combine(day, datetime.min.time()) + timedelta(hours=3)}


def test_one_event_per_kind_across_outlets_and_a_later_headline_adds_the_amount(S):
    d0 = date.today()
    n = M.scan_items([_item("IMF approves Sri Lanka program review, Foreign Minister Sabry says", d0)], alert=False)
    n += M.scan_items([_item("IMF approves $340mn for Sri Lanka", d0 + timedelta(days=1))], alert=False)
    assert n == 1
    with S() as s:
        rows = list(s.scalars(select(RateEvent).where(RateEvent.kind == "imf_board")))
    assert len(rows) == 1 and rows[0].actual == 340 and rows[0].id == f"imf:imf_board:{d0.isoformat()}"


def test_new_events_alert_old_ones_found_late_do_not(S):
    today = date.today()
    M.scan_items([_item("IMF approves $340mn for Sri Lanka despite reserve target miss", today),
                  _item("Sri Lanka reaches staff level agreement with IMF for next review", today - timedelta(days=60))])
    with S() as s:
        texts = [e.text for e in s.scalars(select(AlertEvent))]
    assert len(texts) == 1 and "US$340mn" in texts[0] and "missed target" in texts[0]
    with S() as s:
        assert s.query(RateEvent).filter(RateEvent.kind.like("imf_%")).count() == 2        # both stored


def test_alert_levels():
    assert M.TG["imf_board"] == "decision" and M.TG["imf_sla"] == "decision" and M.TG["imf_setback"] == "big"
    assert M.TG["imf_mission"] == "routine"


def test_next_review_admin_then_announced_then_estimate(S):
    today = date(2026, 12, 11)
    with S.begin() as s:
        s.add(RateEvent(id="imf:imf_board:2026-12-03", kind="imf_board", date=date(2026, 12, 3), title="IMF approves $340mn", actual=340))
    with S() as s:
        n = M.next_review(s, today)
    assert n["basis"] == "estimate"
    assert n["date"] == "2027-03-20" and "programme ends on 20 Mar 2027" in n["note"]
    with S.begin() as s:
        s.add(RateEvent(id="imf:imf_sched:2027-02-20", kind="imf_sched", date=date(2027, 2, 20), title="IMF to review Sri Lanka program on Feb 20"))
    with S() as s:
        assert M.next_review(s, today)["basis"] == "announced"
    M.set_next(date(2027, 3, 1), "per CBSL")
    with S() as s:
        n = M.next_review(s, today)
    assert n == {"date": "2027-03-01", "basis": "set", "note": "per CBSL"}
    M.set_next(None)
    with S() as s:
        assert M.next_review(s, today)["basis"] == "announced"


def test_status_stage_and_hide(S):
    with S.begin() as s:
        s.add(RateEvent(id="imf:imf_mission:2026-09-10", kind="imf_mission", date=date(2026, 9, 10), title="IMF mission conducting seventh review"))
        s.add(RateEvent(id="imf:imf_sla:2026-10-05", kind="imf_sla", date=date(2026, 10, 5), title="Sri Lanka reaches staff-level agreement with IMF on 7th review"))
    with S() as s:
        st = M.status(s, date(2026, 11, 1))
    assert st["stage"].startswith("staff-level agreement") and st["last"]["imf_sla"]["review"] == "7" and st["count"] == 2
    assert M.hide("decision:2026-11-20")["ok"] is False                                    # only IMF rows
    assert M.hide("imf:imf_sla:2026-10-05")["ok"] is True
    with S() as s:
        assert M.status(s, date(2026, 11, 1))["stage"] == "mission under way"


def test_imf_news_is_never_an_upcoming_release(S):
    today = date.today()
    with S.begin() as s:
        s.add(RateEvent(id=f"imf:imf_board:{today}", kind="imf_board", date=today, title="IMF approves Sri Lanka review"))   # no amount
        s.add(RateEvent(id=f"imf:imf_sched:{today + timedelta(days=5)}", kind="imf_sched", date=today + timedelta(days=5), title="IMF to review"))
    with S() as s:
        up = releases.upcoming(s)
    assert [u["kind"] for u in up] == ["imf_sched"] and up[0]["label"] == "IMF board meeting"


# ---------------------------------------------------------------- dollar bonds
def test_the_search_keeps_the_government_regs_lines_on_bonds_com():
    js = {"symbols": [
        {"prefix": "BONDSCOM", "symbol": "XS2966242500", "description": "Government of Sri Lanka 4.0% 15-APR-2028 RegS"},
        {"prefix": "BONDSCOM", "symbol": "XS2966242419", "description": "Government of Sri Lanka 4.0% 15-APR-2028 144A"},
        {"prefix": "FWB", "symbol": "XS296624250", "description": "Government of Sri Lanka 4.0% 15-APR-2028 RegS"},
        {"prefix": "BONDSCOM", "symbol": "XS2966273562", "description": "Credit Industriel et Commercial 4.47% 03-JAN-2030 RegS"},
        {"prefix": "OTCB", "symbol": "LKB00326L151", "description": "Government of Sri Lanka 11.25% 15-DEC-2026"}]}
    assert B.parse_search(js) == [{"isin": "XS2966242500", "coupon": 4.0, "maturity": "2028-04-15"}]


def test_discovery_keeps_the_list_when_the_search_is_empty(S):
    assert real_discover(get=lambda q, start: {"symbols": []}) == {"bonds": 0, "new": 0}
    with S() as s:
        assert len(B.bonds(s)) == len(B.KNOWN)
    js = {"symbols": [{"prefix": "BONDSCOM", "symbol": "XS9999999990", "description": "Government of Sri Lanka 5.0% 15-JUN-2040 RegS"}]}
    out = real_discover(get=lambda q, start: js)
    assert out["new"] == 1
    with S() as s:
        assert [b["isin"] for b in B.bonds(s)] == ["XS9999999990"]


def test_the_isb_index_chains_the_average_daily_change():
    d1, d2, d3 = date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9)
    ix = B.index({"a": {d1: 100.0, d2: 102.0, d3: 101.0}, "b": {d1: 50.0, d2: 50.0}})
    assert ix[0] == (d1, 100.0, 0.0, 0)
    assert ix[1][0] == d2 and ix[1][1] == pytest.approx(101.0) and ix[1][2] == 1.0 and ix[1][3] == 2      # (+2% + 0%) / 2
    assert ix[2][3] == 1 and ix[2][1] == pytest.approx(101.0 * (1 + (101 / 102 - 1)), abs=1e-3)


def _prices(S, rows):
    with S.begin() as s:
        for isin, d, c in rows:
            s.add(GlobalPrice(symbol=B.tv(isin), date=d, open=c, high=c, low=c, close=c, volume=0))


def test_view_and_the_fall_alert(S):
    today = date(2026, 12, 11)
    isins = [b["isin"] for b in B.KNOWN[:4]]
    rows = []
    for i, isin in enumerate(isins):
        for k in range(40):
            d = today - timedelta(days=40 - k)
            rows.append((isin, d, 95.0 + i))
        rows.append((isin, today, 95.0 + i - 2.5))                      # every bond 2.5 points down today
    _prices(S, rows)
    with S() as s:
        v = B.view(s, today)
    b0 = next(b for b in v["bonds"] if b["isin"] == isins[0])
    assert b0["price"] == 92.5 and b0["day"] == -2.5 and b0["m1"] == -2.5 and len(b0["spark"]) == 41 and b0["label"] == "4% Apr 2028"
    assert v["index"]["day_pts"] == -2.5 and v["index"]["n"] == 4
    assert "No yield is shown" in v["note"]
    B.check_alert(today)
    B.check_alert(today)                                                # once only
    with S() as s:
        texts = [e.text for e in s.scalars(select(AlertEvent))]
    assert len(texts) == 1 and "fell 2.5 points on average" in texts[0]


def test_a_small_or_old_move_does_not_alert(S):
    today = date(2026, 12, 11)
    isins = [b["isin"] for b in B.KNOWN[:4]]
    _prices(S, [(i, today - timedelta(days=1), 95.0) for i in isins] + [(i, today, 94.0) for i in isins])
    assert B.check_alert(today)["events"] == 0                          # 1 point
    assert B.check_alert(today + timedelta(days=10))["events"] == 0     # old


def test_bond_bars_are_dated_on_the_trading_day(monkeypatch):
    from cse_advisor import tv_client
    monkeypatch.setattr(tv_client, "fetch_bars", lambda sym, tf, n, exchange="": [
        {"ts": datetime(2026, 12, 7, 5, 30), "open": 1, "high": 1, "low": 1, "close": 97.0, "volume": 0},      # Monday 00:00 UTC
        {"ts": datetime(2026, 12, 8, 5, 30), "open": 1, "high": 1, "low": 1, "close": 97.5, "volume": 0}])
    df = real_isb_fetch("XS2966242500", 10)
    assert [d.strftime("%a") for d in df.index] == ["Mon", "Tue"] and list(df["close"]) == [97.0, 97.5]


# ---------------------------------------------------------------- instruments: dates and pins
def test_instrument_bars_take_the_colombo_date_except_asian_evening_sessions():
    assert instruments.bar_date(datetime(2026, 12, 7, 3, 30), "FX_IDC") == date(2026, 12, 7)    # Monday FX bar (Sun 22:00 UTC)
    assert instruments.bar_date(datetime(2026, 12, 7, 20, 0), "SP") == date(2026, 12, 7)        # S&P 500 opens 09:30 New York
    assert instruments.bar_date(datetime(2026, 12, 7, 9, 30), "CSELK") == date(2026, 12, 7)
    assert instruments.bar_date(datetime(2025, 12, 23, 18, 30), "MYX") == date(2025, 12, 24)     # Bursa evening session: next day
    assert instruments.bar_date(datetime(2026, 12, 11, 18, 30), "MYX") == date(2026, 12, 14)     # Friday evening: Monday
    assert instruments.bar_date(datetime(2025, 12, 22, 7, 30), "MYX") == date(2025, 12, 22)


def test_day_early_bars_are_cleared_once(S):
    tv = instruments.REGISTRY["USDLKR"]["tv"]
    sun = date(2026, 12, 6)
    with S.begin() as s:
        for k in range(10):
            d = sun + timedelta(days=7 * k)
            s.add(GlobalPrice(symbol=tv, date=d, open=1, high=1, low=1, close=300, volume=0))
        s.add(GlobalPrice(symbol="FX_IDC:EURLKR", date=date(2026, 12, 7), open=1, high=1, low=1, close=350, volume=0))
    assert instruments.repair_dates() == [tv]
    with S() as s:
        assert s.query(GlobalPrice).filter_by(symbol=tv).count() == 0
        assert s.query(GlobalPrice).filter_by(symbol="FX_IDC:EURLKR").count() == 1
        assert s.get(Preference, "instruments_dates_fixed") is not None
    assert instruments.repair_dates() == []


def test_imf_events_are_pins_on_the_aspi(S):
    with S.begin() as s:
        s.add(RateEvent(id="imf:imf_board:2026-12-03", kind="imf_board", date=date(2026, 12, 3), title="IMF approves $340mn for Sri Lanka", actual=340))
        s.add(RateEvent(id="imf:imf_sched:2027-02-20", kind="imf_sched", date=date(2027, 2, 20), title="IMF to review"))
    with S() as s:
        ev = instruments.events(s, "ASPI")["events"]
    imf = [e for e in ev if e["kind"] == "imf"]
    assert len(imf) == 1 and imf[0]["letter"] == "F" and "US$340mn" in imf[0]["title"] and imf[0]["family"] == "macro"
    with S() as s:
        assert not [e for e in instruments.events(s, "BRENT")["events"] if e["kind"] == "imf"]


def test_the_econ_payload_carries_imf_bonds_and_ratings(S):
    d = econ_api.econ(ME)
    assert d["imf"]["programme"]["ends"] == "2027-03" and d["isb"]["note"] and isinstance(d["ratings"], list)


def test_no_next_review_once_the_programme_is_over(S):
    with S.begin() as s:
        s.add(RateEvent(id="imf:imf_board:2026-12-03", kind="imf_board", date=date(2026, 12, 3), title="IMF approves $340mn", actual=340))
    with S() as s:
        assert M.next_review(s, date(2027, 4, 1)) is None
