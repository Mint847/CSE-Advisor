"""GLB upgrade (G0-G5): world earnings (TradingView rows, Finnhub surprises, SEC confirmation), the beat/miss grade, the
report calendar and Colombo times, world alerts (inbox + Telegram, once), big-move alerts, the IPO pipeline (filter,
stages once each, late start, first trade -> GLB), the filings / fundamentals view, and nothing failing without keys.
Saved responses only (tests/fixtures/world); no network."""
import copy
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import alerts, db, globalstocks, ipo_watch, telegram_bot, world_alerts, world_earnings, world_filings
from cse_advisor import world_sources as ws
from cse_advisor.db import AlertEvent, Base, GlobalEarnings, GlobalFundamentals, GlobalMove, GlobalStock, IpoEvent, UserAlert

FIX = Path(__file__).parent / "fixtures" / "world"
ROWS = json.loads((FIX / "tv_rows.json").read_text())
SUBS = json.loads((FIX / "sec_submissions_nvda.json").read_text())
FACTS = json.loads((FIX / "sec_facts_nvda.json").read_text())
SEARCH = json.loads((FIX / "sec_search_anthropic.json").read_text())
PEERS = {"Electronic Technology": {"pe": 30.0, "fwd_pe": 25.0, "n": 40}, "Technology Services": {"pe": 28.0, "fwd_pe": 24.0, "n": 50}}


@pytest.fixture()
def W(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    for mod in (db, world_earnings, world_alerts, alerts, ipo_watch, globalstocks):
        monkeypatch.setattr(mod, "SessionLocal", S)
    from cse_advisor import accounts
    monkeypatch.setattr(accounts, "telegram_owner", lambda s: "local")
    sent: list[str] = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    monkeypatch.setattr(ws, "tv_sector_pes", lambda *a, **k: PEERS)
    monkeypatch.setattr(ws, "finnhub_key", lambda: None)
    monkeypatch.setattr(ws, "sec_contact", lambda: None)
    monkeypatch.setattr(ws, "tv_scan", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network in a test")))
    monkeypatch.setattr(globalstocks, "quotes", lambda syms, max_age=None: {})
    with S.begin() as s:
        for sym, name in (("NASDAQ:NVDA", "NVIDIA"), ("NASDAQ:ANT", "Anthropic"), ("KRX:000660", "SK Hynix"), ("NYSE:TSM", "TSMC (ADR)")):
            s.add(GlobalStock(symbol=sym, name=name, group="AI & chips", aliases=[name]))
    return S, sent


def load(S, rows=None):
    return world_earnings.refresh(None, rows or ROWS)


# ---------------------------------------------------------------- TradingView rows
def test_apply_row_stores_history_estimates_and_next_date(W):
    S, _ = W
    res = load(S)
    assert res["updated"] == 4 and res["new"] == []                      # a first load never alerts
    with S() as s:
        q = s.get(GlobalEarnings, ("NASDAQ:NVDA", date(2026, 10, 31)))
        assert q.eps == 2.7 and q.eps_actual == 2.68 and q.eps_estimate == pytest.approx(2.490013)
        assert q.report_time == "amc" and q.reported_at.date() == date(2026, 11, 17) and q.est_currency == "USD"
        assert s.get(GlobalEarnings, ("NASDAQ:NVDA", date(2026, 7, 31))).eps == 2.4578
        gf = s.get(GlobalFundamentals, "NASDAQ:NVDA")
        assert gf.next_date == date(2027, 2, 24) and gf.next_time is None and gf.next_at is None   # TradingView's placeholder time
        hy = s.get(GlobalEarnings, ("KRX:000660", date(2026, 9, 30)))
        assert hy.eps == pytest.approx(54729.9132) and hy.est_currency == "USD"   # history in won, the estimate pair in dollars


def test_new_quarter_and_late_actual_are_detected_once(W):
    S, _ = W
    load(S)
    rows = copy.deepcopy(ROWS)
    r = rows["NASDAQ:NVDA"]
    r["fiscal_period_end_fq"] = r["fiscal_period_end_fq"] + 92 * 86400            # 31 Jan 2027
    r["earnings_per_share_diluted_fq_h"] = [3.1] + r["earnings_per_share_diluted_fq_h"]
    r["earnings_release_date"] = r["earnings_release_date"] + 99 * 86400
    r["earnings_per_share_fq"], r["earnings_per_share_forecast_fq"] = 3.05, 2.88
    res = load(S, rows)
    assert res["new"] == [{"symbol": "NASDAQ:NVDA", "period": "2027-01-31"}]
    assert load(S, rows)["new"] == []                                       # the same figures again: nothing new


def test_currency_check_drops_card_pe_when_bases_differ(W):
    S, _ = W
    rows = copy.deepcopy(ROWS)
    rows["NYSE:TSM"]["earnings_per_share_diluted_fq_h"] = [x * 32 if x else x for x in rows["NYSE:TSM"]["earnings_per_share_diluted_fq_h"]]  # TWD per share
    load(S, rows)
    with S() as s:
        snap = world_earnings.snapshot(s, "NYSE:TSM", 363.17, peers=PEERS)
    assert snap["card"]["pe"] is None and snap["grid"] == [] and any("different bases" in n for n in snap["notes"])


# ---------------------------------------------------------------- the card and the grade
def test_surprise_grade_thresholds():
    g = world_earnings.surprise_grade
    assert g(7.6, 6.0, 0.9) == "STRONG BEAT"
    assert g(7.6, -1.0, 0.9) == "BEAT"                                      # revenue missed: not STRONG
    assert g(3.0, None, None) == "BEAT" and g(0.5, 2, 1) == "IN LINE" and g(-2.0, 1, 1) == "MISS" and g(None, 1, 1) is None
    assert world_earnings.surprise(2.68, 2.49) == pytest.approx(7.63, abs=0.01)
    assert world_earnings.surprise(-0.5, -1.0) == pytest.approx(50.0)       # a smaller loss than expected is a beat


def test_nvda_card(W):
    S, _ = W
    load(S)
    with S() as s:
        snap = world_earnings.snapshot(s, "NASDAQ:NVDA", 152.75, peers=PEERS)
    c = snap["card"]
    assert c["complete"] and c["ttm"] == pytest.approx(2.7 + 2.4578 + 2.3911 + 1.7584)
    assert c["pe"] == pytest.approx(152.75 / c["ttm"]) and snap["grid"][0]["label"] == "Current P/E"
    sig = snap["signal"]
    assert sig["grade"] == "STRONG BEAT" and sig["basis"] == "estimate" and "+7.6%" in sig["grade_why"]
    assert sig["valuation"] == "CHEAP"                                      # fwd P/E ~14 vs the 30 sector median
    assert snap["next"]["date"] == "2027-02-24" and snap["next"]["when"] == "time not announced"
    assert snap["latest"]["eps_surprise"] == pytest.approx(7.63, abs=0.01) and snap["peers"]["pe"] == 30.0


def test_price_target_upside_only_in_dollars(W):
    S, _ = W
    load(S)
    with S() as s:
        hy = world_earnings.snapshot(s, "KRX:000660", 1183000, peers=PEERS)
        nv = world_earnings.snapshot(s, "NASDAQ:NVDA", 152.75, peers=PEERS)
    assert hy["analysts"]["upside"] is None and hy["analysts"]["target_currency"] == "USD"
    assert nv["analysts"]["upside"] == pytest.approx(nv["analysts"]["target"] / 152.75 - 1)


def test_currencies_history_vs_single_figures(W):
    S, _ = W
    load(S)
    with S() as s:
        hy = world_earnings.snapshot(s, "KRX:000660", 1183000, peers=PEERS)
        nv = world_earnings.snapshot(s, "NASDAQ:NVDA", 152.75, peers=PEERS)
        hyc = world_earnings.compact(s, "KRX:000660")
    assert (hy["currency"], hy["figures_currency"]) == ("KRW", "USD")        # quarters in won; market cap, estimates in dollars
    assert (nv["currency"], nv["figures_currency"]) == ("USD", "USD")
    assert (hyc["currency"], hyc["figures_currency"]) == ("KRW", "USD")


def test_ant_card_without_price(W):
    S, _ = W
    load(S)
    with S() as s:
        snap = world_earnings.snapshot(s, "NASDAQ:ANT", None, peers=PEERS)
    assert snap["available"] and snap["card"]["complete"] and snap["card"]["pe"] is None
    assert snap["grid"] == [] and snap["signal"]["grade"] == "LOSS" and snap["signal"].get("basis") == "year_ago"


def test_colombo_times():
    at = world_earnings.approx_time("NASDAQ:NVDA", date(2027, 2, 24), "amc")
    assert at == datetime(2027, 2, 24, 21, 5)                               # 16:05 New York = 21:05 UTC (winter)
    assert world_earnings.colombo(at) == "Thu 25 Feb 02:35"                 # the next morning in Colombo
    assert world_earnings.approx_time("NASDAQ:NVDA", date(2027, 7, 1), "bmo") == datetime(2027, 7, 1, 12, 0)   # 08:00 New York in summer


def test_calendar_and_heads_up(W):
    S, sent = W
    load(S)
    with S.begin() as s:
        gf = s.get(GlobalFundamentals, "NASDAQ:NVDA")
        gf.next_date, gf.next_time, gf.next_at = date(2026, 11, 20), "amc", None
        hy = s.get(GlobalFundamentals, "KRX:000660")
        hy.next_date, hy.next_time, hy.next_at = date(2026, 11, 21), "amc", None
    with S() as s:
        cal = world_earnings.calendar(s, 14, date(2026, 11, 20))
    assert [x["ticker"] for x in cal] == ["NVDA", "000660"] and cal[0]["when"] == "after the close" and cal[0]["colombo"] == "Sat 21 Nov 02:35"
    morning = datetime(2026, 11, 20, 2, 35)                                  # 08:05 Colombo
    out = world_earnings.heads_up(date(2026, 11, 20), morning)
    assert out["events"] == 1 and "reports after the close, about Sat 21 Nov 02:35 Colombo" in sent[-1] and "EPS estimate 2.8806" in sent[-1]
    assert world_earnings.heads_up(date(2026, 11, 20), morning)["events"] == 0   # once; SK Hynix (tomorrow) is not in tonight's message


# ---------------------------------------------------------------- alerts
def test_new_result_alert_inbox_and_telegram_once(W):
    S, sent = W
    load(S)
    rows = copy.deepcopy(ROWS)
    r = rows["NASDAQ:NVDA"]
    r["fiscal_period_end_fq"] += 92 * 86400
    r["earnings_per_share_diluted_fq_h"] = [3.1] + r["earnings_per_share_diluted_fq_h"]
    r["earnings_release_date"] += 99 * 86400
    r["earnings_per_share_fq"], r["earnings_per_share_forecast_fq"] = 3.05, 2.88
    r["revenue_fq"], r["revenue_forecast_fq"] = 140e9, 131e9
    res = load(S, rows)
    out = world_earnings.notify(res["new"])
    assert out == {"events": 1, "telegram": 1}
    with S() as s:
        ev = s.scalar(select(AlertEvent).where(AlertEvent.kind == "world_results"))
    assert "EPS (USD) 3.0500 vs 2.8800 est (+5.9%)" in ev.text and "revenue (USD)" in ev.text and "STRONG BEAT" in ev.text and ev.symbol == "NASDAQ:NVDA"
    assert alerts.category(ev.kind) == "world" and ev.data["grade"] == "STRONG BEAT"
    assert "<b>NVDA</b>" in sent[-1]
    assert world_earnings.notify(res["new"])["events"] == 0                  # never twice


def test_default_rules_and_inbox_only_moves(W):
    S, sent = W
    with S.begin() as s:
        s.add(GlobalMove(symbol="NASDAQ:NVDA", date=date.today() - timedelta(days=1), pct=-6.2))
        s.add(GlobalMove(symbol="NASDAQ:NVDA", date=date.today() - timedelta(days=40), pct=9.0))   # old: never alerts
    assert globalstocks.alert_moves("NASDAQ:NVDA") == 1
    assert sent == []                                                       # the nightly recap: inbox only
    with S() as s:
        kinds = {(r.kind, r.symbol, r.params.get("telegram")) for r in s.scalars(select(UserAlert))}
        ev = s.scalar(select(AlertEvent).where(AlertEvent.kind == "world_move"))
    # the user's choice (23 Nov 2026): live level alerts and major news reach Telegram; this nightly recap still doesn't (tg_level routine)
    assert kinds == {("world_results", "*", True), ("ipo", "*", True), ("world_move", "*", True), ("world_news", "*", True)}
    assert "down -6.2%" in ev.text
    assert globalstocks.alert_moves("NASDAQ:NVDA") == 0


def test_world_alert_rule_for_one_stock(W):
    S, _ = W
    world_alerts.ensure_default_rules()
    with S.begin() as s:
        for r in s.scalars(select(UserAlert)):
            r.active = False
        s.add(UserAlert(user_id="u2", symbol="KRX:000660", kind="world_move", params={"telegram": False}))
    out = world_alerts.emit_many([{"kind": "world_move", "symbol": "NASDAQ:NVDA", "inbox": "x", "key": "k1"},
                                  {"kind": "world_move", "symbol": "KRX:000660", "inbox": "y", "key": "k2"}])
    assert out == {"events": 1, "telegram": 0}


def test_world_kinds_in_alert_api_rules():
    assert alerts.clean_params("world_results", {"telegram": "no"}) == {"telegram": False}
    assert alerts.clean_params("ipo", {}) == {"telegram": True}
    assert "inbox only" in alerts.describe("world_move", {"telegram": False})


# ---------------------------------------------------------------- SEC and Finnhub
def test_sec_confirms_quarters(W):
    S, _ = W
    load(S)
    assert world_earnings.confirm_sec("NASDAQ:NVDA", FACTS) >= 2
    with S() as s:
        q = s.get(GlobalEarnings, ("NASDAQ:NVDA", date(2026, 7, 31)))
    assert q.sec_eps == 2.46 and q.sec_form.startswith("10-Q Q2 FY2027") and "differs" not in q.sec_form


def test_results_8k_found():
    hits = world_earnings.results_8k(SUBS, date(2026, 11, 16))
    assert [h["date"] for h in hits] == ["2026-11-17"] and hits[0]["accession"] == "0001045810-26-000088"


def test_finnhub_fills_older_estimates(W):
    S, _ = W
    load(S)
    n = world_earnings.fill_finnhub("NASDAQ:NVDA", [{"actual": 2.46, "estimate": 2.40, "period": "2026-07-31", "quarter": 2, "year": 2027},
                                                    {"actual": 9.9, "estimate": 9.0, "period": "2010-01-31"}])
    assert n == 1
    with S() as s:
        q = s.get(GlobalEarnings, ("NASDAQ:NVDA", date(2026, 7, 31)))
    assert (q.eps_actual, q.eps_estimate, q.source) == (2.46, 2.40, "finnhub")


def test_nothing_breaks_without_keys(W):
    assert ipo_watch.read_calendar() == {"skipped": "no FINNHUB_API_KEY"}
    assert ipo_watch.read_sec() == {"skipped": "no SEC_CONTACT"}
    assert world_earnings.fill_finnhub("NASDAQ:NVDA") == 0 and world_earnings.confirm_sec("NASDAQ:NVDA") == 0
    assert world_earnings.check_8k(["NASDAQ:NVDA"]) == []
    with pytest.raises(RuntimeError, match="FINNHUB_API_KEY"):
        ws._fh_get("calendar/ipo", {})
    with pytest.raises(RuntimeError, match="SEC_CONTACT"):
        ws._sec_get("https://data.sec.gov/x")


def test_filings_view(W):
    S, _ = W
    load(S)
    with S() as s:
        v = world_filings.view(s, "NASDAQ:NVDA", subs=SUBS, facts=FACTS, insiders=[
            {"name": "A", "change": -1000, "transactionPrice": 150, "transactionCode": "S", "transactionDate": str(date.today())},
            {"name": "B", "change": 200, "transactionPrice": 140, "transactionCode": "P", "transactionDate": str(date.today())},
            {"name": "C", "change": 5000, "transactionPrice": 0, "transactionCode": "M", "transactionDate": str(date.today())}])
    first = v["filings"][0]
    assert first["form"] == "8-K" and first["results"] and first["items"] == ["2.02 results"]
    assert any(f["items"] == ["5.02 executive or director change"] for f in v["filings"])
    f = v["fundamentals"]
    assert f["source"] == "sec" and f["quarters"][0]["period_end"] >= "2026-07-26"
    q2 = next(q for q in f["quarters"] if q["period_end"] == "2026-07-26")
    assert q2["eps"] == 2.46 and q2["revenue"] > 4e10
    assert f["years"] and f["ratios"]["net_margin"] and 0 < f["ratios"]["net_margin"] < 1
    ins = v["insiders"]
    assert (ins["buys"], ins["sells"], ins["sell_value"]) == (1, 1, 150000.0)


def test_filings_view_non_us_uses_tradingview(W):
    S, _ = W
    load(S)
    with S() as s:
        v = world_filings.view(s, "KRX:000660")
    assert not v["us"] and v["fundamentals"]["source"] == "tradingview" and v["fundamentals"]["currency"] == "KRW"


# ---------------------------------------------------------------- IPOs
CAL = [
    {"date": "2026-12-03", "exchange": "NASDAQ Global Select", "name": "Bigco Inc", "numberOfShares": 40e6, "price": "20.00-23.00", "status": "expected", "symbol": "BIGC", "totalSharesValue": 920e6},
    {"date": "2026-12-04", "exchange": "NYSE", "name": "Smallco Corp", "numberOfShares": 5e6, "price": "10.00-12.00", "status": "expected", "symbol": "SMLC", "totalSharesValue": 60e6},
    {"date": "2026-12-04", "exchange": "NASDAQ", "name": "Rocket Acquisition Corp II", "numberOfShares": 30e6, "price": "10.00", "status": "expected", "symbol": "RKTU", "totalSharesValue": 300e6},
    {"date": "2026-12-05", "exchange": "NYSE", "name": "Databricks, Inc.", "numberOfShares": 2e6, "price": "40.00-44.00", "status": "expected", "symbol": "DBX", "totalSharesValue": 84e6},
]


def test_ipo_filter_watch_list_and_spac(W):
    S, _ = W
    with S.begin() as s:
        assert ipo_watch.apply_calendar(s, CAL, ["Databricks"], date(2026, 11, 19)) == 3          # the SPAC is skipped
    with S() as s:
        evs = {e.name: e for e in s.scalars(select(IpoEvent))}
        assert ipo_watch.qualifies(evs["Bigco Inc"]) and not ipo_watch.qualifies(evs["Smallco Corp"])
        assert ipo_watch.qualifies(evs["Databricks, Inc."]) and evs["Databricks, Inc."].watched       # small, but watched
        assert (evs["Bigco Inc"].price_low, evs["Bigco Inc"].price_high, evs["Bigco Inc"].status) == (20.0, 23.0, "expected")
    assert ipo_watch.norm("Anthropic, PBC Class A") == "anthropic" and ipo_watch.parse_price("21.00") == (21.0, 21.0)


def test_ipo_stages_once_each(W):
    S, sent = W
    with S.begin() as s:
        ipo_watch.apply_calendar(s, CAL[:1], [], date(2026, 11, 19))
    a = ipo_watch.announce(date(2026, 11, 19))
    assert a["stages"] == 1                                                  # a late start: the range only (filed marked as said)
    assert "set its IPO price range: $20.00–$23.00" in sent[-1]
    assert ipo_watch.announce(date(2026, 11, 19))["stages"] == 0
    assert ipo_watch.announce(date(2026, 11, 28))["stages"] == 1             # within 7 days: "this week"
    assert ipo_watch.announce(date(2026, 12, 2))["stages"] == 1              # the day before
    with S.begin() as s:
        ipo_watch.apply_calendar(s, [{**CAL[0], "price": "24.00", "status": "priced"}], [], date(2026, 12, 2))
    assert ipo_watch.announce(date(2026, 12, 2))["stages"] == 1 and "priced its IPO at $24.00" in sent[-1]
    with S() as s:
        ev = s.scalar(select(IpoEvent))
        assert ev.alerted == ["filed", "range", "week", "eve", "priced"]


def test_ipo_first_trade_adds_to_glb(W):
    S, sent = W
    with S.begin() as s:
        ipo_watch.apply_calendar(s, [{**CAL[0], "price": "24.00", "status": "priced"}], [], date(2026, 12, 3))
    ipo_watch.announce(date(2026, 12, 3))
    import threading
    started = []
    orig = threading.Thread.start
    threading.Thread.start = lambda self: started.append(self.name)
    try:
        assert ipo_watch.check_trading(date(2026, 12, 3), {"NASDAQ:BIGC": {"description": "Bigco Inc", "close": 30.5, "open": 31.0},
                                                           "NYSE:BIGC": {"description": "Big Other", "close": None}}) == 1
        out = ipo_watch.announce(date(2026, 12, 3))
    finally:
        threading.Thread.start = orig
    assert out["added"] == ["NASDAQ:BIGC"] and started == ["ipo-add-NASDAQ:BIGC"]
    assert "opened $31.00 vs the IPO price $24.00 (+29.2%)" in sent[-1]
    with S() as s:
        assert s.get(GlobalStock, "NASDAQ:BIGC").group == "New listings"


def test_calendar_never_moves_a_first_trade_date(W):
    S, _ = W
    with S.begin() as s:
        ipo_watch.apply_calendar(s, [{**CAL[0], "status": "priced", "price": "24.00"}], [], date(2026, 12, 3))
    ipo_watch.check_trading(date(2026, 12, 3), {"NASDAQ:BIGC": {"description": "Bigco Inc", "close": 30.5, "open": 31.0}})
    with S.begin() as s:
        ipo_watch.apply_calendar(s, [{**CAL[0], "date": "2026-10-26", "status": "priced", "price": "24.00"}], [], date(2026, 12, 9))
    with S() as s:
        ev = s.scalar(select(IpoEvent))
    assert ev.status == "trading" and ev.ipo_date == date(2026, 12, 3)


def test_ipo_trade_needs_matching_name(W):
    S, _ = W
    with S.begin() as s:
        ipo_watch.apply_calendar(s, [{**CAL[0], "status": "priced", "price": "24.00"}], [], date(2026, 12, 3))
    assert ipo_watch.check_trading(date(2026, 12, 3), {"NASDAQ:BIGC": {"description": "Unrelated Holdings", "close": 5.0}}) == 0


def test_ipo_sec_search_watched_names(W):
    S, sent = W
    with S.begin() as s:
        assert ipo_watch.apply_sec(s, SEARCH, ["Anthropic"]) == 1
        assert ipo_watch.apply_sec(s, SEARCH, ["OpenAI"]) == 0                   # mentions don't count: the filer must be the name
    with S() as s:
        ev = s.get(IpoEvent, "name:anthropic")
    assert (ev.cik, ev.symbol, ev.first_filed, ev.last_filing) == (2130357, "ANT", date(2026, 11, 2), "S-1/A")
    assert ev.last_filing_date == date(2026, 11, 17) and ev.watched
    ipo_watch.announce(date(2026, 11, 19))
    assert "Anthropic, PBC (ANT) is preparing to go public (S-1/A filed 17 Nov)" in sent[-1]


def test_listing(W):
    S, _ = W
    with S.begin() as s:
        ipo_watch.apply_calendar(s, CAL, ["Databricks"], date(2026, 11, 19))
        ipo_watch.seed_watch(s)
    with S() as s:
        L = ipo_watch.listing(s, date(2026, 11, 19))
    assert [r["name"] for r in L["upcoming"]] == ["Bigco Inc", "Databricks, Inc."]
    assert [r["name"] for r in L["smaller"]] == []                             # Smallco is 15 days out (shown within 14)
    assert {"OpenAI", "SpaceX"} <= {w["name"] for w in L["watch"]}


def test_seed_adds_ant_once(W):
    S, _ = W
    with S.begin() as s:
        s.query(GlobalStock).delete()
    with S.begin() as s:
        globalstocks.seed(s)
    with S() as s:
        assert s.get(GlobalStock, "NASDAQ:ANT").group == "New listings"
    with S.begin() as s:
        s.delete(s.get(GlobalStock, "NASDAQ:ANT"))
    with S.begin() as s:
        globalstocks.seed(s)
    with S() as s:
        assert s.get(GlobalStock, "NASDAQ:ANT") is None                           # deleting it is respected
