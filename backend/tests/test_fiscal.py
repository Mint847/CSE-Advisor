"""The fiscal-year view on the Fundamentals tab (13 Dec 2026): Q1-Q4 by fiscal year, the year so far against last year,
records and streaks, margins, the screener fields. DIST's real quarters (after the six-month-total fix) are the example."""
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import eqs
from cse_advisor.analysis import fiscal as F
from cse_advisor.db import AnnualFigure, Base, EarningsQuarter, FinancialReport, ListedMeta

# DIST net profit (bn), March year-end, FY24/25 Q1 .. FY26/27 Q2
DIST = [(date(2024, 6, 30), 3.742), (date(2024, 9, 30), 3.724), (date(2024, 12, 31), 4.800), (date(2025, 3, 31), 2.392),
        (date(2025, 6, 30), 4.250), (date(2025, 9, 30), 4.276), (date(2025, 12, 31), 4.287), (date(2026, 3, 31), 3.938),
        (date(2026, 6, 30), 3.964), (date(2026, 9, 30), 3.835)]


def q(sym, p, ni, rev=None, eps=None, **kw):
    return EarningsQuarter(symbol=sym, period_end=p, net_income=ni * 1e9 if ni is not None else None, revenue=rev,
                           eps=eps if eps is not None else (ni / 4.6 if ni is not None else None), source=kw.pop("source", "tv"),
                           status="verified", **kw)


def dist_rows(**kw):
    return [q("DIST.N0000", p, v, rev=v * 1e9 * 3.8, **kw) for p, v in DIST]


@pytest.fixture()
def S():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, expire_on_commit=False)


# ---------------------------------------------------------------- calendar
def test_fiscal_calendar_for_march_and_december_year_ends():
    assert F.fiscal_of(date(2026, 9, 30), 3) == (2027, 2) and F.fy_name(2027, 3) == "FY26/27"
    assert F.fiscal_of(date(2026, 3, 31), 3) == (2026, 4) and F.fiscal_of(date(2026, 6, 30), 3) == (2027, 1)
    assert F.fiscal_of(date(2026, 9, 30), 12) == (2026, 3) and F.fy_name(2026, 12) == "FY2026"
    assert F.quarter_months(3)[0].upper() == "APR-JUN" and F.quarter_months(12)[3].upper() == "OCT-DEC"
    assert F.span_name([0, 1]) == "H1" and F.rest_name([0, 1]) == "H2" and F.rest_name([0, 1, 2]) == "Q4" and F.rest_name([0]) == "Q2-Q4"


# ---------------------------------------------------------------- grid and the year so far
def test_dist_grid_and_year_so_far():
    g = F.grid(dist_rows(), 3, "net_income")
    cur, ly, ly2 = g["years"][:3]
    assert [cur["fy"], ly["fy"], ly2["fy"]] == ["FY26/27", "FY25/26", "FY24/25"]
    assert cur["quarters"][2] is None and cur["total"] is None and not cur["complete"]
    assert ly["total"] == pytest.approx(16.751e9) and ly["change"] == pytest.approx(16.751 / 14.658 - 1)
    assert cur["quarters"][1]["change"] == pytest.approx(3.835 / 4.276 - 1)
    p = F.progress(g)
    assert p["span"] == "H1" and p["quarters_done"] == 2 and p["status"] == "behind"
    assert p["ytd"] == pytest.approx(7.799e9) and p["ly_same"] == pytest.approx(8.526e9) and p["change"] == pytest.approx(7.799 / 8.526 - 1)
    assert p["needs"] == pytest.approx(8.952e9) and p["ly_rest"] == pytest.approx(8.225e9) and p["needs_vs_ly_rest"] == pytest.approx(8.952 / 8.225)
    assert p["of_last"] == pytest.approx(7.799 / 16.751) and p["pace_simple"] == pytest.approx(7.799e9 * 2)
    assert p["pace_seasonal"] == pytest.approx(7.799e9 / (8.526 / 16.751))
    assert p["text"][0] == "Behind last year's pace: H1 net profit 7.80 bn against 8.53 bn in the same quarters of FY25/26 (−8.5%)."
    assert p["text"][1] == "To beat FY25/26's 16.75 bn, H2 needs 8.95 bn, 9% more than FY25/26's H2 (8.22 bn)."


def test_a_year_already_beaten_and_a_complete_year():
    rows = [q("X.N0000", p, v) for p, v in DIST[:8]] + [q("X.N0000", date(2026, 6, 30), 9.0), q("X.N0000", date(2026, 9, 30), 9.0)]
    p = F.progress(F.grid(rows, 3, "net_income"))
    assert p["status"] == "beaten" and p["needs"] < 0 and "Already above all of FY25/26" in p["text"][-1]
    done = F.progress(F.grid([q("X.N0000", p_, v) for p_, v in DIST[:8]], 3, "net_income"))
    assert done["status"] == "complete" and done["text"][0].startswith("FY25/26 complete: net profit 16.75 bn against 14.66 bn")


def test_a_missing_quarter_and_a_loss_year():
    rows = [q("Y.N0000", p, v) for p, v in DIST if p != date(2024, 12, 31)]          # FY24/25 Q3 missing
    g = F.grid(rows, 3, "net_income")
    assert g["years"][2]["total"] is None and g["years"][1]["change"] is None
    loss = [q("Z.N0000", p, -1.0) for p, _ in DIST[4:8]] + [q("Z.N0000", date(2026, 6, 30), 0.5)]
    p = F.progress(F.grid(loss, 3, "net_income"))
    assert p["of_last"] is None and any("was a loss" in t for t in p["text"]) and p["status"] == "beaten"   # any profit beats a loss year


def test_december_year_end_nine_months():
    rows = [q("COMB.N0000", date(2025, m, 30 if m in (6, 9) else 31), v) for m, v in ((3, 14.79), (6, 15.97), (9, 16.60), (12, 12.76))]
    rows += [q("COMB.N0000", date(2026, m, 30 if m in (6, 9) else 31), v) for m, v in ((3, 17.72), (6, 17.21), (9, 16.44))]
    p = F.progress(F.grid(rows, 12, "net_income"))
    assert p["fy"] == "FY2026" and p["span"] == "9 months" and p["status"] == "ahead"
    assert p["text"][1].startswith("To beat FY2025's 60.12 bn, Q4 needs 8.75 bn, 31% less than FY2025's Q4")


# ---------------------------------------------------------------- records, margins, the view
def test_records_and_streaks():
    r = F.records(F.grid(dist_rows(), 3, "net_income"), dist_rows(), 3)
    assert r["record_quarter"]["value"] == pytest.approx(4.8e9) and not r["record_quarter"]["is_latest"]
    assert r["latest"]["rank"] == 7 and r["latest"]["of"] == 10
    assert r["streak_down"] == 2 and r["streak_up"] == 0                       # Q1 and Q2 of FY26/27 both below a year before
    assert r["record_year"]["fy"] == "FY25/26" and r["record_year"]["is_latest"]
    assert r["grew_last8"] == 3 and r["last8_of"] == 6          # FY25/26 Q1, Q2 and Q4 grew; Q3 and FY26/27 Q1-Q2 fell
    assert r["best_same_quarter"]["fq"] == 2 and r["best_same_quarter"]["of"] == 3


def test_margins_and_the_bank_note():
    m = F.margins(dist_rows(), 3, lender=False)
    assert m["average"] == pytest.approx(100 / 3.8) and m["note"] is None and len(m["points"]) == 10 and m["year_ago"] is not None
    assert F.margins(dist_rows(), 3, lender=True)["note"].startswith("A bank or finance company")
    assert F.margins(dist_rows()[:3], 3, lender=False) is None                 # too few quarters


def test_view_marks_profits_worked_out_from_eps(S):
    with S.begin() as s:
        for r in dist_rows():
            if r.period_end == date(2026, 9, 30):
                r.source, r.detail = "pdf", {"ni_basis": "eps_x_shares", "ni_note": "net profit from EPS x shares (3,835.4 mn); ..."}
            s.add(r)
        s.add(FinancialReport(id=9, symbol="DIST.N0000", kind="annual", title="Annual Report 2025/26", path="a.pdf", period_date=date(2026, 3, 31)))
        s.add(ListedMeta(symbol="DIST.N0000", industry="Beverages: Alcoholic"))
        v = F.view(s, "DIST.N0000")
    assert v["fy_end_month"] == 3 and not v["fy_assumed"] and set(v["metrics"]) == {"net_income", "revenue", "eps"}
    cell = v["metrics"]["net_income"]["grid"]["years"][0]["quarters"][1]
    assert cell["derived"] and v["data_notes"][0].upper().startswith("JUL-SEP 26: NET PROFIT FROM EPS")
    assert v["metrics"]["eps"]["progress"]["span"] == "H1" and v["margins"]["note"] is None
    assert F.view(s, "NONE.N0000")["reason"] == "fewer than two quarters are known"


# ---------------------------------------------------------------- screener
def test_bulk_and_the_screener_fields(S):
    with S.begin() as s:
        for r in dist_rows():
            s.add(r)
        F._cache.update(at=0.0, data=None)
        b = F.bulk(s, max_age=0)
    d = b["DIST.N0000"]
    assert d["quarters"] == 2 and d["ytd_change"] == pytest.approx(7.799 / 8.526 - 1) and not d["beaten"]
    rows = [{"symbol": "DIST.N0000", "name": "DIST", "price": 50, "change_pct": 0, "turnover": 1, "fy": d},
            {"symbol": "UP.N0000", "name": "UP", "price": 10, "change_pct": 0, "turnover": 1,
             "fy": {"quarters": 2, "ytd_change": 0.25, "of_last": 0.6, "needs_vs_ly_rest": 0.8, "beaten": False}}]
    preset = next(p for p in eqs.PRESETS if p["id"] == "fy_ahead")
    out = eqs.run(rows, preset["spec"])
    assert [r["symbol"] for r in out["rows"]] == ["UP.N0000"] and out["rows"][0]["values"]["fy_ytd_change"] == pytest.approx(25)
    assert eqs.FIELDS["fy_needs_rest"]["get"](rows[0]) == pytest.approx(d["needs_vs_ly_rest"] * 100)


# ---------------------------------------------------------------- the audited annual figure
def test_the_annual_report_total_replaces_the_sum_of_quarters():
    """DIST FY25/26: the four interim quarters add to 16.75 bn, the audited annual report says 17.07 bn (13 Dec 2026)."""
    annual = {2026: AnnualFigure(symbol="DIST.N0000", fy_end=date(2026, 3, 31), net_income=17.066466e9, revenue=55.6e9, eps=3.71)}
    g = F.grid(dist_rows(), 3, "net_income", annual)
    ly, ly2 = g["years"][1], g["years"][2]
    assert ly["total"] == pytest.approx(17.066466e9) and ly["total_source"] == "annual" and ly["q_sum"] == pytest.approx(16.751e9)
    assert ly["annual_gap"] == pytest.approx(16.751 / 17.066466 - 1)
    assert ly2["total_source"] == "quarters" and ly2["annual"] is None                    # no annual figure: the quarters' sum
    assert ly["change"] == pytest.approx(17.066466 / 14.658 - 1)
    p = F.progress(g)
    assert p["ly_total"] == pytest.approx(17.066466e9) and p["ly_total_source"] == "annual"
    assert p["needs"] == pytest.approx(17.066466e9 - 7.799e9)
    assert p["ly_rest"] == pytest.approx(17.066466e9 - 8.526e9)                           # the two halves add up to the audited total
    assert p["text"][1] == "To beat FY25/26's 17.07 bn, H2 needs 9.27 bn, 9% more than FY25/26's H2 (8.54 bn)."
    assert p["text"][2] == ("FY25/26's 17.07 bn is the audited figure from its annual report; its four quarterly reports add up to "
                            "16.75 bn (1.8% less).")
    assert F.scale_warning(g, annual) is None
    # a year with a missing quarter still gets its total from the annual report
    rows = [r for r in dist_rows() if r.period_end != date(2025, 12, 31)]
    g2 = F.grid(rows, 3, "net_income", annual)
    assert not g2["years"][1]["complete"] and g2["years"][1]["total"] == pytest.approx(17.066466e9) and g2["years"][1]["q_sum"] is None
    p2 = F.progress(g2)
    assert p2["ly_rest"] == pytest.approx(17.066466e9 - 8.526e9) and p2["needs"] == pytest.approx(17.066466e9 - 7.799e9)
    # within 1%: no note
    near = {2026: AnnualFigure(symbol="DIST.N0000", fy_end=date(2026, 3, 31), net_income=16.8e9, revenue=55.6e9)}
    assert len(F.progress(F.grid(dist_rows(), 3, "net_income", near))["text"]) == 2


def test_quarterly_figures_far_off_the_annual_report_are_flagged(S):
    """MSL: TradingView's quarters about 1,000x smaller than the annual report. A near break-even year is not flagged."""
    rows = [q("MSL.N0000", p, v / 1000, rev=v * 1e9 * 3.8) for p, v in DIST]
    annual = {2026: AnnualFigure(symbol="MSL.N0000", fy_end=date(2026, 3, 31), net_income=16.9e9, revenue=60e9)}
    g = F.grid(rows, 3, "net_income", annual)
    w = F.scale_warning(g, annual)
    assert w and "about 1,009x less" in w and "screener leaves this company out" in w
    assert not any("audited figure" in t for t in F.progress(g)["text"])                 # the warning says it instead
    flat = {2026: AnnualFigure(symbol="X", fy_end=date(2026, 3, 31), net_income=0.01e9, revenue=60e9)}  # 0.02% of revenue
    assert F.scale_warning(F.grid(dist_rows(), 3, "net_income", flat), flat) is None
    with S.begin() as s:
        for r in rows + dist_rows():
            s.add(r)
        s.add(AnnualFigure(symbol="MSL.N0000", fy_end=date(2026, 3, 31), net_income=16.9e9, revenue=60e9, eps=3.6))
        s.add(AnnualFigure(symbol="DIST.N0000", fy_end=date(2026, 3, 31), net_income=17.066466e9, revenue=55.6e9, eps=3.71))
        v = F.view(s, "MSL.N0000")
        assert v["metrics"]["net_income"]["warning"] and v["metrics"]["eps"]["warning"]
        F._cache.update(at=0.0, data=None)
        b = F.bulk(s, max_age=0)
    assert "MSL.N0000" not in b and b["DIST.N0000"]["needs_vs_ly_rest"] == pytest.approx((17.066466 - 7.799) / (17.066466 - 8.526))
    F._cache.update(at=0.0, data=None)
