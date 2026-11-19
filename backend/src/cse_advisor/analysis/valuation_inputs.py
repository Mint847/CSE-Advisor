"""The corrected inputs for a stock's valuation ratios (Fundamentals tab, CN scorecard, engines).

The old `fundamentals` table is read from statement PDFs by a header-guessing parser: about 40% of statements are flagged
`needs_review` (and then left out), and some rows are mis-periodised (a full-year row used as a quarter, then multiplied by
four). That made TTM EPS, P/E and ROE wrong for about half the tracked stocks, and book value stale (ASHO used its March
year-end NAV, 2,479.24, instead of September's 2,988.07).

The earnings pipeline already holds every company's quarterly EPS, profit and revenue (TradingView, plus each statement read
the minute it is posted) and its net assets per share. This module hands those to `fundamentals.summarize`:

- ttm:  the last four consecutive *verified* quarters (EPS, and net income / revenue when all four have them) and their growth;
- nav:  the newest net assets per share (the statement's own printed figure, else TradingView's), skipped when a share issue
        (split, bonus, rights) came after it, because the price is then on a different share count;
- dividend_12m: cash dividends with an ex-date in the last 12 months (stored XD announcements);
- tv:   TradingView's debt/equity, current ratio and operating cash flow, shown as they are (display only, never scored).
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import CorporateAction, EarningsCompany, EarningsQuarter
from .earnings import _dividends_12m, card
from .eps_reader import q_back


def _share_change_after(s: Session, symbol: str, since: date) -> CorporateAction | None:
    return s.scalar(select(CorporateAction).where(CorporateAction.symbol == symbol, CorporateAction.kind.in_(("rights", "bonus", "split")),
                                                  CorporateAction.ignore.is_(False), CorporateAction.ex_date > since,
                                                  CorporateAction.ex_date <= date.today()).order_by(CorporateAction.ex_date).limit(1))


def inputs(s: Session, symbol: str) -> dict[str, Any] | None:
    """Corrected inputs for `summarize(..., corrected=...)`, or None when the stock has no quarterly history at all.
    Never raises: a failure here must not stop an analysis."""
    try:
        return _inputs(s, symbol)
    except Exception:                                   # noqa: BLE001 - the ratios fall back to the old calculation
        return None


def _inputs(s: Session, symbol: str) -> dict[str, Any] | None:
    from ..earnings_data import latest_nav
    rows = list(s.scalars(select(EarningsQuarter).where(EarningsQuarter.symbol == symbol, EarningsQuarter.eps.is_not(None))
                          .order_by(EarningsQuarter.period_end)))
    out: dict[str, Any] = {"ttm": None, "nav": None, "nav_skipped": None, "dividend_12m": None, "tv": None}
    verified = {r.period_end: r for r in rows if r.status == "verified"}
    if verified:
        latest = max(verified)
        c = card({p: r.eps for p, r in verified.items()}, latest, None)
        if c.get("complete"):
            four = [verified[date.fromisoformat(p)] for p in c["periods"]]
            ni = [r.net_income for r in four]
            rev = [r.revenue for r in four]
            out["ttm"] = {"eps": c["ttm"], "period_end": latest, "periods": c["periods"],
                          "net_income": sum(ni) if None not in ni else None, "revenue": sum(rev) if None not in rev else None,
                          "growth": c.get("yoy_ttm"), "ttm_prev": c.get("ttm_prev")}
    nav = latest_nav(s, symbol)
    if nav and nav["value"] is not None:
        ch = _share_change_after(s, symbol, nav["period_end"])
        if ch is not None:
            out["nav_skipped"] = (f"a {ch.kind} issue (ex-date {ch.ex_date}) came after the {nav['period_end']} statement, so its net assets per share "
                                  "is on a different share count from today's price")
        else:
            out["nav"] = nav
    out["dividend_12m"] = _dividends_12m(s, symbol, date.today())
    comp = s.get(EarningsCompany, symbol)
    if comp is not None and comp.ratios_at is not None:
        out["tv"] = {"debt_to_equity": comp.debt_to_equity, "current_ratio": comp.current_ratio, "as_of": comp.ratios_at, "net_margin": comp.net_margin_ttm,
                     "cfo_to_profit": (comp.cfo_ttm / comp.net_income_ttm) if comp.cfo_ttm is not None and comp.net_income_ttm else None}
    if not any((out["ttm"], out["nav"], out["nav_skipped"], out["dividend_12m"], out["tv"])):
        return None
    return out


def quarterly_series(s: Session, symbol: str, n: int = 8) -> list[dict[str, Any]]:
    """The last `n` quarters' revenue and net income (LKR) for the Fundamentals chart: every company, 8 years of history."""
    rows = list(s.scalars(select(EarningsQuarter).where(EarningsQuarter.symbol == symbol).order_by(EarningsQuarter.period_end.desc()).limit(n + 4)))
    rows = [r for r in rows if r.revenue is not None or r.net_income is not None][:n]
    return [{"period_end": str(r.period_end), "revenue": r.revenue, "net_profit": r.net_income, "eps": r.eps} for r in reversed(rows)]


def quarterly_table(s: Session, symbol: str, n: int = 12) -> list[dict[str, Any]]:
    """The checked quarterly figures, newest first, for the Fundamentals 'Figures' table: the same ones the earnings card,
    the P/E and the chart use (TradingView's history plus each statement read the moment it is posted)."""
    from ..db import FinancialReport
    from ..earnings_data import report_url
    rows = list(s.scalars(select(EarningsQuarter).where(EarningsQuarter.symbol == symbol, EarningsQuarter.eps.is_not(None))
                          .order_by(EarningsQuarter.period_end.desc()).limit(n)))
    reps = {r.id: r for r in s.scalars(select(FinancialReport).where(FinancialReport.id.in_([q.report_id for q in rows if q.report_id])))}
    return [{"period_end": str(q.period_end), "revenue": q.revenue, "net_profit": q.net_income, "eps": q.eps,
             "nav_per_share": q.nav_per_share, "nav_source": q.nav_source, "source": q.source, "status": q.status, "check": q.check,
             "released_at": q.released_at.isoformat(sep=" ", timespec="minutes") if q.released_at else None,
             "url": report_url(reps[q.report_id]) if q.report_id in reps else None} for q in rows]
