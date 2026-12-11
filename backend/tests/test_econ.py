"""Sri Lanka's economy beyond rates (Phase C, 11 Dec 2026): the TradingView economic series and the releases they make,
the surprise maths (consensus where there is one, else "vs previous"), liquidity read from article text, fuel and power
decisions read from headlines, the alerts and the /api/econ payload. No network: every fetch is a fake."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from cse_advisor import admin_prices as AP, econ_api, lk_econ as E, lk_rates as L, rates_alerts, releases as R, telegram_bot
from cse_advisor.auth import User
from cse_advisor.db import AlertEvent, Headline, MacroDaily, MarketDaily, RateEvent

ME = User(uid="local", admin=True)


@pytest.fixture()
def S(monkeypatch):
    monkeypatch.setattr(telegram_bot, "enabled", lambda: False)
    return E.SessionLocal                                   # conftest's in-memory database, shared by every module


def q_bars(values: list[float], start: date = date(2024, 3, 31)) -> list[dict]:
    """Quarter-end bars."""
    out, y, m = [], start.year, start.month
    for v in values:
        d = date(y, m, 30 if m in (6, 9) else 31)
        out.append({"ts": datetime.combine(d, datetime.min.time()), "close": v})
        m += 3
        if m > 12:
            m -= 12
            y += 1
    return out


# ---------------------------------------------------------------- series and releases
def test_a_first_fill_stores_history_without_releases_then_a_new_quarter_is_one(S):
    bars = q_bars([100, 101, 102, 103, 104, 105])
    with S.begin() as s:
        assert E.store(s, "LKGDPMAN", bars) == []
        assert s.query(MacroDaily).filter_by(code="lk_gdp_manu").count() == 6
    seen = datetime(2026, 9, 20, 4, 0)
    with S.begin() as s:
        new = E.store(s, "LKGDPMAN", q_bars([100, 101, 102, 103, 104, 105, 112.2]), seen=seen)
    assert len(new) == 1
    r = new[0]
    assert r["kind"] == "gdp_manu" and r["actual"] == pytest.approx(round((112.2 / 102 - 1) * 100, 2))   # vs the same quarter a year before
    assert r["previous"] == pytest.approx(round((105 / 101 - 1) * 100, 2))
    with S() as s:
        ev = s.get(RateEvent, r["id"])
    assert ev.date == date(2026, 9, 20) and ev.title == "GDP from manufacturing Q3 2025" and ev.source == "tradingview"
    with S.begin() as s:                                     # the same bars again: nothing new
        assert E.store(s, "LKGDPMAN", q_bars([100, 101, 102, 103, 104, 105, 112.2])) == []


def test_store_only_series_and_unchanged_tax_rates_make_no_release(S):
    with S.begin() as s:
        E.store(s, "LKLR", [{"ts": "2026-08-31", "close": 9.25}])
        assert E.store(s, "LKLR", [{"ts": "2026-08-31", "close": 9.25}, {"ts": "2026-09-30", "close": 9.5}]) == []   # kind None
        E.store(s, "LKCTR", [{"ts": "2024-12-31", "close": 30.0}])
        assert E.store(s, "LKCTR", [{"ts": "2024-12-31", "close": 30.0}, {"ts": "2025-12-31", "close": 30.0}]) == []  # carried over
        new = E.store(s, "LKCTR", [{"ts": "2026-12-31", "close": 25.0}])
    assert len(new) == 1 and new[0]["kind"] == "tax_corp" and new[0]["actual"] == 25.0 and new[0]["previous"] == 30.0


def test_scaled_values_and_period_labels():
    pts = [(date(2026, 3, 31), 54_875_000_000.0), (date(2026, 6, 30), 55_124_000_000.0)]
    assert E.shown(pts, 1, E.SERIES["LKED"]) == pytest.approx(55.124)
    assert E.period_label(date(2026, 6, 30), "Q") == "Q2 2026" and E.period_label(date(2026, 8, 31), "M") == "Aug 2026"
    assert E.period_label(date(2025, 12, 31), "A") == "2025"
    assert E.shown([(date(2026, 3, 31), 1.0)], 0, E.SERIES["LKGDPA"]) is None          # no year-before quarter yet


def test_update_retries_once_skips_a_dead_series_and_alerts_the_new_releases(S, monkeypatch):
    calls: dict[str, int] = {}
    with S.begin() as s:
        E.store(s, "LKIPYY", [{"ts": "2026-06-30", "close": 0.8}])

    def fake(sym, n=400):
        calls[sym] = calls.get(sym, 0) + 1
        if sym == "LKBCOI" and calls[sym] == 1:
            raise OSError("socket closed")                   # recovers on the retry
        if sym == "LKFI":
            raise OSError("always down")
        if sym == "LKIPYY":
            return [{"ts": "2026-06-30", "close": 0.8}, {"ts": "2026-07-31", "close": 0.2}]
        return [{"ts": "2026-06-30", "close": 101.0}]
    sent = []
    monkeypatch.setattr(R, "alert", lambda new: sent.append(new) or {"events": len(new)})
    out = E.update(fetcher=fake, sleep=lambda x: None, only=["LKIPYY", "LKBCOI", "LKFI"])
    assert out["failed"] == ["LKFI"] and calls["LKBCOI"] == 2 and calls["LKFI"] == 2
    assert out["released"] == 1 and sent[0][0]["kind"] == "ip" and sent[0][0]["actual"] == 0.2


def test_the_calendar_backfill_runs_once(S):
    js = {"result": [{"title": "Inflation Rate YoY", "date": "2023-05-31T09:30:00.000Z", "actual": 25.2, "previous": 35.3, "forecast": None},
                     {"title": "GDP Growth Rate YoY", "date": "2026-12-15T04:00:00.000Z", "actual": None, "previous": 4.2, "forecast": None},
                     {"title": "Something else", "date": "2026-12-15T04:00:00.000Z"}]}
    assert E.backfill_calendar(js=js) == {"events": 2}
    assert E.backfill_calendar(js=js) == {"skipped": True}
    with S() as s:
        assert s.get(RateEvent, "cpi:2023-05-31").actual == 25.2


# ---------------------------------------------------------------- liquidity in article text
@pytest.mark.parametrize("text,liq", [
    ("As a result, excess market liquidity swelled to 472.44 billion rupees by end-November.", 472.44),
    ("Those dollar purchases pushed excess liquidity in the banking system to around 450 billion rupees, analysts noted.", 450),
    ("Analysts said excess rupee liquidity was about 160 billion rupees on Friday.", 160),
    ("Once absorbed, excess liquidity in the market is expected to decline toward 200 billion to 300 billion rupees.", None),   # a forecast
    ("The SRR increase will absorb nearly 150 billion rupees of excess liquidity.", None),                                       # an amount absorbed
    ("Fitch: the bank deploys excess foreign-currency liquidity.", None),
])
def test_liquidity_levels_only(text, liq):
    assert E.parse_liquidity(text).get("liq") == (pytest.approx(liq) if liq else None)


def test_call_money_level_not_its_change():
    assert E.parse_liquidity("The call money rate was 8.95 percent on Monday.")["call"] == 8.95
    assert "call" not in E.parse_liquidity("The interbank call money rate rose by 108 basis points.")


def test_store_liquidity_from_feed_items(S):
    items = [{"title": "Sri Lanka IMF review", "body": "excess market liquidity swelled to 472 billion rupees.", "published": datetime(2026, 12, 3, 3, 0)},
             {"title": "Bonds", "body": "nothing here", "published": datetime(2026, 12, 3, 4, 0)}]
    with S.begin() as s:
        assert E.store_liquidity(s, items) == 1
    with S() as s:
        assert E.points(s, "lk_liq") == [(date(2026, 12, 3), 472.0)]


# ---------------------------------------------------------------- surprises
def ev(kind, d, actual, previous=None, forecast=None, rid=None):
    return RateEvent(id=rid or f"{kind}:{d}", kind=kind, date=d, title=kind, actual=actual, previous=previous, forecast=forecast, source="calendar")


def test_expected_is_the_consensus_else_the_previous_figure():
    assert R.expected_of(ev("cpi", date(2026, 1, 1), 5, previous=4, forecast=4.5)) == (4.5, "consensus")
    assert R.expected_of(ev("ncpi", date(2026, 1, 1), 5, previous=4)) == (4, "previous")
    assert R.expected_of(ev("gdp", date(2026, 1, 1), 5)) == (None, "none")


def test_z_needs_history_of_the_same_basis_and_ignores_a_crisis_outlier():
    d0 = date(2022, 1, 1)
    rows = [ev("cpi", d0, 60, previous=30, rid="crisis")]                              # a 30-point jump vs previous, 2022
    rows += [ev("cpi", d0 + timedelta(days=30 * i), 5 + s, previous=5, forecast=5, rid=f"c{i}")
             for i, s in enumerate((0.1, -0.1, 0.2, -0.2, 0.1, 0.0, -0.1), start=1)]
    rows.append(ev("cpi", date(2026, 11, 30), 5.6, previous=5.0, forecast=5.0, rid="now"))
    out = {r["id"]: r for r in R.scored(rows)}
    assert out["c1"]["z"] is None                                                     # one earlier consensus surprise only
    now = out["now"]
    assert now["basis"] == "consensus" and now["surprise"] == pytest.approx(0.6)
    assert now["z"] is not None and now["z"] > R.BIG_Z and now["size"] == "big"      # the 2022 jump (other basis) is not in its scale
    w = R.words(now)
    assert w.startswith("CCPI inflation (Colombo): +5.6%, expected +5.0% (consensus)") and "big for this release" in w


def test_scale_is_robust_and_falls_back_when_most_surprises_are_zero():
    assert R.scale([0.1] * 3) is None
    assert R.scale([0.0, 0.0, 0.0, 0.0, 0.0, 0.25, -0.5]) == pytest.approx(R.statistics.pstdev([0.0, 0.0, 0.0, 0.0, 0.0, 0.25, -0.5]))
    assert R.scale([0.1, -0.1, 0.2, -0.2, 0.1, 0.0, 30.0]) < 1                                                   # the outlier barely counts


def test_a_gdp_release_from_the_calendar_is_alerted_with_its_surprise(S):
    with S.begin() as s:
        for i, (a, p) in enumerate(((4.0, 4.5), (4.5, 4.0), (5.0, 4.5), (4.7, 5.0), (5.3, 4.7), (4.8, 5.3)), start=1):
            s.add(ev("gdp", date(2025, 1, 1) + timedelta(days=91 * i), a, previous=p, rid=f"gdp:old{i}"))
        s.add(ev("gdp", date.today(), 6.5, previous=4.8, rid=f"gdp:{date.today()}"))
    out = rates_alerts.releases([{"id": f"gdp:{date.today()}", "kind": "gdp", "date": date.today(), "actual": 6.5, "previous": 4.8, "forecast": None}])
    assert out["events"] >= 1
    with S() as s:
        texts = [e.text for e in s.scalars(select(AlertEvent))]
    assert any(t.startswith("GDP growth: +6.5%, previous +4.8% (+1.70 pts vs previous") for t in texts)


def test_new_series_releases_alert_under_the_rates_rule(S):
    with S.begin() as s:
        s.add(RateEvent(id="econ:lk_bci:2026-09-30", kind="bci", date=date.today(), title="Business confidence (CBSL) Q3 2026", actual=95.0,
                        previous=101.0, source="tradingview"))
    out = R.alert([{"id": "econ:lk_bci:2026-09-30"}])
    assert out["events"] == 1
    with S() as s:
        t = s.scalar(select(AlertEvent.text))
    assert t == "Business confidence (CBSL) Q3 2026: 95.0, previous 101.0 (-6.00 vs previous)."


# ---------------------------------------------------------------- fuel and power
@pytest.mark.parametrize("title,want", [
    ("Octane 92 petrol price reduced by Rs. 30 from midnight", [("petrol92", -30.0, None)]),
    ("CPC increases auto diesel price by Rs 15 to Rs 318", [("diesel", 15.0, 318.0)]),
    ("Fuel prices cut: Petrol 92 and super diesel down by Rs 10", [("petrol92", -10.0, None), ("super_diesel", -10.0, None)]),
    ("Sri Lanka cuts fuel prices by Rs 20", [("fuel", -20.0, None)]),
    ("No change in fuel prices for December: CPC", [("fuel", 0.0, None)]),
    ("CPC likely to cut fuel prices by Rs 25 next week", []),
    ("Petrol, diesel prices rose just 7% in India in four years", []),
    ("Sri Lanka's fuel price hike tests central bank's inflation target", []),
])
def test_fuel_headlines(title, want):
    assert [(x["grade"], x["change"], x["price"]) for x in AP.parse_fuel(title)] == want


@pytest.mark.parametrize("title,want", [
    ("No electricity tariff revision for fourth quarter of 2026: PUCSL", {"change": 0.0, "hold": True}),
    ("PUCSL approves 15% cut in electricity tariffs from July", {"change": -15.0, "hold": False}),
    ("Electricity tariffs increased by 18% from today: PUCSL", {"change": 18.0, "hold": False}),
    ("CEB proposes 20% electricity tariff hike", None),
    ("Sri Lanka faces risk of power cuts and tariff hikes during 2027 dry season, experts warn", None),
])
def test_power_headlines(title, want):
    assert AP.parse_power(title) == want


def test_one_row_per_day_and_grade_foreign_items_skipped_and_holds_merged(S):
    t0 = datetime(2026, 11, 29, 22, 0)
    items = [{"title": "Octane 92 petrol price reduced by Rs. 30 from midnight", "published": t0, "source": "Ada Derana", "kind": "local"},
             {"title": "Octane 92 petrol price reduced by Rs. 30 from midnight", "published": t0 + timedelta(minutes=20), "source": "Daily Mirror", "kind": "local"},
             {"title": "OIL PRICE WATCH: Big rollbacks on diesel by Rs 5", "published": t0, "source": "Google News", "kind": "company"},
             {"title": "No electricity tariff revision for fourth quarter of 2026: PUCSL", "published": datetime(2026, 11, 10, 9), "source": "Ada Derana", "kind": "local"},
             {"title": "No electricity tariff revision for fourth quarter of 2026: PUCSL", "published": datetime(2026, 11, 11, 7), "source": "Daily FT", "kind": "local"}]
    with S.begin() as s:
        new = AP.store(s, items)
    assert [(x["kind"], x.get("grade")) for x in new] == [("fuel", "petrol92"), ("power", None)]
    with S() as s:
        sm = AP.summary(s, days=10_000)
    assert sm["fuel"][0]["change"] == -30 and sm["power"][0]["change"] == 0


def test_scan_headlines_and_its_alert(S, monkeypatch):
    now = datetime.now()
    with S.begin() as s:
        s.add(Headline(id="h1", source="Ada Derana", outlet="Ada Derana", title="Octane 92 petrol price reduced by Rs. 30 from midnight",
                       link="https://x/1", published=now - timedelta(hours=2), kind="local"))
    out = AP.scan_headlines()
    assert out["new"] == 1 and out["alerts"]["events"] == 1
    with S() as s:
        t = s.scalar(select(AlertEvent.text))
    assert t.startswith("Petrol 92 price cut by Rs 30 a litre")


def test_the_next_fuel_review_is_the_month_end():
    assert AP.next_fuel_review(date(2026, 12, 11)) == date(2026, 12, 31)
    assert AP.next_fuel_review(date(2026, 12, 31)) == date(2027, 1, 31)
    assert AP.next_fuel_review(date(2027, 2, 3)) == date(2027, 2, 28)


# ---------------------------------------------------------------- the payload
def test_the_econ_payload(S):
    with S.begin() as s:
        for i, (pe, tb) in enumerate(((10.0, 8.0), (12.5, 8.5))):
            d = date(2026, 11, 2) + timedelta(days=i)
            s.add(MarketDaily(date=d, per=pe, aspi=20000))
            s.add(MacroDaily(code=L.BILLS[12], date=d, close=tb))
        E.store(s, "LKBCOI", [{"ts": "2026-06-30", "close": 101.0}])
    d = econ_api.econ(ME)
    assert set(d) >= {"releases", "upcoming", "indicators", "taxes", "liquidity", "valuation", "admin", "surprise_note"}
    v = d["valuation"]["last"]
    assert v["ey"] == 8.0 and v["tbill"] == 8.5 and v["spread"] == -0.5 and "the bill pays more" in v["text"]
    assert [x["label"] for x in d["indicators"]] == ["Business confidence (CBSL)"]
    assert d["admin"]["next_fuel_review"] >= date.today().isoformat()
