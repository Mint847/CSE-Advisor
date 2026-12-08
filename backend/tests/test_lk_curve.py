"""The government bond curve (lk_curve): yields from ICE prices, the Nelson-Siegel fit, constant-maturity tenors (never
extrapolated, bills for 3M / 6M when fresh), spreads, year ends, the page's view, the curve alert; and sovereign rating
actions read from headlines (lk_ratings). Saved TradingView responses only (tests/fixtures/curve)."""
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from cse_advisor import lk_curve as C
from cse_advisor import lk_rates as L
from cse_advisor import lk_ratings as R
from cse_advisor import rates_alerts, telegram_bot, world_alerts, alerts
from cse_advisor.db import AlertEvent, CreditRating, LkBond, LkBondPrice, MacroDaily

FIX = Path(__file__).parent / "fixtures" / "curve"
SEARCH = json.loads((FIX / "search_lkb0.json").read_text())
BARS = {k: [{"ts": datetime.fromisoformat(b["ts"]), "close": b["close"]} for b in v] for k, v in json.loads((FIX / "bars.json").read_text()).items()}


@pytest.fixture()
def S(monkeypatch):
    Ses = C.SessionLocal                                   # conftest's in-memory database
    for mod in (rates_alerts, world_alerts, alerts):
        monkeypatch.setattr(mod, "SessionLocal", Ses)
    from cse_advisor import accounts
    monkeypatch.setattr(accounts, "telegram_owner", lambda s: "local")
    sent: list[str] = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    return Ses, sent


def load(monkeypatch, Ses):
    """The saved search and bars, through discover / refresh / build_cm."""
    pages = {0: SEARCH, 50: {"symbols": [], "symbols_remaining": 0}}
    C.discover(get=lambda q, start: pages.get(start, {"symbols": []}) if q == "LKB0" else {"symbols": []})
    with Ses.begin() as s:                                 # only the bonds we have bars for
        for b in s.scalars(select(LkBond)):
            b.active = b.isin in BARS
    for isin in BARS:
        with Ses.begin() as s:
            if s.get(LkBond, isin) is None:                  # on the second search page
                m = {"LKB02039H156": (10.5, date(2039, 8, 15)), "LKB03043F011": (9.0, date(2043, 6, 1))}.get(isin)
                if m:
                    s.add(LkBond(isin=isin, coupon=m[0], maturity=m[1], description="test", active=True))
    C.refresh(60, fetch=lambda isin, n: BARS[isin])
    return C.build_cm()


# ---------------------------------------------------------------- bond maths
def test_par_bond_yields_its_coupon_and_accrued_interest():
    on = date(2026, 6, 15)
    assert C.ytm(100, 11.0, date(2031, 6, 15), on) == pytest.approx(11.0, abs=1e-3)       # on a coupon date: no accrued
    assert C.accrued(11.0, date(2031, 6, 15), on) == 0
    assert C.accrued(11.0, date(2031, 6, 15), date(2026, 9, 15)) == pytest.approx(5.5 * 92 / 183, abs=1e-6)
    assert C.ytm(100, 11.0, date(2026, 6, 1), on) is None                                  # matured


def test_the_ten_year_matches_the_market_page():
    # Government of Sri Lanka 10.85% 15-AUG-2036 at 91.191 on 4 Dec 2026: worldgovernmentbonds showed the 10-year at 12.432%
    assert C.ytm(91.191, 10.85, date(2036, 8, 15), date(2026, 12, 4)) == pytest.approx(12.43, abs=0.01)


def test_par_sensitivity_and_zero_price():
    p = C.par_sensitivity(12.0, 10)
    assert 5.5 < p["duration"] < 5.9 and p["up_100"] < 0 < p["down_100"] and abs(p["down_100"]) > abs(p["up_100"])   # convexity
    assert C.zero_price(12.0, 10) == pytest.approx(100 / 1.06 ** 20, abs=0.01)


def test_stale_marks():
    assert C.stale_flags([1, 1, 2] + [3] * 10 + [4]) == [False] * 12 + [True, False]


# ---------------------------------------------------------------- the fit
def test_fit_follows_a_known_curve_and_never_extrapolates():
    true = {"b": [13.0, -3.5, 1.0], "tau": 2.0}
    pts = [(t, C.ns_at(true, t)) for t in (0.5, 0.8, 1, 1.5, 2, 2.5, 3, 4, 5, 6, 7, 8, 9)]
    p = C.fit(pts)
    assert p["rms_bp"] < 3 and all(abs(C.curve_at(p, t) - C.ns_at(true, t)) < 0.06 for t in (1.2, 3.5, 5.5, 8.5))   # bonds a year apart: within 6 bp
    cur = C.day_curve(p, date(2026, 12, 4), {})
    assert "15y" not in cur and "10y" not in cur and cur["9y"][1] == "fit"                 # bonds reach 9 years: nothing past ~9.25
    assert C.fit(pts[:4]) is None                                                           # too few bonds


def test_fit_drops_an_odd_bond():
    true = {"b": [13.0, -3.5, 1.0], "tau": 2.0}
    pts = [(t, C.ns_at(true, t)) for t in (0.5, 1, 1.5, 2, 3, 4, 5, 6, 7, 9)] + [(5.5, 14.0)]
    p = C.fit(pts)
    assert p["dropped"] == 1 and abs(C.curve_at(p, 5.5) - C.ns_at(true, 5.5)) < 0.05


def test_bills_take_3m_and_6m_only_when_fresh():
    d = date(2026, 12, 4)
    bills = {"3m": [([date(2026, 11, 26)], [9.55])], "6m": [([date(2026, 11, 10)], [10.0])]}
    p = C.fit([(t, 10 + 0.25 * t) for t in (0.3, 0.5, 1, 2, 3, 5, 7, 10)])
    cur = C.day_curve(p, d, bills)
    assert cur["3m"] == (9.55, "auction") and cur["6m"][1] == "fit"                         # 8 days old: used; 24 days: not


def test_spread_labels():
    assert [C.spread_label(v) for v in (-30, -5, 8, 166, None)] == ["inverted", "flat", "flat", "normal", None]


# ---------------------------------------------------------------- from the saved TradingView responses
def test_search_parsing():
    bonds = C.parse_search(SEARCH)
    assert len(bonds) == len(SEARCH["symbols"]) and all(b["isin"].startswith("LKB") for b in bonds)
    b = next(x for x in bonds if x["isin"] == "LKB01136H151")
    assert (b["coupon"], b["maturity"]) == (10.85, date(2036, 8, 15))
    assert C.parse_search({"symbols": [{"symbol": "YV21", "description": "Government of Sri Lanka 3.1% 15-JAN-2030 RegS", "country": "LK"}]}) == []


def test_curve_from_saved_prices(S, monkeypatch):
    Ses, _ = S
    built = load(monkeypatch, Ses)
    assert built["days"] >= 40
    with Ses() as s:
        last = L.last(s, C.CODE["10y"])
        assert last[0] == date(2026, 12, 4) and last[1] == pytest.approx(12.43, abs=0.12)
        assert L.last(s, C.CODE["5y"])[1] == pytest.approx(11.49, abs=0.08)
        assert L.last(s, "lk_y10") == last and L.last(s, "lk_y7") is not None              # the benchmarks follow the curve
        assert L.last(s, C.CODE["15y"])[1] == pytest.approx(12.69, abs=0.15)
        n_prices = s.scalar(select(LkBondPrice).limit(1))
        assert n_prices is not None and n_prices.ytm is not None
    C.refresh(60, fetch=lambda isin, n: BARS[isin])                                          # again: nothing new
    with Ses() as s:
        assert len(list(s.scalars(select(LkBondPrice).where(LkBondPrice.isin == "LKB01136H151")))) == len(BARS["LKB01136H151"])


def test_the_page_view(S, monkeypatch):
    Ses, _ = S
    load(monkeypatch, Ses)
    with Ses.begin() as s:
        s.add(MacroDaily(code=L.OPR, date=date(2026, 11, 20), close=9.0))
        s.add(MacroDaily(code=L.BILLS[3], date=date(2026, 12, 3), close=9.55))
        s.add(MacroDaily(code="glb_10y_in", date=date(2026, 12, 4), close=7.315))
        s.add(MacroDaily(code="glb_10y_in", date=date(2026, 11, 3), close=7.2))
    with Ses() as s:
        v = C.view(s, date(2026, 12, 6))
    assert v["date"] == "2026-12-04" and v["fit"]["n"] >= 9
    rows = {r["tenor"]: r for r in v["table"]}
    assert rows["3m"]["source"] == "auction" and rows["3m"]["yield"] == 9.55 and rows["3m"]["source_date"] == "2026-12-03"
    assert rows["3m"]["ch_m1"] is None and rows["1y"]["ch_m1"] is not None      # bonds a month ago, the auction now: no fake move
    assert rows["10y"]["vs_policy_bp"] == pytest.approx((rows["10y"]["yield"] - 9.0) * 100, abs=0.1)
    assert rows["10y"]["ch_m1"] is not None and rows["10y"]["ch_y1"] is None                # only 60 days of saved prices
    assert rows["10y"]["up_100"] < 0 and rows["10y"]["zero_price"] < 40
    sp = {x["key"]: x for x in v["spreads"]}
    assert sp["10y_2y"]["shape"] == "normal" and 100 < sp["10y_2y"]["bp"] < 250
    assert v["matrix"]["tenors"][0] == "10Y" and v["matrix"]["rows"][0][0] == 0
    assert "m1" in v["curves"] and len(v["curves"]["now"]["points"]) >= 10
    assert v["peers"][0]["cc"] == "in" and v["peers"][0]["lk_spread_bp"] == pytest.approx((rows["10y"]["yield"] - 7.315) * 100, abs=0.1)
    assert v["history"][0]["year"] == 2026 and v["history"][0]["values"]["10y"] is not None
    assert v["spread_series"] and all(isinstance(x[1], float) for x in v["spread_series"])
    gaps = [b["fit_gap_bp"] for b in v["bonds"] if b["fit_gap_bp"] is not None]
    assert gaps and max(abs(g) for g in gaps) < 40


def test_year_end_rows_fall_back_to_bills(S):
    Ses, _ = S
    with Ses.begin() as s:
        s.add(MacroDaily(code="lk_tbill_3m", date=date(2017, 12, 28), close=7.69))
        s.add(MacroDaily(code=C.CODE["10y"], date=date(2019, 12, 31), close=10.1))
        s.add(MacroDaily(code=C.CODE["2y"], date=date(2019, 12, 31), close=9.0))
        s.add(MacroDaily(code=C.NUSED, date=date(2019, 12, 31), close=30))
    with Ses() as s:
        h = {r["year"]: r for r in C.history(s, date(2026, 12, 6))}
    assert h[2017]["values"]["3m"] == 7.69 and h[2017]["values"]["10y"] is None
    assert h[2019]["spread_10_2"] == pytest.approx(110) and 2018 not in h


def test_dealer_benchmarks_move_once(S):
    Ses, _ = S
    with Ses.begin() as s:
        s.add(MacroDaily(code="lk_y5", date=date(2026, 11, 20), close=11.42))
    assert C.move_dealer_benchmarks() == 1
    with Ses() as s:
        assert L.last(s, "lk_dy5") == (date(2026, 11, 20), 11.42) and L.last(s, "lk_y5") is None


# ---------------------------------------------------------------- the curve alert
def _cm(Ses, rows):
    with Ses.begin() as s:
        for k, d, v in rows:
            s.add(MacroDaily(code=C.CODE[k], date=d, close=v))


def test_curve_alert_only_on_big_moves_and_once(S):
    Ses, sent = S
    d = date(2026, 12, 4)
    _cm(Ses, [("5y", d - timedelta(days=7), 11.40), ("5y", d - timedelta(days=1), 11.45), ("5y", d, 11.50),
              ("10y", d - timedelta(days=7), 12.40), ("10y", d - timedelta(days=1), 12.42), ("10y", d, 12.43)])
    assert rates_alerts.curve_moves(today=d)["events"] == 0                                 # 5-10 bp: nothing
    _cm(Ses, [("5y", d + timedelta(days=1), 11.80), ("10y", d + timedelta(days=1), 12.70)])
    r = rates_alerts.curve_moves(today=d + timedelta(days=1))
    assert r["events"] == 1 and "Bond curve" in sent[-1] and "+30 bp" in sent[-1]
    assert rates_alerts.curve_moves(today=d + timedelta(days=1))["events"] == 0              # once


def test_curve_alert_skips_a_day_the_dealers_already_flagged(S):
    Ses, _ = S
    d = date(2026, 12, 4)
    _cm(Ses, [("5y", d - timedelta(days=1), 11.40), ("5y", d, 11.80)])
    with Ses.begin() as s:
        s.add(AlertEvent(user_id="local", symbol=None, kind="rates", text="Bond yields up 35 bp", key=f"rates:bonds:{d}:close", data={"big": True}))
    assert rates_alerts.curve_moves(today=d)["events"] == 0


# ---------------------------------------------------------------- ratings from headlines
@pytest.mark.parametrize("title,want", [
    ("Fitch upgrades Sri Lanka to 'CCC+'", ("Fitch", "CCC+", "upgrade", "fc")),
    ("S&P upgrades Sri Lanka to CCC+ from SD", ("S&P", "CCC+", "upgrade", "fc")),
    ("Moody's upgrades Sri Lanka's ratings to Caa1, outlook positive", ("Moody's", "Caa1", "upgrade", "fc")),
    ("Fitch Affirms Sri Lanka at 'CCC+'", ("Fitch", "CCC+", "affirm", "fc")),
    ("Fitch upgrades Sri Lanka's local-currency rating to 'CCC'", ("Fitch", "CCC", "upgrade", "lc")),
    ("S&P raises Sri Lanka’s credit rating to B- on a stable outlook", ("S&P", "B-", "upgrade", "fc")),
    ("Fitch upgrades Sri Lanka to ‘B-‌’‌; Outlook Stable", ("Fitch", "B-", "upgrade", "fc")),
    ("Sri Lanka upgraded to Caa1 by Moody’s", ("Moody's", "Caa1", "upgrade", "fc")),
    ("S&P keeps Sri Lanka rating at selective default on unfinished talks", ("S&P", "SD", "affirm", "fc")),
])
def test_rating_headlines(title, want):
    a = R.rating_action(title)
    assert (a["agency"], a["rating"], a["action"], a["scale"]) == want


@pytest.mark.parametrize("title", [
    "Fitch may upgrade Sri Lanka to B- next year: analysts",
    "Fitch affirms Commercial Bank of Ceylon at 'AA-(lka)'",
    "Fitch upgrades Sri Lanka banks' outlook",
    "Sri Lanka rupee closes at 300 to the US dollar",
    "Moody's says Sri Lanka's debt deal credit positive",
    # misread on the first real backfill (6 Dec 2026): companies, another country, reactions, watches, bonds
    "Fitch affirms Sri Lanka’s HNB at AA-; Outlook stable",
    "Fitch affirms Sri Lanka’s Hayleys ‘AAA’ rating",
    "S&P downgrades Pakistan to CCC+ from B- amid Sri Lanka style ‘flexible’ exchange rate",
    "Outlooks of Adani firms affiliated to Sri Lanka projects cut to negative by S&P",
    "Sri Lanka disputes Moody’s downgrade warning",
    "Moody’s puts Sri Lanka rating on watch for possible downgrade",
    "Sri Lanka rupee bonds quoted wide after Moody’s downgrade",
    "S&P downgrades two Sri Lanka sovereign bonds to ‘D’",
    "Vietnam’s stable exchange rate is key to FDI-driven export economy Moody’s",
])
def test_not_rating_actions(title):
    assert R.rating_action(title) is None


def test_ratings_stored_alerted_and_viewed(S):
    Ses, sent = S
    now = datetime.utcnow()
    items = [{"title": "Fitch upgrades Sri Lanka to 'CCC+'", "url": "https://economynext.com/a", "published": now - timedelta(hours=1)},
             {"title": "Moody's affirms Sri Lanka at Caa1, outlook positive", "url": "https://economynext.com/b", "published": now - timedelta(days=400)}]
    assert R.scan_items(items) == 2 and R.scan_items(items) == 0
    assert len([t for t in sent if "Credit rating" in t]) == 1                               # the old one is stored, not announced
    R.add_manual("S&P", "CCC+", date(2025, 9, 19), outlook="stable", action="upgrade")
    with Ses() as s:
        v = R.view(s)
        assert [x["agency"] for x in v["latest"]] == ["S&P", "Moody's", "Fitch"]
        assert next(x for x in v["latest"] if x["agency"] == "Moody's")["outlook"] == "positive"
        rid = s.scalar(select(CreditRating.id).where(CreditRating.agency == "S&P"))
    R.hide(rid)
    with Ses() as s:
        assert [x["agency"] for x in R.view(s)["latest"]] == ["Moody's", "Fitch"]


# ---------------------------------------------------------------- the first-time load
def test_first_load_shows_a_recent_curve_before_the_history(S, monkeypatch):
    Ses, _ = S
    pages = {0: SEARCH, 50: {"symbols": [], "symbols_remaining": 0}}
    monkeypatch.setattr(C, "_search", lambda q, start=0: pages.get(start, {"symbols": []}) if q == "LKB0" else {"symbols": []})
    calls: list[tuple[str, int, bool]] = []

    def fake_bars(isin, n):
        with Ses() as s:
            calls.append((isin, n, s.scalar(select(MacroDaily.id).where(MacroDaily.code == C.CODE["10y"]).limit(1)) is not None))
        return BARS.get(isin, [])
    monkeypatch.setattr(C, "_bars", fake_bars)
    monkeypatch.setattr(C, "refresh_peers", lambda n=30, fetch=None: 0)
    monkeypatch.setattr(R, "catch_up", lambda: {})
    steps: list[str | None] = []
    real = C.progress
    monkeypatch.setattr(C, "progress", lambda t: (steps.append(t), real(t)))
    with Ses.begin() as s:
        assert C.load_state(s)["text"] is None and C.load_state(s)["bonds"] == 0       # nothing started
    out = C.catch_up()
    assert out["recent"]["rows"] > 0 and out["prices"]["rows"] >= 0 and out["curve"]["days"] >= 40
    n90 = [c for c in calls if c[1] == 90]
    n2000 = [c for c in calls if c[1] == 2000]
    assert n90 and n2000 and not any(c[2] for c in n90)                                  # the recent stage ran first, with no curve yet
    assert all(c[2] for c in n2000)                                                       # the history stage ran with the recent curve already stored
    assert [x for x in steps if x] and steps[-1] is None                                  # progress told, then cleared
    with Ses() as s:
        assert C.load_state(s)["text"] is None and C.load_state(s)["bonds"] >= 50
        assert L.last(s, C.CODE["10y"]) is not None
    assert "update" in C.catch_up()                                                       # the second start only updates


# ---------------------------------------------------------------- a busy database (the first Raspberry Pi load died on one)
def test_retry_waits_and_tries_again_when_the_database_is_busy(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(C.time, "sleep", lambda t: slept.append(t))
    tries = {"n": 0}

    def flaky():
        tries["n"] += 1
        if tries["n"] < 3:
            raise RuntimeError("(sqlite3.OperationalError) database is locked")
        return "ok"
    assert C.retry_locked(flaky) == "ok" and tries["n"] == 3 and slept == [10.0, 20.0]


def test_retry_gives_up_after_the_last_wait_and_never_retries_other_errors(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(C.time, "sleep", lambda t: slept.append(t))

    def always_locked():
        raise RuntimeError("database is locked")
    with pytest.raises(RuntimeError):
        C.retry_locked(always_locked, waits=(1.0, 2.0))
    assert slept == [1.0, 2.0]
    slept.clear()

    def broken():
        raise ValueError("a real bug")
    with pytest.raises(ValueError):
        C.retry_locked(broken)
    assert slept == []


def test_the_dealer_move_is_not_repeated_by_a_retry(S):
    Ses, _ = S
    with Ses.begin() as s:
        s.add(MacroDaily(code="lk_y5", date=date(2026, 11, 20), close=11.42))
    assert C.move_dealer_benchmarks() == 1
    with Ses.begin() as s:                              # the curve now writes its own lk_y5; a second run must not copy that to the dealer series
        s.add(MacroDaily(code="lk_y5", date=date(2026, 12, 4), close=11.49))
    assert C.move_dealer_benchmarks() == 0
    with Ses() as s:
        assert L.last(s, "lk_dy5") == (date(2026, 11, 20), 11.42) and L.last(s, "lk_y5") == (date(2026, 12, 4), 11.49)


def test_a_failed_first_load_is_resumed_and_finishes(S, monkeypatch):
    Ses, _ = S
    pages = {0: SEARCH, 50: {"symbols": [], "symbols_remaining": 0}}
    monkeypatch.setattr(C, "_search", lambda q, start=0: pages.get(start, {"symbols": []}) if q == "LKB0" else {"symbols": []})
    monkeypatch.setattr(C, "refresh_peers", lambda n=30, fetch=None: 0)
    monkeypatch.setattr(R, "catch_up", lambda: {})
    monkeypatch.setattr(C.time, "sleep", lambda t: None)
    monkeypatch.setattr(C, "_bars", lambda isin, n: BARS.get(isin, []))
    real_store = C.store_bars

    def locked(s, bond, bars):
        raise RuntimeError("database is locked")
    monkeypatch.setattr(C, "store_bars", locked)
    out = C.catch_up()
    assert out["prices"]["failed"]                                                       # bonds that could not be stored are named
    with Ses() as s:
        assert s.get(C.Preference, C.BACKFILLED) is None                                 # not marked done
        assert "trying again" in (C.load_state(s)["text"] or "")
    monkeypatch.setattr(C, "store_bars", real_store)                                     # the database is free again
    again = C.resume()
    assert again["recent"]["rows"] > 0 and not again["prices"]["failed"] and not again["recent"]["failed"]
    with Ses() as s:
        assert s.get(C.Preference, C.BACKFILLED) is not None and C.load_state(s)["text"] is None
    assert C.resume() == {"done": True}                                                  # and then it does nothing


def test_the_move_never_copies_curve_values_on_a_pi_that_moved_before_the_flag_existed(S):
    Ses, _ = S
    with Ses.begin() as s:                              # the Pi: dealer rows already in lk_dy5, no flag, and a curve update wrote lk_y5 = lk_cm_5y
        s.add(MacroDaily(code="lk_dy5", date=date(2026, 11, 20), close=11.42))
        s.add(MacroDaily(code=C.CODE["5y"], date=date(2026, 12, 4), close=11.56))
        s.add(MacroDaily(code="lk_y5", date=date(2026, 12, 4), close=11.56))
    assert C.move_dealer_benchmarks() == 0
    with Ses() as s:
        assert L.last(s, "lk_dy5") == (date(2026, 11, 20), 11.42)                         # the dealer series is untouched
