"""Sri Lanka rates: report parsing (bond quotes morning and close, T-bill auctions), the curve, policy decisions from the
LKINTR history, the calendar (consensus and surprise), storage (incl. the risk-free rate), alerts and their Telegram
levels, the heads-up, and the decision study. Saved responses only (tests/fixtures/rates)."""
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import lk_rates as L
from cse_advisor import alerts, rates_alerts, rates_study, telegram_bot, world_alerts
from cse_advisor.db import AlertEvent, Base, BondQuote, MacroDaily, RateEvent, UserAlert

FIX = Path(__file__).parent / "fixtures" / "rates"
BONDS = L.feed_items((FIX / "search_bonds.xml").read_text(encoding="utf-8"))
BILLS = L.feed_items((FIX / "search_bills.xml").read_text(encoding="utf-8"))
CAL = json.loads((FIX / "calendar_lk.json").read_text())
LKINTR = [{"ts": datetime.fromisoformat(b["ts"]), "close": b["close"]} for b in json.loads((FIX / "lkintr.json").read_text())]


@pytest.fixture()
def S(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    Ses = sessionmaker(bind=eng, expire_on_commit=False)
    for mod in (L, rates_alerts, world_alerts, alerts):
        monkeypatch.setattr(mod, "SessionLocal", Ses)
    from cse_advisor import accounts
    monkeypatch.setattr(accounts, "telegram_owner", lambda s: "local")
    sent: list[str] = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    monkeypatch.setattr(rates_study, "saved", lambda: None)
    return Ses, sent


# ---------------------------------------------------------------- parsing
def test_pair_expands_short_quotes():
    assert L._pair("11.30", "35") == (11.30, 11.35)
    assert L._pair("11.95", "05") == (11.95, 12.05)
    assert L._pair("10.95", "11.02") == (10.95, 11.02)


def test_bond_reports_open_and_close():
    rows = {(p["date"], p["session"]): p for it in BONDS if L.kind_of(it["title"]) == "bonds" and (p := L.parse_bonds(it))}
    close = rows[(date(2026, 11, 20), "close")]
    q = next(x for x in close["quotes"] if x["maturity"] == date(2030, 8, 1))
    assert (q["bid"], q["ask"], q["mid"], q["prev_mid"]) == (11.10, 11.20, 11.15, 11.025)
    flat = next(x for x in rows[(date(2026, 11, 19), "close")]["quotes"] if x["maturity"] == date(2029, 9, 15))
    assert flat["prev_mid"] == flat["mid"] == 10.70                       # "closed flat at 10.65/75"
    assert rows[(date(2026, 11, 23), "open")]["quotes"][0]["maturity"] == date(2030, 8, 1)
    assert len([k for k in rows if k[1] == "close"]) >= 8


def test_curve_interpolation_never_extrapolates():
    pts = [{"years": 3.7, "mid": 11.0}, {"years": 6.0, "mid": 11.6}, {"years": 9.7, "mid": 12.2}]
    assert L.interpolate(pts, 5) == pytest.approx(11.0 + 0.6 * 1.3 / 2.3)
    assert L.interpolate(pts, 9.7) == 12.2 and L.interpolate(pts, 10) is None and L.interpolate(pts, 2) is None


def test_tbill_auction_report():
    got = [L.parse_bills(it) for it in BILLS if L.kind_of(it["title"]) == "bills"]
    nov18 = next(g for g in got if g and g["date"] == date(2026, 11, 18))
    assert nov18["yields"] == {3: 9.35, 6: 9.43, 12: 9.95} and nov18["changes_bp"] == {3: 0.0, 6: 0.0, 12: 0.0}
    oct28 = next(g for g in got if g and g["date"] == date(2026, 10, 28))
    assert oct28["changes_bp"][3] == 2.0
    old = L.parse_bills({"published": datetime(2017, 5, 17, 9), "body": "with the 03-month bill yield at 9.62 percent, compared with 9.73. "
                         "The yield on the 06-month bill edged down to 10.42 percent from 10.43 percent"})
    assert old["yields"] == {3: 9.62, 6: 10.42}


def test_decisions_from_the_policy_history():
    d = L.decisions(LKINTR)
    assert d[-1] == {"date": date(2026, 11, 20), "rate": 9.0, "prev": 8.75, "change_bp": 25, "kind": "hike"}
    assert d[-2]["date"] == date(2026, 5, 26) and d[-2]["change_bp"] == 100


def test_calendar_and_decision_words():
    ev = {e["id"]: e for e in L.calendar_events(CAL)}
    nov = ev["decision:2026-11-20"]
    assert (nov["actual"], nov["previous"], nov["forecast"]) == (9, 8.75, 8.75)
    w = L.decision_words(9.0, 8.75, 8.75)
    assert w["change_bp"] == 25 and w["surprise_bp"] == 25 and "raised the policy rate (OPR) 25 bp to 9.00%" in w["text"] and "a surprise" in w["text"]
    assert "as expected" in L.decision_words(8.75, 8.75, 8.75)["text"]


# ---------------------------------------------------------------- storage
def test_store_reports_series_and_risk_free_rate(S):
    Ses, _ = S
    with Ses.begin() as s:
        new = L.store_items(s, BONDS + BILLS)
        again = L.store_items(s, BONDS + BILLS)
    assert new["bonds"] and new["bills"] and again == {"bonds": [], "bills": []}      # each report once
    with Ses() as s:
        assert L.last(s, "lk_tb12m") == (date(2026, 11, 18), 9.95)
        assert L.last(s, "lk_tbill_3m") == (date(2026, 11, 18), 9.35)                 # the app's risk-free rate is current again
        y5 = dict(L.series(s, "lk_dy5"))                                                # the dealer quotes (lk_y5 is the market curve now)
        assert not L.series(s, "lk_y5")
        assert y5[date(2026, 11, 20)] == pytest.approx(11.42, abs=0.01)                 # the close session wins over the morning
        assert s.scalar(select(BondQuote).where(BondQuote.date == date(2026, 11, 20), BondQuote.session == "close")) is not None
        c = L.curve(s, date(2026, 11, 20))
        assert c["session"] == "close" and len(c["points"]) == 4


def test_store_policy_and_calendar(S):
    Ses, _ = S
    with Ses.begin() as s:
        new = L.store_policy(s, LKINTR)
        released = L.store_calendar(s, L.calendar_events(CAL))
    assert any(c["date"] == date(2026, 11, 20) for c in new)
    with Ses() as s:
        assert L.last(s, L.OPR) == (date(2026, 11, 20), 9.0)
        e = s.get(RateEvent, "decision:2026-11-20")
        assert e.forecast == 8.75 and e.actual == 9 and e.previous == 8.75
        assert L.last_decision(s).date == date(2026, 11, 20)
    assert any(r["kind"] == "cpi" for r in released)


# ---------------------------------------------------------------- alerts
def test_telegram_levels():
    r = UserAlert(user_id="u", symbol="*", kind="rates", params={"telegram": "big"})
    assert world_alerts.wants_telegram(r, {"tg_level": "decision"}) and world_alerts.wants_telegram(r, {"tg_level": "big"})
    assert not world_alerts.wants_telegram(r, {"tg_level": "routine"})
    r.params = {"telegram": "decisions"}
    assert not world_alerts.wants_telegram(r, {"tg_level": "big"})
    r.params = {"telegram": True}                                       # world / IPO rules: yes/no as before
    assert world_alerts.wants_telegram(r, {})
    assert alerts.clean_params("rates", {"telegram": "all"}) == {"telegram": "all"} and alerts.category("rates") == "rates"


def test_decision_alert_once_with_telegram(S, monkeypatch):
    Ses, sent = S
    monkeypatch.setattr(L, "date", type("D", (date,), {"today": staticmethod(lambda: date(2026, 11, 20))}))
    monkeypatch.setattr(rates_alerts, "date", type("D", (date,), {"today": staticmethod(lambda: date(2026, 11, 20))}))
    out = L.poll_policy(js=CAL, bars=LKINTR)
    with Ses() as s:
        evs = list(s.scalars(select(AlertEvent).where(AlertEvent.kind == "rates")))
    dec = [e for e in evs if e.data["type"] == "decision"]
    assert len(dec) == 1 and "raised the policy rate (OPR) 25 bp to 9.00%" in dec[0].text and "a surprise" in dec[0].text
    assert any("Policy rate" in t for t in sent)
    assert L.poll_policy(js=CAL, bars=LKINTR)["events"] == 0              # never twice
    assert out["events"] >= 1


def test_market_alerts_respect_thresholds(S, monkeypatch):
    Ses, sent = S
    monkeypatch.setattr(rates_alerts, "date", type("D", (date,), {"today": staticmethod(lambda: date(2026, 11, 20))}))
    with Ses.begin() as s:
        new = L.store_items(s, BONDS + BILLS)
    out = rates_alerts.markets(new)
    with Ses() as s:
        evs = {e.key: e for e in s.scalars(select(AlertEvent).where(AlertEvent.kind == "rates"))}
    assert "rates:bonds:2026-11-20:close" in evs and "rates:bonds:2026-11-20:open" not in evs   # closes only
    b = evs["rates:bonds:2026-11-20:close"]
    assert b.text.startswith("Bond yields up 18 bp") and b.data["avg_bp"] == pytest.approx(17.875)
    assert out["telegram"] == 0 and sent == []                             # +18 bp: below the 20 bp Telegram threshold


def test_heads_up_the_day_before(S):
    Ses, sent = S
    with Ses.begin() as s:
        s.add(RateEvent(id="decision:2027-01-28", kind="decision", date=date(2027, 1, 28), title="Interest Rate Decision", forecast=9.0, previous=9.0))
        s.add(MacroDaily(code=L.OPR, date=date(2026, 11, 20), close=9.0))
    out = L.heads_up(date(2027, 1, 27))
    assert out["events"] == 1 and "decision tomorrow" in sent[-1] and "consensus hold at 9.00%" in sent[-1]
    assert L.heads_up(date(2027, 1, 27))["events"] == 0


# ---------------------------------------------------------------- the study
def test_study_after_decisions():
    days = pd.bdate_range("2026-01-01", "2026-12-31")
    px = pd.Series(range(100, 100 + len(days)), index=days, dtype=float)
    r = rates_study.returns_after(px, date(2026, 11, 20))
    i = days.get_loc(pd.Timestamp("2026-11-20"))
    assert r[1] == pytest.approx(px.iloc[i] / px.iloc[i - 1] - 1) and 20 not in r or r[20] > 0
    events = [{"date": date(2026, 5, 26), "kind": "hike", "change_bp": 100, "rate": 8.75, "surprise": True},
              {"date": date(2026, 9, 30), "kind": "hold", "change_bp": 0, "rate": 8.75, "surprise": False},
              {"date": date(2026, 11, 20), "kind": "hike", "change_bp": 25, "rate": 9.0, "surprise": True}]
    out = rates_study.compute(events, {"^ASPI": px})
    assert out["by_kind"]["hike"]["^ASPI"]["1"]["n"] == 2 and out["by_kind"]["hike"]["^ASPI"]["1"]["few"]
    assert out["counts"] == {"hike": 2, "cut": 0, "hold": 1} and out["recent"][0]["date"] == "2026-11-20"


def test_auction_amounts_offered_and_sold(S):
    Ses, _ = S
    got = {g["date"]: g for it in BILLS if L.kind_of(it["title"]) == "bills" and (g := L.parse_bills(it))}
    nov18 = got[date(2026, 11, 18)]
    assert nov18["total"] == (90.0, 80.19) and nov18["amounts"] == {3: (45.0, 63.56), 6: (25.0, 4.6), 12: (20.0, 11.99)}
    at = datetime(2026, 9, 30, 9)
    v = L.parse_bills({"published": at, "body": "with all offered 70 billion rupees of bills sold, data. The 3-month bill was up 15 basis points "
                       "at 9.18 percent, with all 25 billion rupees offered sold. The 12-month bill was up 11 basis points 9.88 percent, "
                       "with 20 billion rupees offered and 33.88 billion sold."})
    assert v["yields"] == {3: 9.18, 12: 9.88} and v["amounts"] == {3: (25.0, 25.0), 12: (20.0, 33.88)} and v["total"] == (70.0, 70.0)
    with Ses.begin() as s:
        L.store_bills(s, nov18, "u")
    from cse_advisor.db import BillAuction
    with Ses() as s:
        rows = {r.tenor: r for r in s.scalars(select(BillAuction).where(BillAuction.date == date(2026, 11, 18)))}
    assert rows[0].offered_bn == 90 and rows[0].sold_bn == 80.19 and rows[0].yield_pct is None
    assert rows[12].yield_pct == 9.95 and rows[12].sold_bn == 11.99
