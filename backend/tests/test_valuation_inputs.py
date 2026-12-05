"""P/BV and the other valuation ratios on the Fundamentals page: the statement's printed NAV, the checked quarterly EPS,
the live market P/E, the refreshed market snapshot. Built from ASHO's real statement lines and the figures the old
calculation gave (P/E 0.9, P/BV 1.29) against the right ones (P/E 3.01, P/BV 1.07)."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import earnings_data as E
from cse_advisor import jobs, live
from cse_advisor.analysis import valuation_inputs as V
from cse_advisor.analysis.eps_reader import q_back
from cse_advisor.analysis.fundamentals import summarize
from cse_advisor.analysis.report_parser import extract_figures
from cse_advisor.db import (Announcement, Base, CorporateAction, EarningsCompany, EarningsQuarter, FinancialReport, Security)

SEP26, JUN26, MAR26 = date(2026, 9, 30), date(2026, 6, 30), date(2026, 3, 31)
ASHO_EPS = [27.0806, 90.9072, 134.2764, 170.573, 134.5627, 188.7897, 197.1883, 325.2386, 257.9286, 281.02]     # Jun-24 .. Sep-26
FILL = "\n".join(f"Note {i}: prepared under SLFRS, subject to audit." for i in range(60))
# ASHO's real September 2026 statement: the balance sheet prints the year-end figure before the label, then current and prior year
NAV_LINES = ["2,479.24             Net Assets per Share 2,988.07              1,970.94", "Net Assets value per Share (Rs.) 2,988.07            1,970.94"]


# ---------------------------------------------------------------- the printed NAV
def test_the_printed_nav_is_the_current_quarters_not_the_year_end_one():
    r = extract_figures(FILL + "\n" + NAV_LINES[1] + "\n" + FILL, "Interim Financial Statements for the Quarter ended 30th September 2026")
    assert r["fields"]["nav_per_share"] == 2988.07


# ---------------------------------------------------------------- summarize with the corrected inputs
def old_rows():
    """What the app held for ASHO: the March 2026 year-end statement stored as a quarter (full-year figures), with equity."""
    return [{"period_end": date(2025, 3, 31), "period_type": "Q", "net_profit": 1531027028.0, "eps": 422.84},
            {"period_end": MAR26, "period_type": "Q", "net_profit": 3062433838.0, "eps": 845.78, "total_equity": 8976926344.0}]


def corrected(nav=2988.07, ttm_eps=1061.3755, **more):
    return {"ttm": {"eps": ttm_eps, "period_end": SEP26, "periods": [], "net_income": None, "revenue": None, "growth": 0.83, "ttm_prev": 580.0},
            "nav": {"value": nav, "period_end": SEP26, "source": "pdf"} if nav else None, "nav_skipped": None, "dividend_12m": 30.0, "tv": None, **more}


def test_asho_before_and_after():
    info = {"p12HiPrice": 4300.0, "p12LowPrice": 2400.0, "marketCap": 11_438_243_037.0}
    old = summarize(old_rows(), 3197.75, info, 3620843.0, {"per": 11.3, "pbv": 1.3, "date": "2026-11-11"})["ratios"]
    assert old["pe"] == pytest.approx(0.945, abs=0.01) and old["pbv"] == pytest.approx(1.29, abs=0.01) and old["roe_pct"] > 100          # the bug
    new = summarize(old_rows(), 3197.75, info, 3620843.0, {"per": 11.3, "pbv": 1.3, "date": "2026-11-11"}, corrected())
    r = new["ratios"]
    assert r["pbv"] == pytest.approx(3197.75 / 2988.07, abs=0.001) and r["pbv"] == pytest.approx(1.07, abs=0.005)
    assert r["bvps"] == 2988.07 and r["price_to_nav_discount_pct"] == pytest.approx(7.0, abs=0.1)
    assert r["eps_ttm"] == pytest.approx(1061.376, abs=0.01) and r["pe"] == pytest.approx(3.013, abs=0.005)
    assert r["roe_pct"] == pytest.approx(1061.3755 / 2988.07 * 100, abs=0.1) and r["roe_pct"] < 40
    assert r["profit_growth_pct"] == pytest.approx(83.0) and r["dividend_yield_pct"] == pytest.approx(30 / 3197.75 * 100, abs=0.01)
    assert new["ratio_meta"]["nav_as_of"] == "2026-09-30" and new["ratio_meta"]["nav_source"] == "pdf" and "old_basis_note" not in new["ratio_meta"]
    assert new["basis"].startswith("TTM to 2026-09-30")


def test_without_corrected_inputs_nothing_changes():
    a = summarize(old_rows(), 3197.75, {}, 3620843.0, None)
    b = summarize(old_rows(), 3197.75, {}, 3620843.0, None, None)
    assert a["ratios"] == b["ratios"] and a["score"] == b["score"] and a["ratio_meta"] == {}


def test_old_rows_far_behind_are_not_used_for_the_ratios_only_they_can_give():
    rows = [{"period_end": date(2025, 3, 31), "period_type": "Q", "net_profit": 500.0, "operating_profit": 900.0, "finance_cost": 100.0,
             "revenue": 5000.0, "total_equity": 4000.0, "one_off_income": 50.0}]
    out = summarize(rows, 10.0, {}, 100.0, None, corrected(nav=40.0, ttm_eps=2.0))
    r = out["ratios"]
    assert r["interest_cover"] is None and r["one_off_share_pct"] is None and r["core_eps"] is None          # 15 months old against the checked quarters
    assert "2025-03-31" in out["ratio_meta"]["old_basis_note"]
    assert r["pe"] == 5.0 and r["pbv"] == 0.25                                                               # but the corrected ones are there
    fresh = summarize([{**rows[0], "period_end": date(2026, 6, 30)}], 10.0, {}, 100.0, None, corrected(nav=40.0, ttm_eps=2.0))
    assert fresh["ratios"]["interest_cover"] == 9.0


def test_a_stock_with_no_usable_rows_still_gets_its_valuation_ratios():
    out = summarize([], 50.0, {}, 9.2e9, None, corrected(nav=9.99, ttm_eps=3.74))                              # DIAL: 0 of 12 rows usable
    assert out["has_data"] and out["ratios"]["pe"] == pytest.approx(13.37, abs=0.01) and out["ratios"]["pbv"] == pytest.approx(5.0, abs=0.01)
    assert out["score"] is not None
    assert summarize([], 50.0, {}, 9.2e9, None)["has_data"] is False


def test_a_share_issue_after_the_statement_skips_pbv_and_says_why():
    out = summarize(old_rows(), 100.0, {}, 3620843.0, None, {**corrected(nav=None), "nav_skipped": "a bonus issue (ex-date 2026-10-20) came after the statement"})
    assert out["ratios"]["pbv"] is None and out["ratios"]["bvps"] is None and "bonus issue" in out["ratio_meta"]["nav_note"]
    assert "nav" not in (out.get("valuation_band") or {}).get("parts", {})


def test_negative_book_value_gives_no_roe_or_pbv():
    out = summarize([], 5.0, {}, 6.65e8, None, corrected(nav=-0.78, ttm_eps=-1.54))                            # ACME
    assert out["ratios"]["roe_pct"] is None and out["ratios"]["pbv"] is None and out["ratios"]["pe"] is None


def test_live_market_pe_beats_the_hard_coded_one():
    out = summarize(old_rows(), 3197.75, {}, 3620843.0, {"per": 11.3, "pbv": 1.3, "date": "2026-11-11"}, corrected())
    assert out["relative"]["market_pe"] == 11.3 and out["relative"]["market_pbv"] == 1.3 and out["relative"]["market_as_of"] == "2026-11-11"
    assert out["relative"]["pbv_vs_market_pct"] == pytest.approx((3197.75 / 2988.07 / 1.3 - 1) * 100, abs=0.2)
    fb = summarize(old_rows(), 3197.75, {}, 3620843.0, None, corrected())                                     # no live figure: the settings fallback
    assert fb["relative"]["market_pe"] == 11.0 and fb["relative"]["market_as_of"] is None


def test_market_snapshot_follows_the_price():
    info = {"p12HiPrice": 4300.0, "p12LowPrice": 2400.0, "allHiPrice": 4300.0, "marketCap": 11_438_243_037.0}
    m = summarize(old_rows(), 3197.75, info, 3620843.0, None)["market"]
    assert m["market_cap"] == pytest.approx(3197.75 * 3620843.0)                       # not the frozen figure from the day the stock was added
    m = summarize(old_rows(), 4500.0, info, 3620843.0, None)["market"]                  # a new high today, before the nightly refresh
    assert m["high_52w"] == 4500.0 and m["all_time_high"] == 4500.0 and m["low_52w"] == 2400.0
    assert summarize(old_rows(), 0, info, None, None)["market"]["market_cap"] == 11_438_243_037.0


# ---------------------------------------------------------------- the data layer
@pytest.fixture()
def S(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    monkeypatch.setattr(E, "SessionLocal", S)
    monkeypatch.setattr(jobs, "SessionLocal", S)
    return S


def seed_asho(s, nav_jun=2737.11):
    for i, v in enumerate(ASHO_EPS):
        p = q_back(SEP26, len(ASHO_EPS) - 1 - i)
        s.add(EarningsQuarter(symbol="ASHO.N0000", period_end=p, eps=v, net_income=v * 3620843, revenue=v * 20e6, source="tv", status="verified"))
    s.flush()
    q = s.scalar(select(EarningsQuarter).where(EarningsQuarter.symbol == "ASHO.N0000", EarningsQuarter.period_end == JUN26))
    q.nav_per_share, q.nav_source = nav_jun, "tv"


def test_inputs_from_the_database(S):
    with S.begin() as s:
        seed_asho(s)
        s.add(EarningsCompany(symbol="ASHO.N0000", debt_to_equity=0.03, current_ratio=1.83, cfo_ttm=3.18e9, net_income_ttm=3.5e9, ratios_at=JUN26))
        s.add(Announcement(id=1, symbol="ASHO.N0000", title="Dividend", date=datetime(2026, 8, 1), category="dividend",
                           event={"kind": "cash_dividend", "dps": 30.0, "xd": str(date.today() - timedelta(days=60))}))
    with S() as s:
        c = V.inputs(s, "ASHO.N0000")
        assert c["ttm"]["eps"] == pytest.approx(1061.3755) and c["ttm"]["period_end"] == SEP26 and c["ttm"]["growth"] == pytest.approx(0.6895, abs=0.001)
        assert c["ttm"]["net_income"] == pytest.approx(1061.3755 * 3620843) and c["ttm"]["revenue"] is not None
        assert c["nav"]["value"] == 2737.11 and c["nav"]["period_end"] == JUN26 and c["nav"]["source"] == "tv"      # the newest NAV on file, dated
        assert c["dividend_12m"] == 30.0
        assert c["tv"]["debt_to_equity"] == 0.03 and c["tv"]["cfo_to_profit"] == pytest.approx(3.18 / 3.5)
        ser = V.quarterly_series(s, "ASHO.N0000")
        assert len(ser) == 8 and ser[-1]["period_end"] == "2026-09-30" and ser[-1]["revenue"] is not None
        assert V.inputs(s, "NONE.N0000") is None


def test_a_share_issue_after_the_nav_date_skips_it(S):
    with S.begin() as s:
        seed_asho(s)
        s.add(CorporateAction(symbol="ASHO.N0000", kind="bonus", ex_date=date(2026, 8, 1), ratio_new=1, ratio_old=2))
        s.add(CorporateAction(symbol="ASHO.N0000", kind="split", ex_date=date(2026, 8, 2), ignore=True))        # an ignored action does not count
    with S() as s:
        c = V.inputs(s, "ASHO.N0000")
        assert c["nav"] is None and "bonus issue" in c["nav_skipped"] and c["ttm"] is not None


def test_statement_nav_wins_over_tradingview_and_a_big_jump_is_refused(S):
    with S.begin() as s:
        seed_asho(s)
        q = s.scalar(select(EarningsQuarter).where(EarningsQuarter.symbol == "ASHO.N0000", EarningsQuarter.period_end == SEP26))
        assert E.set_nav(s, q, 2988.07, "pdf") is True and q.nav_source == "pdf"                         # 9% above June's: fine
        assert E.set_nav(s, q, 3000.0, "tv") is False and q.nav_per_share == 2988.07                     # TradingView never replaces a printed figure
        assert E.set_nav(s, q, 3300.0, "tv") is False and q.detail["tv_nav"] == 3300.0                   # ...but a >3% difference is noted
        bad = EarningsQuarter(symbol="ASHO.N0000", period_end=date(2026, 12, 31), eps=300.0, source="pdf", status="verified")
        s.add(bad)
        s.flush()
        assert E.set_nav(s, bad, 9999.0, "pdf") is False and "not used" in bad.detail["nav_note"] and bad.nav_per_share is None      # 234% above Sep's
        assert E.set_nav(s, bad, 3150.0, "pdf") is True and bad.nav_per_share == 3150.0
        assert E.latest_nav(s, "ASHO.N0000")["value"] == 3150.0 and E.latest_nav(s, "ASHO.N0000")["period_end"] == date(2026, 12, 31)


def test_tradingview_refresh_stores_nav_and_the_display_ratios(S):
    row = {"name": "ASHO.N0000", "description": "ASHO", "close": 3215.0, "earnings_per_share_diluted_fq_h": ASHO_EPS[8::-1][:9],
           "net_income_fq_h": [], "total_revenue_fq_h": [], "fiscal_period_end_current": int(datetime(2026, 6, 30).timestamp()) + 86400,
           "total_shares_outstanding_fundamental": 3620840, "book_value_per_share_fq": 2737.10719, "debt_to_equity_fq": 0.0283,
           "current_ratio_fq": 1.827, "cash_f_operating_activities_ttm": 3.18e9, "net_income_ttm": 3.509e9}
    with S.begin() as s:
        E.refresh_tv(s, [row])
    with S() as s:
        nav = E.latest_nav(s, "ASHO.N0000")
        assert nav["value"] == pytest.approx(2737.10719) and nav["source"] == "tv" and nav["period_end"] == JUN26
        c = s.get(EarningsCompany, "ASHO.N0000")
        assert c.debt_to_equity == 0.0283 and c.current_ratio == 1.827 and c.ratios_at == JUN26


def test_a_new_statement_stores_its_printed_nav_the_minute_it_is_read(S):
    with S.begin() as s:
        seed_asho(s)
        s.add(FinancialReport(id=53486, symbol="ASHO.N0000", kind="quarterly", path="p.pdf",
                              title="Interim Financial Statements for the Quarter ended 30th September 2026", uploaded=datetime(2026, 11, 10, 15, 24)))
        s.flush()
        text = FILL + "\n845.78 Basic and Diluted Earnings per Share 538.95 323.35 281.02 188.79\n" + "\n".join(NAV_LINES) + "\n" + FILL
        E.read_report(s, s.get(FinancialReport, 53486), text=text)
        q = s.scalar(select(EarningsQuarter).where(EarningsQuarter.symbol == "ASHO.N0000", EarningsQuarter.period_end == SEP26))
        assert q.nav_per_share == 2988.07 and q.nav_source == "pdf" and q.eps == 281.02


def test_backfill_copies_the_navs_older_parses_already_hold(S):
    from cse_advisor.db import Fundamental
    with S.begin() as s:
        seed_asho(s)
        s.add(Fundamental(symbol="ASHO.N0000", period_end=SEP26, period_type="Q", source="pdf", needs_review=True, detail={"nav_per_share": 2988.07}))
        s.add(Fundamental(symbol="ASHO.N0000", period_end=MAR26, period_type="Q", source="pdf_prior", detail={"nav_per_share": 1.0}))    # a comparative row: skipped
    out = E.backfill_nav(max_reads=0)
    assert out["copied"] == 1
    with S() as s:
        assert E.latest_nav(s, "ASHO.N0000")["value"] == 2988.07


# ---------------------------------------------------------------- freshness helpers
def test_today_price_only_while_the_quote_is_from_today(monkeypatch):
    from cse_advisor.cse_client import now_local
    today = str(now_local().date())
    monkeypatch.setattr(live.live, "quotes", {"ASHO.N0000": {"close": 3197.75, "time": today}, "OLD.N0000": {"close": 5.0, "time": "2020-01-01"}})
    assert live.today_price("ASHO.N0000") == 3197.75 and live.today_price("OLD.N0000") is None and live.today_price("NONE.N0000") is None


def test_company_info_is_refreshed_when_older_than_a_day(S, monkeypatch):
    from cse_advisor import ingest
    with S.begin() as s:
        s.add(Security(symbol="OLD.N0000", cse_id=1, name="OLD", updated_at=datetime.utcnow() - timedelta(days=9)))
        s.add(Security(symbol="NEW.N0000", cse_id=2, name="NEW", updated_at=datetime.utcnow() - timedelta(hours=2)))
    seen = []
    monkeypatch.setattr(ingest, "watchlist_symbols", lambda s: ["OLD.N0000", "NEW.N0000"])
    monkeypatch.setattr(ingest, "upsert_security", lambda s, sym: seen.append(sym))
    out = jobs.company_info_catch_up()
    assert seen == ["OLD.N0000"] and out == {"OLD.N0000": "refreshed"}


# ---------------------------------------------------------------- trailing dividends and net margin
def test_trailing_dividends_count_each_dividend_once_and_only_those_already_gone_ex(S):
    """DIAL: Rs 1.50 was announced twice (same ex-date), and the Rs 0.70 due on 20 Nov has not gone ex yet."""
    from cse_advisor.analysis.earnings import _dividends_12m
    today = date(2026, 11, 12)

    def div(i, xd, dps):
        return Announcement(id=i, symbol="DIAL.N0000", title="Cash Dividend", date=datetime(2026, 1, 1), category="dividend",
                            event={"kind": "cash_dividend", "dps": dps, "xd": xd})
    with S.begin() as s:
        s.add_all([div(1, "2026-11-20", 0.7), div(2, "2026-08-25", 0.7), div(3, "2026-05-26", 0.7), div(4, "2026-06-12", 1.5), div(5, "2026-06-12", 1.5),
                   div(6, "2025-09-01", 9.0)])                                                  # more than a year ago
    with S() as s:
        assert _dividends_12m(s, "DIAL.N0000", today) == pytest.approx(2.9)
        assert _dividends_12m(s, "NONE.N0000", today) is None


def test_net_margin_uses_tradingviews_definition_and_ignores_a_meaningless_one():
    banks = corrected(tv={"debt_to_equity": None, "current_ratio": None, "cfo_to_profit": None, "as_of": JUN26, "net_margin": 31.6})
    banks["ttm"].update(net_income=17.0, revenue=100.0)                                         # our own quarters give 17%: gross revenue, not the bank's
    out = summarize(old_rows(), 100.0, {}, 3620843.0, None, banks)
    assert out["ratios"]["net_margin_pct"] == 31.6 and out["ratio_meta"]["margin_source"] == "TradingView, quarter to 30 Jun 2026"
    own = corrected()
    own["ttm"].update(net_income=15.0, revenue=100.0)
    out = summarize(old_rows(), 100.0, {}, 3620843.0, None, own)
    assert out["ratios"]["net_margin_pct"] == 15.0 and "profit ÷ revenue" in out["ratio_meta"]["margin_source"]
    holding = corrected(tv={"debt_to_equity": None, "current_ratio": None, "cfo_to_profit": None, "as_of": JUN26, "net_margin": 26713.7})        # KZOO
    assert summarize(old_rows(), 100.0, {}, 3620843.0, None, holding)["ratios"]["net_margin_pct"] is None


def test_tradingview_top_up_refreshes_when_the_new_fields_were_never_loaded(S, monkeypatch):
    """After an upgrade the history can be only hours old yet lack the book values and ratios: refresh anyway."""
    calls = []
    monkeypatch.setattr(E, "refresh_tv", lambda s, rows=None: calls.append(1) or {"companies": 0})
    with S.begin() as s:
        s.add(E.Preference(key=E.TV_KEY, value=datetime.utcnow().isoformat()))
    assert E.tv_top_up() == {"companies": 0} and calls == [1]                                  # fresh, but nothing loaded: refreshed
    with S.begin() as s:
        s.add(EarningsCompany(symbol="ASHO.N0000", ratios_at=JUN26))
    assert E.tv_top_up() == {"companies": 0} and calls == [1, 1]                               # no yearly / cash flow figures yet: refreshed
    with S.begin() as s:
        from cse_advisor.db import AnnualFigure
        s.add(AnnualFigure(symbol="ASHO.N0000", fy_end=date(2026, 3, 31), fcf=1.0))
    assert "skipped" in E.tv_top_up() and calls == [1, 1]                                      # fresh and loaded: left alone


def test_the_figures_table_lists_the_checked_quarters_newest_first(S):
    with S.begin() as s:
        seed_asho(s)
        s.add(FinancialReport(id=53486, symbol="ASHO.N0000", kind="quarterly", path="cmt/x.pdf", title="Interim Financial Statements for the Quarter ended 30th September 2026"))
        q = s.scalar(select(EarningsQuarter).where(EarningsQuarter.symbol == "ASHO.N0000", EarningsQuarter.period_end == SEP26))
        q.source, q.report_id, q.nav_per_share, q.nav_source = "pdf", 53486, 2988.07, "pdf"
    with S() as s:
        t = V.quarterly_table(s, "ASHO.N0000")
    assert [r["period_end"] for r in t[:3]] == ["2026-09-30", "2026-06-30", "2026-03-31"] and len(t) == len(ASHO_EPS)
    assert t[0]["eps"] == 281.02 and t[0]["source"] == "pdf" and t[0]["nav_per_share"] == 2988.07 and t[0]["url"].endswith("cmt/x.pdf")
    assert t[1]["url"] is None and t[1]["net_profit"] == pytest.approx(257.9286 * 3620843)
