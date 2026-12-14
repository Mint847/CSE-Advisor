"""Quarterly earnings for every listed company: the data behind the earnings card, the results alerts and the Results page.

Two sources, each doing what it is good at:
- TradingView's public scanner (one request, ~1 s) gives up to 32 quarters of EPS, profit and revenue for ~277 of the
  ~295 CSE securities. Its figures include later corrections (SMOT's Dec-2025 EPS erratum: 101.23 -> 89.43), but a new
  statement reaches it 1-3 days late.
- The statement itself, the moment cse.lk posts it: the EPS line is read and anchored on that history
  (analysis/eps_reader.py), so the right column is known rather than guessed.
When both have a quarter and disagree by more than 2%, TradingView's figure is used and the difference is noted.

Display and alerts only: nothing here feeds an engine score (the engines keep using the `fundamentals` table).
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import cashflow_data
from .analysis.eps_reader import q_back, read_quarter_eps
from .analysis.report_parser import extract_figures, period_from_title, statement_spans
from .cse_client import client, ms_to_local
from .db import (EarningsCompany, EarningsQuarter, FinancialReport, ListedMeta, MarketClose, Preference, SessionLocal,
                 Security)

log = logging.getLogger(__name__)
logging.getLogger("pypdf").setLevel(logging.ERROR)          # malformed-but-readable PDFs log hundreds of warnings

TV_URL = "https://scanner.tradingview.com/srilanka/scan"
TV_COLS = ["name", "description", "close", "earnings_per_share_diluted_fq_h", "net_income_fq_h", "total_revenue_fq_h",
           "fiscal_period_end_current", "total_shares_outstanding_fundamental", "book_value_per_share_fq", "debt_to_equity_fq",
           "current_ratio_fq", "cash_f_operating_activities_ttm", "net_income_ttm", "net_margin_ttm"] + cashflow_data.TV_CF_COLS
MAX_Q = 32
TV_KEY = "earnings_tv_at"
INTERIM = re.compile(r"interim|quarter|months\s+ended|period\s+ended", re.I)
NOT_STATEMENT = re.compile(r"annual\s+report|trust\s+deed|prospectus|circular|errata|erratum|corrigendum", re.I)


# ---------------------------------------------------------------- TradingView history
def fetch_tv(timeout: float = 60) -> list[dict[str, Any]]:
    r = httpx.post(TV_URL, json={"columns": TV_COLS, "range": [0, 600], "markets": ["srilanka"]}, timeout=timeout,
                   headers={"User-Agent": "Mozilla/5.0 (CSE Advisor personal tool)"})
    r.raise_for_status()
    return [dict(zip(TV_COLS, x.get("d") or [])) for x in r.json().get("data", [])]


def _differs(a: float, b: float) -> bool:
    return abs(a - b) > max(0.02 * max(abs(a), abs(b)), 0.011)


def _decimals(x: float) -> int:
    s = f"{x:.6f}".rstrip("0")
    return len(s.split(".")[1]) if "." in s else 0


def _rounds_to(exact: float, printed: float) -> bool:
    """Is `exact` (TradingView's figure) the statement's `printed` figure before rounding? Statements print EPS and NAV
    to 2 decimals (RIL 0.53), TradingView carries 4 (0.5342): within half a unit of the printed last decimal."""
    dp = min(max(_decimals(printed), 1), 3)
    return abs(exact - printed) <= 0.5 * 10 ** -dp + 1e-9 and _decimals(exact) > _decimals(printed)


def _at(xs: list[Any] | None, i: int) -> float | None:
    return float(xs[i]) if xs and i < len(xs) and xs[i] is not None else None


def refresh_tv(s: Session, rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Store TradingView's quarterly history. Typed-in quarters are never touched; a quarter read from a statement is kept
    when TradingView agrees, and replaced (with a note) when TradingView later shows something else."""
    rows = fetch_tv() if rows is None else rows
    if not rows:
        raise RuntimeError("TradingView returned no securities")
    have = {(q.symbol, q.period_end): q for q in s.scalars(select(EarningsQuarter))}
    comps = {c.symbol: c for c in s.scalars(select(EarningsCompany))}
    now = datetime.utcnow()
    out: dict[str, Any] = {"companies": 0, "added": 0, "changed": 0, "revised": []}
    q_ends: dict[str, date] = {}
    for r in rows:
        sym, hist, end_ts = r.get("name"), r.get("earnings_per_share_diluted_fq_h"), r.get("fiscal_period_end_current")
        if not sym:
            continue
        c = comps.get(sym)
        if c is None:
            c = comps[sym] = EarningsCompany(symbol=sym)
            s.add(c)
        c.name = r.get("description") or c.name
        c.shares = r.get("total_shares_outstanding_fundamental") or c.shares
        c.updated_at = now
        end = datetime.fromtimestamp(end_ts, tz=timezone.utc).date() if end_ts else None
        if end is not None:
            q_ends[sym] = end
        if end is not None:                                  # display-only ratios, as at the quarter TradingView has
            c.debt_to_equity, c.current_ratio = r.get("debt_to_equity_fq"), r.get("current_ratio_fq")
            c.cfo_ttm, c.net_income_ttm, c.ratios_at = r.get("cash_f_operating_activities_ttm"), r.get("net_income_ttm"), end
            c.net_margin_ttm = r.get("net_margin_ttm")
        if not hist or end is None:
            continue
        c.tv_latest = end
        out["companies"] += 1
        for i, eps in enumerate(hist[:MAX_Q]):
            if eps is None:
                continue
            p = q_back(end, i)
            ni, rev = _at(r.get("net_income_fq_h"), i), _at(r.get("total_revenue_fq_h"), i)
            q = have.get((sym, p))
            if q is None:
                q = have[(sym, p)] = EarningsQuarter(symbol=sym, period_end=p, eps=float(eps), net_income=ni, revenue=rev, source="tv",
                                                     status="verified", updated_at=now)
                s.add(q)
                out["added"] += 1
            elif q.source == "manual":
                continue
            elif q.source == "pdf":
                d = dict(q.detail or {})
                d["tv_eps"] = float(eps)
                if q.eps is not None and _differs(q.eps, float(eps)):
                    d["pdf_eps"] = q.eps
                    q.check = (f"TradingView now shows {float(eps):g}; the statement read {q.eps:g} "
                               "(a correction or restatement, or a misread column)")[:300]
                    out["revised"].append({"symbol": sym, "period": str(p), "was": q.eps, "now": float(eps)})
                    q.eps, q.source, q.status = float(eps), "tv", "verified"
                else:
                    printed = d.get("pdf_eps", q.eps)
                    if q.eps is not None and _rounds_to(float(eps), printed):    # the same figure, unrounded: keep 4 decimals
                        d["pdf_eps"] = printed
                        q.eps = float(eps)
                        q.status, q.check = "verified", f"matches the statement (printed {printed:g}); exact figure from TradingView ✓"
                    elif q.status != "verified":
                        q.status, q.check = "verified", "matches TradingView ✓"
                # TradingView's quarter profit replaces a statement's that was missing, worked out from EPS x shares, or
                # doesn't fit the EPS (a 6- / 9-month total or Rs '000 figure); its revenue fills a dropped one
                if ni is not None and (q.net_income is None or d.get("ni_basis") == "eps_x_shares"
                                       or ni_fits(q.net_income, q.eps, c.shares) is False):
                    if q.net_income is not None and abs(q.net_income - ni) > 1e-6 * max(1.0, abs(ni)):
                        d["ni_from_tv"] = {"was": q.net_income, "now": ni}
                    q.net_income = ni
                    d.pop("ni_basis", None)
                if rev is not None and q.revenue is None:
                    q.revenue = rev
                q.detail = d
                q.updated_at = now
                out["changed"] += 1
            elif (q.eps, q.net_income, q.revenue) != (float(eps), ni, rev):
                q.eps, q.net_income, q.revenue, q.updated_at = float(eps), ni, rev, now
                out["changed"] += 1
        nav, q_end = r.get("book_value_per_share_fq"), have.get((sym, end))
        if nav is not None and q_end is not None and q_end.source != "manual":
            set_nav(s, q_end, float(nav), "tv")
    s.flush()
    try:                                                     # cash flows, balance-sheet figures and the 20-year history (display only)
        out["cash_flows"] = cashflow_data.store_tv_all(s, rows, q_ends)
    except Exception as exc:                                 # never lose the EPS history over these
        log.warning("TradingView cash flows not stored: %s", exc)
    pref = s.get(Preference, TV_KEY) or Preference(key=TV_KEY, value=None)
    pref.value = now.isoformat()
    s.add(pref)
    return out


def tv_age_hours(s: Session) -> float | None:
    p = s.get(Preference, TV_KEY)
    try:
        return (datetime.utcnow() - datetime.fromisoformat(p.value)).total_seconds() / 3600 if p and p.value else None
    except ValueError:
        return None


def tv_top_up(max_age_hours: float = 12) -> dict[str, Any]:
    with SessionLocal() as s:
        age = tv_age_hours(s)
        loaded = s.scalar(select(func.count()).select_from(EarningsCompany).where(EarningsCompany.ratios_at.is_not(None))) or 0
    with SessionLocal() as s:
        sharpened = s.get(Preference, PRECISION_KEY) is not None
        from .db import AnnualFigure
        has_cash = s.scalar(select(func.count()).select_from(AnnualFigure)) or 0          # the cash flow fields (29 Nov 2026) loaded once
    if age is not None and age < max_age_hours and loaded and sharpened and has_cash:   # recent, and it already holds the book values and ratios
        return {"skipped": f"fresh ({age:.1f} h old)"}
    with SessionLocal.begin() as s:
        out = refresh_tv(s)
        s.merge(Preference(key=PRECISION_KEY, value=True))   # once: statement EPS / NAV given TradingView's decimals (20 Nov 2026)
        return out


PRECISION_KEY = "eps_precision_v1"


# ---------------------------------------------------------------- net assets (book value) per share
NAV_JUMP = 0.5            # a statement NAV more than 50% from the previous quarter's is not used (rights / bonus / split, or a misread column)
NAV_DIFF = 0.03           # a difference above 3% between the statement's and TradingView's NAV is noted


def set_nav(s: Session, q: EarningsQuarter, nav: float, source: str) -> bool:
    """Store a net-assets-per-share figure on a quarter. The statement's own printed figure wins over TradingView's for the
    same quarter; a statement figure that jumps more than 50% from the previous quarter's is refused and says why."""
    d = dict(q.detail or {})
    if source == "tv" and q.nav_per_share is not None and q.nav_source == "pdf":
        printed = d.get("pdf_nav", q.nav_per_share)
        if _rounds_to(nav, printed):                  # the statement's figure, unrounded (23.6 -> 23.6047): keep the decimals
            d["pdf_nav"] = printed
            q.nav_per_share, q.detail = nav, d
            return True
        if q.nav_per_share and abs(nav / q.nav_per_share - 1) > NAV_DIFF:
            d["tv_nav"] = nav
            q.detail = d
        return False
    if source == "pdf":
        prev = s.scalar(select(EarningsQuarter.nav_per_share).where(EarningsQuarter.symbol == q.symbol, EarningsQuarter.period_end < q.period_end,
                                                                    EarningsQuarter.nav_per_share.is_not(None))
                        .order_by(EarningsQuarter.period_end.desc()).limit(1))
        if prev and prev > 0 and nav > 0 and abs(nav / prev - 1) > NAV_JUMP:
            d["nav_note"] = (f"the statement's NAV per share {nav:g} is {abs(nav / prev - 1) * 100:.0f}% away from the previous quarter's {prev:g}: "
                             "not used (a share issue, or a misread column)")
            q.detail = d
            return False
        if q.nav_source == "pdf" and d.get("pdf_nav") == nav and q.nav_per_share is not None:   # already sharpened: keep it
            return True
        if q.nav_source == "tv" and q.nav_per_share and _rounds_to(q.nav_per_share, nav):   # TradingView's came first and agrees
            d["pdf_nav"] = nav
            q.nav_source, q.detail = "pdf", d
            return True
        if q.nav_source == "tv" and q.nav_per_share and abs(nav / q.nav_per_share - 1) > NAV_DIFF:
            d["tv_nav"] = q.nav_per_share
    q.nav_per_share, q.nav_source = nav, source
    q.detail = d
    return True


def latest_nav(s: Session, symbol: str) -> dict[str, Any] | None:
    """The newest quarter's net assets per share, with its date and where it came from."""
    q = s.scalar(select(EarningsQuarter).where(EarningsQuarter.symbol == symbol, EarningsQuarter.nav_per_share.is_not(None))
                 .order_by(EarningsQuarter.period_end.desc()).limit(1))
    if q is None:
        return None
    return {"value": q.nav_per_share, "period_end": q.period_end, "source": q.nav_source, "note": (q.detail or {}).get("nav_note"),
            "tv_nav": (q.detail or {}).get("tv_nav")}


NAV_READ_KEY = "nav_read"


def backfill_nav(max_reads: int = 250, days: int = 75) -> dict[str, Any]:
    """One-off and resumable. (1) Tracked stocks' older statement parses already hold the printed NAV: copy it onto the quarter.
    (2) Re-read the statements posted in the last `days` (the window TradingView has not caught up with) for the NAV line only."""
    from .db import Fundamental
    out = {"copied": 0, "read": 0, "left": 0}
    with SessionLocal.begin() as s:
        for f in s.scalars(select(Fundamental).where(Fundamental.source == "pdf")):
            nav = (f.detail or {}).get("nav_per_share")
            if nav is None:
                continue
            q = s.scalar(select(EarningsQuarter).where(EarningsQuarter.symbol == f.symbol, EarningsQuarter.period_end == f.period_end))
            if q is not None and q.nav_source != "pdf" and q.source != "manual":
                out["copied"] += int(set_nav(s, q, float(nav), "pdf"))
    with SessionLocal() as s:
        p = s.get(Preference, NAV_READ_KEY)
        done = set((p.value or []) if p else [])
        todo = [r.id for r in s.scalars(select(FinancialReport).where(FinancialReport.kind == "quarterly",
                                                                      FinancialReport.uploaded >= datetime.now() - timedelta(days=days))
                                        .order_by(FinancialReport.uploaded.desc())) if r.id not in done]
    for rid in todo[:max_reads]:
        try:
            with SessionLocal.begin() as s:
                rep = s.get(FinancialReport, rid)
                period = report_period(rep)
                text = client().document_text(rep.path, max_bytes=12_000_000, max_pages=24)
                if period is not None and len(text) >= 2000:
                    nav = extract_figures(text, rep.title or "")["fields"].get("nav_per_share")
                    q = s.scalar(select(EarningsQuarter).where(EarningsQuarter.symbol == rep.symbol, EarningsQuarter.period_end == period))
                    if nav is not None and q is not None and q.source != "manual":
                        out["read"] += int(set_nav(s, q, float(nav), "pdf"))
                pp = s.get(Preference, NAV_READ_KEY) or Preference(key=NAV_READ_KEY, value=[])
                pp.value = sorted(set(pp.value or []) | {rid})
                s.add(pp)
        except Exception as exc:                          # one bad download must not stop the rest
            log.warning("NAV backfill %s failed: %s", rid, exc)
    out["left"] = max(0, len(todo) - max_reads)
    return out


# ---------------------------------------------------------------- reading
def history(s: Session, symbol: str, exclude: date | None = None) -> dict[date, float]:
    """Known quarterly EPS by quarter-end (verified figures only)."""
    rows = s.scalars(select(EarningsQuarter).where(EarningsQuarter.symbol == symbol, EarningsQuarter.eps.is_not(None),
                                                   EarningsQuarter.status == "verified"))
    return {q.period_end: q.eps for q in rows if q.period_end != exclude}


def quarters(s: Session, symbol: str) -> list[EarningsQuarter]:
    return list(s.scalars(select(EarningsQuarter).where(EarningsQuarter.symbol == symbol).order_by(EarningsQuarter.period_end)))


# ---------------------------------------------------------------- does a statement's profit fit its EPS?
# A statement's income page often shows only the year-to-date ("for the period ended 30 September" = six months for a
# March year-end), or prints figures in Rs '000. The EPS reader anchors on known history, so the quarter's EPS is right,
# but the profit and revenue taken from the page were sometimes the 6- or 9-month totals, or 1,000x too small (DIST's
# Jul-Sep 2026 quarter stored 7.80 bn, the half-year profit; the quarter was about 3.84 bn). So each statement's profit
# is checked against EPS x shares, and replaced by it when it doesn't fit (13 Dec 2026).
NI_TOLERANCE = 0.35                          # within 35% of EPS x shares fits (share issues, minorities, rounding)
CAUSES = ((2.0, "the 6-month total"), (3.0, "the 9-month total"), (4.0, "the 12-month total"), (0.001, "a figure in Rs '000"),
          (0.000001, "a figure in Rs mn"))
REPAIR_KEY = "quarter_figures_repaired"


def implied_shares(s: Session, symbol: str) -> float | None:
    """Shares behind the EPS: the median of profit / EPS over TradingView's latest quarters, else the share count."""
    rows = s.scalars(select(EarningsQuarter).where(EarningsQuarter.symbol == symbol, EarningsQuarter.source == "tv",
                                                   EarningsQuarter.eps.is_not(None), EarningsQuarter.net_income.is_not(None))
                     .order_by(EarningsQuarter.period_end.desc()).limit(12))
    ratios = sorted([q.net_income / q.eps for q in rows if abs(q.eps) >= 0.01 and q.net_income / q.eps > 0][:6])   # the latest 6
    if len(ratios) >= 2:
        return ratios[len(ratios) // 2]
    c = s.get(EarningsCompany, symbol)
    return c.shares if c is not None and c.shares else None


def recent_revenue(s: Session, symbol: str, before: date) -> float | None:
    """The median revenue of the 4 quarters before `before` (a yardstick for a misread revenue line)."""
    revs = sorted(q.revenue for q in s.scalars(select(EarningsQuarter).where(
        EarningsQuarter.symbol == symbol, EarningsQuarter.period_end < before, EarningsQuarter.revenue.is_not(None))
        .order_by(EarningsQuarter.period_end.desc()).limit(4)) if q.revenue and q.revenue > 0)
    return revs[len(revs) // 2] if revs else None


def _amount(x: float) -> str:
    return f"{x / 1e6:,.1f} mn" if abs(x) >= 1e6 else f"{x:,.0f}"


def ni_fits(ni: float | None, eps: float | None, shares: float | None) -> bool | None:
    """True / False when a profit can be checked against EPS x shares; None when it can't (no EPS, near break-even)."""
    if ni is None or eps is None or not shares or abs(eps) < 0.01:
        return None
    return abs(ni / (eps * shares) - 1) <= NI_TOLERANCE


def fit_figures(ni: float | None, rev: float | None, eps: float | None, shares: float | None,
                recent_rev: float | None, eps_checked: bool = True) -> dict[str, Any]:
    """A statement's quarter profit and revenue, checked. Returns the figures to store, the cause of a misfit and a note.
    `eps_checked` False: the EPS could not be matched to known history, so when the profit fits no known slip (a 6- / 9-month
    total, Rs '000) the profit wins and the EPS is worked out from it (`eps` in the result; LWL Jun 2026 printed 1.82 against
    a profit of 288.1 mn on 273 m shares, 1.06: the figure the next statement's six months confirm)."""
    out: dict[str, Any] = {"net_income": ni, "revenue": rev, "cause": None, "note": None, "statement_ni": ni, "statement_revenue": rev}
    ok = ni_fits(ni, eps, shares)
    if ok is False:
        implied = eps * shares                               # type: ignore[operator]
        r = ni / implied                                     # type: ignore[operator]
        cause = next((c for k, c in CAUSES if r > 0 and abs(r / k - 1) <= 0.2), None)
        if cause is None and not eps_checked:
            e = round(ni / shares, 4)                        # type: ignore[operator]
            out.update(eps=e, cause="eps_from_profit",
                       note=f"EPS worked out from the profit ({_amount(ni)} / {shares / 1e6:,.0f} m shares = {e:.2f}); "     # type: ignore[operator]
                            f"the printed EPS {eps:g} doesn't fit it")
            return out
        cause = cause or "a figure that doesn't match the EPS"
        out.update(net_income=implied, cause=cause,
                   note=f"net profit from EPS x shares ({_amount(implied)}); the statement's {_amount(ni)} looked like {cause}")
        cumulative = cause in ("the 6-month total", "the 9-month total", "the 12-month total")
        if rev is not None and recent_rev and ((cumulative and rev >= 1.6 * recent_rev) or rev <= 0.01 * recent_rev):
            out["revenue"] = None                            # the same column: left for TradingView to fill
            out["note"] += "; its revenue was dropped for the same reason"
    elif rev is not None and recent_rev and rev <= 0.01 * recent_rev:
        out.update(revenue=None, note="revenue dropped: it looked like a figure in Rs '000")
    return out


def repair_quarter_figures(force: bool = False) -> dict[str, Any]:
    """Once: check every statement-read quarter's profit against its EPS and fix the ones that don't fit."""
    with SessionLocal.begin() as s:
        if not force and s.get(Preference, REPAIR_KEY) is not None:
            return {"skipped": True}
        fixed: list[dict[str, Any]] = []
        shares: dict[str, float | None] = {}
        for q in s.scalars(select(EarningsQuarter).where(EarningsQuarter.source == "pdf", EarningsQuarter.eps.is_not(None))):
            if q.symbol not in shares:
                shares[q.symbol] = implied_shares(s, q.symbol)
            fit = fit_figures(q.net_income, q.revenue, q.eps, shares[q.symbol], recent_revenue(s, q.symbol, q.period_end))
            if fit["note"] is None:
                continue
            fixed.append({"symbol": q.symbol, "period": str(q.period_end), "was": q.net_income, "now": fit["net_income"], "cause": fit["cause"]})
            d = dict(q.detail or {})
            d.update(statement_ni=q.net_income, statement_revenue=q.revenue, ni_basis="eps_x_shares" if fit["cause"] else d.get("ni_basis"), ni_note=fit["note"])
            q.net_income, q.revenue, q.detail = fit["net_income"], fit["revenue"], d
            q.check = (f"{q.check}; {fit['note']}" if q.check else fit["note"])[:300]
            q.updated_at = datetime.utcnow()
        pref = s.get(Preference, REPAIR_KEY) or Preference(key=REPAIR_KEY, value=None)
        pref.value = {"at": datetime.utcnow().isoformat(), "fixed": len(fixed)}
        s.add(pref)
    if fixed:
        log.info("quarter figures repaired: %d %s", len(fixed), [(f["symbol"], f["period"], f["cause"]) for f in fixed])
    return {"fixed": fixed}


def report_period(rep: FinancialReport) -> date | None:
    d = period_from_title(rep.title or "")[0]
    if d is None and rep.period_date:
        d = rep.period_date.date()
    if d is None:
        return None
    return q_back(d, 0) if d.day >= 28 else None        # quarter-ends only (a stray date in a title is not a period)


def report_url(rep: FinancialReport) -> str:
    return "https://cdn.cse.lk/" + (rep.path or "").lstrip("/")


NAV_CENTS_NOTE = "printed {p:g}: read as cents, Rs {v:g} (it is about 100x the {ref})"


def nav_scaled(nav: float, refs: list[tuple[str, float | None]]) -> tuple[float, str | None]:
    """A net-assets-per-share figure printed in cents (LWL Sep 2026: "Net Asset Value Per Share (Rs.) 2882" = Rs 28.82, which
    gave a P/BV of 0.0135). `refs`: (name, value) yardsticks in order of trust: equity / shares from the same statement,
    the previous quarter's NAV, the share price. The first one present decides."""
    for name, ref in refs:
        if not ref or ref <= 0 or nav <= 0:
            continue
        r = nav / ref
        if name == "the share price":
            if r >= 50 and 0.03 <= (nav / 100) / ref <= 30:
                return nav / 100, NAV_CENTS_NOTE.format(p=nav, v=nav / 100, ref=name)
            return nav, None
        if 50 <= r <= 200:
            return nav / 100, NAV_CENTS_NOTE.format(p=nav, v=nav / 100, ref=name)
        return nav, None
    return nav, None


def last_close(s: Session, symbol: str) -> float | None:
    return s.scalar(select(MarketClose.close).where(MarketClose.symbol == symbol).order_by(MarketClose.date.desc()).limit(1))


def _earlier_quarters(s: Session, symbol: str, period: date, ytd_months: int | None) -> list[EarningsQuarter | None]:
    """The fiscal year's quarters before `period` (none for a first quarter)."""
    n = max(0, (ytd_months or 3) // 3 - 1)
    return [s.scalar(select(EarningsQuarter).where(EarningsQuarter.symbol == symbol, EarningsQuarter.period_end == q_back(period, j)))
            for j in range(1, n + 1)]


def quarter_figures(s: Session, symbol: str, period: date, figs: dict[str, Any], spans: dict[str, Any]) -> tuple[dict[str, float | None], list[str]]:
    """The quarter's own profit and revenue from the statement. A 3-month column is the quarter. A year-to-date column (six,
    nine or twelve months) is the quarter only for a first quarter; later in the year it is the year to date less the
    year's earlier quarters, when those are known (else nothing: TradingView or EPS x shares fill it). Only the Group
    column (or a one-company statement's own) is used."""
    cols, ym = figs.get("columns") or {}, spans.get("ytd_months")
    out: dict[str, float | None] = {"net_income": None, "revenue": None}
    notes: list[str] = []
    earlier: list[EarningsQuarter | None] | None = None
    for field, key in (("net_profit", "net_income"), ("revenue", "revenue")):
        v, desc = figs["fields"].get(field), cols.get(field) or ""
        if v is None or "Group" not in desc:
            continue
        if "quarter" in desc or ym == 3 or (spans["kind"] == "quarter_only" and "cumulative" not in desc):
            out[key] = v
            continue
        if spans["kind"] in ("ytd_only", "quarter_and_ytd") or "cumulative" in desc:
            earlier = _earlier_quarters(s, symbol, period, ym) if earlier is None else earlier
            vals = [getattr(q, key) if q is not None else None for q in earlier]
            if earlier and None not in vals:
                d = v - sum(vals)                                          # type: ignore[arg-type]
                if key == "revenue" and d <= 0:                            # a misread year-to-date line: not a quarter's revenue
                    notes.append(f"revenue: the statement's {ym}-month line is below the year's earlier quarters (misread): not used")
                    continue
                out[key] = d
                notes.append(f"{'net profit' if key == 'net_income' else 'revenue'}: the statement's {ym}-month figure less the year's earlier quarters")
            else:
                notes.append(f"{'net profit' if key == 'net_income' else 'revenue'}: only a {ym}-month figure, and the year's earlier quarters aren't known")
    return out, notes


def _correct_from_ytd(s: Session, rep: FinancialReport, period: date, eps: float, ytd_eps: float, ytd_months: int) -> dict[str, Any] | None:
    """A statement's year-to-date EPS less its own quarter fixes an earlier quarter of the year that was only read from a
    statement and couldn't be confirmed (or was worked out from the profit). LWL: Sep 2026's six months 1.34 less 0.28
    gives Jun 2026 1.06."""
    earlier = _earlier_quarters(s, rep.symbol, period, ytd_months)
    if not earlier or any(q is None or q.eps is None for q in earlier):
        return None
    soft = [q for q in earlier if q.source == "pdf" and (q.status != "verified" or (q.detail or {}).get("eps_basis") in ("from_profit", "eps_from_profit"))]
    if len(soft) != 1:
        return None
    q = soft[0]
    others = sum(x.eps for x in earlier if x is not q)
    new = round(ytd_eps - eps - others, 4)
    if abs(new - q.eps) <= 0.005:
        q.status = "verified"
        return None
    d = dict(q.detail or {})
    d.update(eps_before_ytd=q.eps, eps_basis="ytd_less_quarters", ytd_from=rep.id)
    was = q.eps
    q.eps, q.status, q.detail, q.updated_at = new, "verified", d, datetime.utcnow()
    q.check = (f"corrected to {new:g} from the {ytd_months}-month EPS ({ytd_eps:g}) in the {period:%b %Y} statement, "
               f"less that quarter ({eps:g}); was {was:g}")[:300]
    return {"period": str(q.period_end), "was": was, "now": new}


def read_report(s: Session, rep: FinancialReport, text: str | None = None) -> dict[str, Any]:
    """Read one interim statement into earnings_quarters: which periods it prints (3 months, the year to date, or both),
    the quarter's EPS (anchored on known history), its profit and revenue (the quarter's own, or the year to date less the
    earlier quarters), and the printed NAV. Returns what was found, for the alert; `rep.eps_status` remembers it so the PDF
    is not downloaded twice."""
    period = report_period(rep)
    base = {"symbol": rep.symbol, "report_id": rep.id, "title": rep.title, "url": report_url(rep),
            "released_at": rep.uploaded.isoformat(sep=" ", timespec="minutes") if rep.uploaded else None,
            "period": str(period) if period else None}
    if period is None:
        rep.eps_status = "skipped"
        return {**base, "status": "skipped", "eps": None, "note": "no quarter-end date in the title"}
    cf_text = text
    if text is None:
        # one download for both readers: the EPS reader keeps to the first 24 pages as before; the cash flow page can be later
        cf_text = client().document_text(rep.path, max_bytes=15_000_000, max_pages=45, page_marks=True)
        cut = cf_text.find("\n=== PAGE 25\n")
        text = re.sub(r"(?m)^=== PAGE \d+\n?", "", cf_text[:cut] if cut >= 0 else cf_text)
    from .analysis.earnings import fy_end_month
    fy_m, _ = fy_end_month(s, rep.symbol)
    spans = statement_spans(text, period, fy_m) if len(text) >= 2000 else {"spans": [], "ytd_months": None, "kind": "unknown", "words": "", "quarter": False, "ytd": False}
    res = read_quarter_eps(text, period, history(s, rep.symbol, exclude=period), ytd_only=spans["kind"] == "ytd_only")
    rep.eps_status = res["status"]
    figs = extract_figures(text, rep.title or "", spans["ytd_months"]) if len(text) >= 2000 else {"fields": {}, "column": None, "columns": {}}
    shares = implied_shares(s, rep.symbol)
    qf, fig_notes = quarter_figures(s, rep.symbol, period, figs, spans)
    ni, rev = qf["net_income"], qf["revenue"]
    eps = res["eps"]
    fit: dict[str, Any] = {"note": None}
    if eps is not None and (ni is not None or rev is not None):    # a 6- / 9-month total or Rs '000 figure is caught here
        fit = fit_figures(ni, rev, eps, shares, recent_revenue(s, rep.symbol, period), eps_checked=res["status"] == "verified")
        ni, rev = fit["net_income"], fit["revenue"]
        if fit.get("cause") == "eps_from_profit":
            eps = fit["eps"]
    elif eps is None and ni is not None and shares and res["status"] in ("no_eps", "unverified"):
        eps = round(ni / shares, 4)                               # no EPS line read, but the quarter's profit was
        fit = {"note": f"EPS worked out from the profit ({_amount(ni)} / {shares / 1e6:,.0f} m shares)", "cause": "eps_from_profit"}
        res = {**res, "status": "unverified"}
        rep.eps_status = "unverified"
    ni_basis = "eps_x_shares" if fit.get("cause") and fit.get("cause") != "eps_from_profit" else None
    if ni is None and eps is not None and shares and abs(eps) >= 0.01:
        ni, ni_basis = eps * shares, "eps_x_shares"              # the profit line couldn't be read: EPS x shares (marked ≈)
        fig_notes.append(f"net profit from EPS x shares ({_amount(ni)}): the statement's profit line couldn't be read")
    q = s.scalar(select(EarningsQuarter).where(EarningsQuarter.symbol == rep.symbol, EarningsQuarter.period_end == period))
    detail = {"basis": res.get("basis"), "evidence": res.get("evidence"), "agree": res.get("agree"), "note": res.get("note"),
              "url": base["url"], "title": rep.title, "candidates": res.get("candidates"),
              "covers": spans["kind"], "covers_words": spans["words"], "spans": spans["spans"], "columns": figs.get("columns")}
    covers = f"statement: {spans['words']}"
    corrected = None
    if eps is not None:
        if q is None or q.source == "pdf":
            q = q or EarningsQuarter(symbol=rep.symbol, period_end=period)
            q.eps, q.source, q.status, q.report_id = eps, "pdf", ("verified" if res["status"] == "verified" else "unverified"), rep.id
            q.net_income = ni if ni is not None else q.net_income
            q.revenue = rev if rev is not None else q.revenue
            q.check = (res.get("note") or ("read from the statement, confirmed by " + (f"{res['agree']} columns" if res["agree"] > 1 else "the prior-year column"))
                       if res["status"] == "verified" else res.get("note") or "no column matched known history: check against the PDF")
            q.check = "; ".join(x for x in (covers, q.check, *fig_notes) if x)
            if fit["note"]:
                q.check = f"{q.check}; {fit['note']}"
                detail.update(statement_ni=fit.get("statement_ni"), ni_note=fit["note"])
                if fit.get("cause") == "eps_from_profit":
                    detail.update(eps_basis="eps_from_profit", printed_eps=res["eps"])
            if ni_basis:
                detail.update(ni_basis=ni_basis, ni_note=detail.get("ni_note") or "; ".join(fig_notes) or None)
            q.check = q.check[:300]
            q.detail, q.updated_at = detail, datetime.utcnow()
            s.add(q)
            s.flush()
        elif q.source == "tv" and q.eps is not None and _differs(q.eps, eps):
            q.check = f"the statement reads {eps:g}; TradingView {q.eps:g}"[:300]
            q.detail = {**(q.detail or {}), "pdf_eps": eps, **detail}
        if res.get("ytd_eps") is not None and res["status"] == "verified":
            corrected = _correct_from_ytd(s, rep, period, eps, res["ytd_eps"], res["ytd_months"])
    if q is not None and q.released_at is None:
        q.released_at = rep.uploaded
        q.report_id = q.report_id or rep.id
    nav = figs["fields"].get("nav_per_share")
    if nav is not None and q is not None and q.source != "manual":
        eq = figs["fields"].get("total_equity")
        c = s.get(EarningsCompany, rep.symbol)
        sh = (c.shares if c is not None and c.shares else None) or shares
        prev = s.scalar(select(EarningsQuarter.nav_per_share).where(EarningsQuarter.symbol == rep.symbol, EarningsQuarter.period_end < period,
                                                                    EarningsQuarter.nav_per_share.is_not(None))
                        .order_by(EarningsQuarter.period_end.desc()).limit(1))
        nav, nav_note = nav_scaled(float(nav), [("equity / shares in the statement", eq / sh if eq and sh else None),
                                                ("previous quarter's NAV", prev), ("the share price", last_close(s, rep.symbol))])
        if nav_note:
            q.detail = {**(q.detail or {}), "nav_scale_note": nav_note}
        set_nav(s, q, float(nav), "pdf")                   # the book value printed in this statement: instant, before TradingView has it
    if rep.cf_status is None and cf_text:
        try:                                               # the cash flow page of the same statement (display only)
            cashflow_data.read_report(s, rep, cf_text)
        except Exception as exc:
            log.warning("cash flow page of %s not read: %s", rep.id, exc)
    s.flush()
    return {**base, "status": res["status"], "eps": (q.eps if q is not None and q.source != "pdf" else eps),
            "eps_read": res["eps"], "prior": res.get("prior"), "basis": res.get("basis"), "note": res.get("note"),
            "net_income": ni, "revenue": rev, "covers": spans["kind"], "corrected": corrected}


# ---------------------------------------------------------------- statement lists
def known_symbols(s: Session) -> set[str]:
    out = {x for (x,) in s.execute(select(ListedMeta.symbol))}
    out |= {x for (x,) in s.execute(select(EarningsCompany.symbol))}
    out |= {x for (x,) in s.execute(select(Security.symbol))}
    return out


def full_symbol(short: str | None, known: set[str]) -> str | None:
    """cse.lk's market-wide lists use the short code ('ASHO'); the app keys on 'ASHO.N0000'. Voting shares first."""
    if not short:
        return None
    short = short.strip().upper()
    if "." in short:
        return short
    hits = sorted((k for k in known if k.split(".")[0] == short), key=lambda k: (not k.endswith(".N0000"), k))
    return hits[0] if hits else f"{short}.N0000"


def statement_kind(title: str) -> str | None:
    t = title or ""
    if NOT_STATEMENT.search(t):
        return "annual" if re.search(r"annual\s+report", t, re.I) else None
    return "quarterly" if INTERIM.search(t) else None


def _cse_time(v: Any) -> datetime | None:
    if isinstance(v, (int, float)):
        return ms_to_local(v).replace(tzinfo=None)
    try:
        return datetime.strptime(str(v), "%d %b %Y %I:%M:%S %p")
    except (TypeError, ValueError):
        return None


def sync_market_reports(s: Session, rows: list[dict[str, Any]] | None = None) -> list[FinancialReport]:
    """New statements in cse.lk's market-wide list (every company), stored once. Returns the new interim statements."""
    rows = client().financial_announcements() if rows is None else rows
    known = known_symbols(s)
    new: list[FinancialReport] = []
    for r in rows:
        rid = r.get("id")
        kind = statement_kind(r.get("fileText") or "")
        if not rid or kind is None or not r.get("path") or s.get(FinancialReport, rid) is not None:
            continue
        sym = full_symbol(r.get("symbol"), known)
        if not sym:
            continue
        md = r.get("manualDate")
        rep = FinancialReport(id=rid, symbol=sym, kind=kind, title=(r.get("fileText") or kind)[:300], path=r["path"],
                              period_date=ms_to_local(md).replace(tzinfo=None) if isinstance(md, (int, float)) else None,
                              uploaded=_cse_time(r.get("authorizedDate")) or _cse_time(r.get("uploadedDate")))
        s.add(rep)
        if kind == "quarterly":
            new.append(rep)
    s.flush()
    return new


def list_reports(limit: int | None = None) -> dict[str, Any]:
    """Store each listed company's statement list once (one cse.lk request per company), so every past quarter has its
    release time. Resumable: companies already listed are skipped."""
    from . import ingest
    with SessionLocal() as s:
        todo = [c.symbol for c in s.scalars(select(EarningsCompany).where(EarningsCompany.reports_listed.is_(False))
                                            .order_by(EarningsCompany.symbol))]
    done, failed = 0, {}
    for sym in todo[:limit] if limit else todo:
        try:
            with SessionLocal.begin() as s:
                ingest.sync_reports(s, sym)
                c = s.get(EarningsCompany, sym)
                if c is not None:
                    c.reports_listed = True
            done += 1
        except Exception as exc:                  # a delisted code, a timeout: try again next time
            failed[sym] = str(exc)[:120]
    return {"listed": done, "left": max(0, len(todo) - done), "failed": failed}


def link_release_dates(s: Session) -> int:
    """Give every stored quarter the time its statement went up (the earliest interim statement for that quarter)."""
    first: dict[tuple[str, date], tuple[datetime, int]] = {}
    for rep in s.scalars(select(FinancialReport).where(FinancialReport.kind == "quarterly", FinancialReport.uploaded.is_not(None))):
        p = report_period(rep)
        if p is None:
            continue
        k = (rep.symbol, p)
        if k not in first or rep.uploaded < first[k][0]:
            first[k] = (rep.uploaded, rep.id)
    n = 0
    for q in s.scalars(select(EarningsQuarter).where(EarningsQuarter.released_at.is_(None))):
        hit = first.get((q.symbol, q.period_end))
        if hit:
            q.released_at, q.report_id = hit[0], q.report_id or hit[1]
            n += 1
    return n


# ---------------------------------------------------------------- prices
def record_closes(s: Session, rows: list[dict[str, Any]] | None = None) -> int:
    """Today's close for every listed security (cse.lk trade summary)."""
    from .cse_client import ms_to_date
    rows = client().trade_summary() if rows is None else rows
    n = 0
    for r in rows:
        sym, px = r.get("symbol"), r.get("closingPrice") or r.get("price")
        if not sym or not px or not r.get("lastTradedTime"):
            continue
        d = ms_to_date(r["lastTradedTime"])
        row = s.scalar(select(MarketClose).where(MarketClose.symbol == sym, MarketClose.date == d)) or MarketClose(symbol=sym, date=d)
        row.close, row.volume, row.turnover = float(px), float(r.get("sharevolume") or 0), r.get("turnover")
        row.open, row.source = r.get("open") or None, "cse"
        # the trade summary's "crossing" fields are the day's totals INCLUDING crossings; sharevolume / tradevolume
        # leave them out (checked 24 Nov 2026: equal for 283 of 284 stocks; WLTH 4,253,957 vs 2,253,957 = one 2 mn crossing)
        cv, ct = r.get("crossingVolume"), r.get("crossingTradeVol")
        row.crossing_volume = max(0.0, float(cv) - float(r.get("sharevolume") or 0)) if cv is not None else None
        row.crossing_trades = max(0, int(ct) - int(r.get("tradevolume") or 0)) if ct is not None else None
        s.add(row)
        n += 1
    return n


HIST_KEY = "earnings_prices_at"


def store_bars(s: Session, symbol: str, bars: list[dict[str, Any]]) -> int:
    """TradingView daily bars (adjusted) for one stock; a day already stored from the trade summary is replaced, so the
    whole series is on one (adjusted) basis up to TradingView's last bar."""
    have = {r.date: r for r in s.scalars(select(MarketClose).where(MarketClose.symbol == symbol))}
    n = 0
    for b in bars:
        d = b["ts"].date()
        row = have.get(d) or MarketClose(symbol=symbol, date=d)
        row.open, row.close, row.volume, row.source = b.get("open"), float(b["close"]), float(b.get("volume") or 0), "tv"
        s.add(row)
        n += 1
    return n


def price_history(limit: int | None = None, bars: int = 3000) -> dict[str, Any]:
    """Daily history for every listed stock (TradingView, back to ~2012), once per company; resumable. About 3 s each,
    so the first run takes ~15 minutes in the background. Afterwards the daily trade summary keeps it current."""
    from .tv_client import fetch_bars
    with SessionLocal() as s:
        p = s.get(Preference, HIST_KEY)
        done = set((p.value or []) if p else [])
        todo = sorted(c.symbol for c in s.scalars(select(EarningsCompany)) if c.symbol not in done and c.tv_latest is not None)
    got, failed = 0, {}
    for sym in todo[:limit] if limit else todo:
        try:
            b = fetch_bars(sym, "1D", bars)
            with SessionLocal.begin() as s:
                if b:
                    store_bars(s, sym, b)
                p = s.get(Preference, HIST_KEY) or Preference(key=HIST_KEY, value=[])
                p.value = sorted(set(p.value or []) | {sym})
                s.add(p)
            got += 1
        except Exception as exc:
            failed[sym] = str(exc)[:120]
    return {"fetched": got, "left": max(0, len(todo) - got), "failed": failed}


def closes(s: Session, symbol: str):
    """Daily closes (pandas Series by date): TradingView's adjusted history, then the trade summary's closes after it.
    A tracked stock's own adjusted prices (prices_daily) are used when the market-wide table has nothing."""
    import pandas as pd
    rows = s.execute(select(MarketClose.date, MarketClose.close, MarketClose.volume, MarketClose.open, MarketClose.source)
                     .where(MarketClose.symbol == symbol).order_by(MarketClose.date)).all()
    if not rows:
        from .db import PriceDaily
        rows = [(d, c, v, o, "own") for d, c, v, o in s.execute(select(PriceDaily.date, PriceDaily.close, PriceDaily.volume, PriceDaily.open)
                                                                   .where(PriceDaily.symbol == symbol).order_by(PriceDaily.date)).all()]
    if not rows:
        return pd.DataFrame(columns=["close", "volume", "open"])
    df = pd.DataFrame(rows, columns=["date", "close", "volume", "open", "source"]).set_index("date")
    df.index = pd.to_datetime(df.index)
    # a split after TradingView's last bar would show as a jump in the raw trade-summary closes: rare, and the next
    # TradingView top-up re-bases those days
    return df[["close", "volume", "open"]]


# ---------------------------------------------------------------- orchestration
def catch_up(prices: bool = True) -> dict[str, Any]:
    """Startup / evening: refresh the history if stale, store the market-wide statement list, read new statements,
    then (slow, resumable) each company's full statement list and the release times."""
    out: dict[str, Any] = {}
    try:
        out["tv"] = tv_top_up()
    except Exception as exc:
        log.warning("TradingView earnings history failed: %s", exc)
        out["tv_error"] = str(exc)[:200]
    try:                                       # once: statement profits that don't fit their EPS (6- / 9-month totals, Rs '000)
        out["figures_repair"] = len(repair_quarter_figures().get("fixed", []))
    except Exception as exc:
        log.warning("quarter figure repair failed: %s", exc)
    out["read"] = read_new()
    out["lists"] = list_reports()
    out["read"] += read_new()                  # recent statements the per-company lists added
    try:                                       # older statements for quarters TradingView hasn't got (LWL, 14 Dec 2026)
        out["gaps"] = fill_gaps()
    except Exception as exc:
        log.warning("statement gaps not filled: %s", exc)
    with SessionLocal.begin() as s:
        out["release_dates"] = link_release_dates(s)
    try:
        out["nav"] = backfill_nav()            # once: the printed NAV of statements TradingView has not caught up with
    except Exception as exc:
        log.warning("NAV backfill failed: %s", exc)
    if prices:
        out["prices"] = price_history()        # slow the first time (~15 min), then nothing to do
    return out


# ---------------------------------------------------------------- quarters nobody filled (14 Dec 2026)
# The reader used to open only statements posted in the last two weeks; older quarters were left to TradingView. When
# TradingView lacks a company's recent quarters (LWL: Mar and Jun 2026 empty there), they stayed empty for good, and the
# EPS card and P/E showed nothing. Now any listed statement for one of the last 8 quarters that has no EPS, or one that
# was read but couldn't be confirmed, is read (again, once per reader version), oldest first so each anchors the next.
GAP_KEY = "statement_gap_reads"
READER_VERSION = 2
GAP_QUARTERS = 8


def recent_quarter_ends(today: date | None = None, n: int = GAP_QUARTERS) -> list[date]:
    from .analysis.eps_reader import month_end
    today = today or date.today()
    m = (today.month - 1) // 3 * 3                              # the last quarter end on or before today
    last = month_end(today.year, m) if m else month_end(today.year - 1, 12)
    return [q_back(last, j) for j in range(n)]


GAP_TRIES = 3                                                    # a statement that won't download is given up after 3 runs


def _gap_state(s: Session) -> dict[str, Any]:
    p = s.get(Preference, GAP_KEY)
    v = p.value if p is not None and isinstance(p.value, dict) else {}
    return v if v.get("v") == READER_VERSION else {"v": READER_VERSION, "ids": [], "failed": {}}


def _gap_done(s: Session) -> set[int]:
    v = _gap_state(s)
    return set(v.get("ids") or []) | {int(k) for k, n in (v.get("failed") or {}).items() if n >= GAP_TRIES}


def _gap_mark(s: Session, rid: int, ok: bool) -> None:
    v = _gap_state(s)
    ids, failed = set(v.get("ids") or []), dict(v.get("failed") or {})
    if ok:
        ids.add(rid)
        failed.pop(str(rid), None)
    else:
        failed[str(rid)] = failed.get(str(rid), 0) + 1
    p = s.get(Preference, GAP_KEY) or Preference(key=GAP_KEY, value=None)
    p.value = {"v": READER_VERSION, "ids": sorted(ids), "failed": failed}
    s.add(p)


def gap_reports(s: Session, symbols: list[str] | None = None, today: date | None = None) -> list[int]:
    """Statements to read for quarters still missing (or unconfirmed), oldest quarter first."""
    ends = set(recent_quarter_ends(today))
    done = _gap_done(s)
    stmt = select(FinancialReport).where(FinancialReport.kind == "quarterly")
    if symbols:
        stmt = stmt.where(FinancialReport.symbol.in_(symbols))
    best: dict[tuple[str, date], FinancialReport] = {}
    for rep in s.scalars(stmt):
        per = report_period(rep)
        if per not in ends or rep.eps_status in ("unreadable", "skipped") or rep.id in done:
            continue
        k = (rep.symbol, per)
        if k not in best or (rep.uploaded or datetime.min) > (best[k].uploaded or datetime.min):   # an amended statement wins
            best[k] = rep
    if not best:
        return []
    have = {(q.symbol, q.period_end): q for q in s.scalars(select(EarningsQuarter).where(
        EarningsQuarter.symbol.in_({k[0] for k in best}), EarningsQuarter.period_end.in_(ends)))}
    todo = []
    for (sym, per), rep in best.items():
        q = have.get((sym, per))
        if q is None or q.eps is None or (q.source == "pdf" and q.status != "verified"):
            todo.append((per, sym, rep.id))
    return [rid for _, _, rid in sorted(todo)]


def fill_gaps(symbols: list[str] | None = None, max_reads: int = 40, today: date | None = None) -> dict[str, Any]:
    """Read the statements behind missing or unconfirmed recent quarters (see above). Resumable: capped per run."""
    with SessionLocal() as s:
        todo = gap_reports(s, symbols, today)
    out: dict[str, Any] = {"read": [], "left": max(0, len(todo) - max_reads)}
    for rid in todo[:max_reads]:
        try:
            with SessionLocal.begin() as s:
                rep = s.get(FinancialReport, rid)
                r = read_report(s, rep)
                out["read"].append({k: r.get(k) for k in ("symbol", "period", "status", "eps", "covers", "corrected")})
                _gap_mark(s, rid, True)
        except Exception as exc:                          # one bad download must not stop the rest
            log.warning("gap statement %s not read: %s", rid, exc)
            out["read"].append({"report_id": rid, "status": "error", "note": str(exc)[:120]})
            with SessionLocal.begin() as s:
                _gap_mark(s, rid, False)
    if out["read"]:
        log.info("statement gaps: read %d, %d left", len(out["read"]), out["left"])
    return out


def read_new(rows: list[dict[str, Any]] | None = None, max_reads: int = 150) -> list[dict[str, Any]]:
    """Store new statements from the market-wide list and read each one's EPS (newest first, statements of the last two
    weeks). Returns one result per statement."""
    with SessionLocal.begin() as s:
        new = [r.id for r in sync_market_reports(s, rows)]
        pending = [r.id for r in s.scalars(select(FinancialReport).where(FinancialReport.kind == "quarterly",
                                                                            FinancialReport.eps_status.is_(None),
                                                                            FinancialReport.uploaded >= datetime.now() - timedelta(days=14))
                                           .order_by(FinancialReport.uploaded.desc()))]
    results = []
    for rid in list(dict.fromkeys(new + pending))[:max_reads]:
        try:
            with SessionLocal.begin() as s:
                rep = s.get(FinancialReport, rid)
                results.append({**read_report(s, rep), "new": rid in new})
        except Exception as exc:
            log.warning("reading statement %s failed: %s", rid, exc)
            results.append({"report_id": rid, "status": "error", "note": str(exc)[:200], "new": rid in new})
    return results
