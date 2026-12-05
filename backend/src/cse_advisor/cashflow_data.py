"""Cash flows for every listed company: TradingView for the whole market, the statement's own cash flow page for each new
interim statement (analysis/cashflow_parser.py). Display only (the fundamental score and BUY/HOLD do not use them until a
study shows they help and the user approves).

What each source gives (checked 29 Nov 2026 on 295 CSE securities):
- TradingView: the latest quarter's, latest financial year's and last-12-months' operating / investing / financing cash
  flow and capex for ~274 companies (no history of those three), plus up to 32 quarters and 20 years of free cash flow,
  and 20 years of revenue, profit, EPS, EBITDA, debt, assets and dividend per share (`annual_figures`).
- The statement: the year to date as printed, Group column first, with the same period a year earlier. A quarter is this
  year-to-date minus the last; a statement whose three flows add up to its printed change in cash is `verified`.
The statement's printed figures win; TradingView's are kept beside them. They often differ after a restatement or a
reclassification between operating and investing (HAYL reprinted its March 2026 operating cash flow as -17.1 bn against
-10.5 bn in its March interim), so a difference is a note, not an error.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .analysis.cashflow_parser import extract_cashflow
from .analysis.eps_reader import month_end, q_back
from .db import AnnualFigure, BankFigure, CashFlow, EarningsCompany, FinancialReport, SessionLocal

log = logging.getLogger(__name__)

TV_CF_COLS = [
    "cash_f_operating_activities_fq", "cash_f_investing_activities_fq", "cash_f_financing_activities_fq", "capital_expenditures_fq",
    "free_cash_flow_fq",
    "cash_f_operating_activities_fy", "cash_f_investing_activities_fy", "cash_f_financing_activities_fy", "capital_expenditures_fy",
    "free_cash_flow_fy",
    "cash_f_investing_activities_ttm", "cash_f_financing_activities_ttm", "capital_expenditures_ttm", "free_cash_flow_ttm",
    "free_cash_flow_fq_h", "free_cash_flow_fy_h",
    "total_debt_fq", "cash_n_short_term_invest_fq", "net_debt_fq", "total_equity_fq", "oper_income_ttm", "ebitda_ttm",
    "effective_interest_rate_on_debt_fy", "beta_1_year", "beta_5_year", "dividend_payout_ratio_ttm", "return_on_equity_fy",
    "fiscal_period_end_fy", "fiscal_period_fy", "enterprise_value_current",
    "total_revenue_fy_h", "net_income_fy_h", "earnings_per_share_diluted_fy_h", "gross_profit_fy_h", "ebitda_fy_h",
    "total_debt_fy_h", "total_assets_fy_h", "dps_common_stock_prim_issue_fy_h",
]
FIN_KEYS = {"total_debt": "total_debt_fq", "cash": "cash_n_short_term_invest_fq", "net_debt": "net_debt_fq", "total_equity": "total_equity_fq",
            "oper_income_ttm": "oper_income_ttm", "ebitda_ttm": "ebitda_ttm", "interest_rate": "effective_interest_rate_on_debt_fy",
            "beta_1y": "beta_1_year", "beta_5y": "beta_5_year", "payout_ttm": "dividend_payout_ratio_ttm", "roe_fy": "return_on_equity_fy",
            "fy": "fiscal_period_fy", "enterprise_value": "enterprise_value_current"}
ANNUAL = {"revenue": "total_revenue_fy_h", "net_income": "net_income_fy_h", "eps": "earnings_per_share_diluted_fy_h",
          "gross_profit": "gross_profit_fy_h", "ebitda": "ebitda_fy_h", "fcf": "free_cash_flow_fy_h", "total_debt": "total_debt_fy_h",
          "total_assets": "total_assets_fy_h", "dps": "dps_common_stock_prim_issue_fy_h"}
FLOWS = ("cfo", "cfi", "cff", "capex", "fcf", "dividends_paid", "net_change", "borrowing_raised")
BALANCES = ("cash_end",)          # a balance at the period end: kept as printed, never added or subtracted
CF_REV = 2                        # reader version (2 Dec 2026: restated comparatives, loans / deposits, borrowing raised, cash at
                                  # end, the Group column on pages that don't name their columns, full-rupee statements)
AGREE, DIFFER = 0.05, 0.15       # statement vs TradingView: within 5% agrees; beyond 15% the difference is noted


def _ts(x: Any) -> date | None:
    try:
        return datetime.fromtimestamp(float(x), tz=timezone.utc).date() if x else None
    except (TypeError, ValueError, OSError):
        return None


def _f(x: Any) -> float | None:
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def years_back(d: date, n: int) -> date:
    return month_end(d.year - n, d.month)


def fy_month(s: Session, symbol: str, default: int = 3) -> int:
    """The month the company's financial year ends (TradingView's last financial year), March if unknown."""
    c = s.get(EarningsCompany, symbol)
    fy = (c.tv_fin or {}).get("fy_end") if c is not None else None
    try:
        return date.fromisoformat(fy).month if fy else default
    except ValueError:
        return default


def months_into(period_end: date, fy_end_month: int) -> int:
    """How many months of the financial year a statement to `period_end` covers (3, 6, 9 or 12)."""
    return (period_end.month - fy_end_month) % 12 or 12


# ---------------------------------------------------------------- rows
def _row(s: Session, symbol: str, period_end: date, ptype: str, have: dict | None = None) -> CashFlow | None:
    key = (symbol, period_end, ptype)
    if have is not None:
        return have.get(key)
    return s.scalar(select(CashFlow).where(CashFlow.symbol == symbol, CashFlow.period_end == period_end, CashFlow.period_type == ptype))


def _rel(a: float | None, b: float | None) -> float | None:
    if a is None or b is None:
        return None
    m = max(abs(a), abs(b))
    return 0.0 if m == 0 else abs(a - b) / m


def _compare(row: CashFlow) -> None:
    """Set the status and note of a statement row from its own check and TradingView's figures (kept in detail['tv'])."""
    d = dict(row.detail or {})
    tv = d.get("tv") or {}
    diffs = {k: _rel(getattr(row, k), tv.get(k)) for k in ("cfo", "cfi", "cff") if tv.get(k) is not None and getattr(row, k) is not None}
    adds_up = d.get("sum_ok")
    notes = []
    if adds_up:
        notes.append("the three flows add up to the statement's change in cash ✓")
    if diffs:
        worst = max(diffs.values())
        if worst <= AGREE:
            notes.append("matches TradingView ✓")
        elif worst > DIFFER:
            k = max(diffs, key=diffs.get)
            notes.append(f"TradingView shows {k.upper()} {tv[k] / 1e6:,.1f} mn against {getattr(row, k) / 1e6:,.1f} mn printed "
                         "(a restatement or reclassification; the printed figure is used)")
    row.status = "verified" if adds_up or (diffs and max(diffs.values()) <= AGREE) else ("mismatch" if diffs and max(diffs.values()) > DIFFER else "unverified")
    row.check = "; ".join(notes)[:300] or row.check
    row.detail = d


def _report_age(s: Session, rid: int | None) -> tuple[datetime, int]:
    """Sort key for 'which statement is newer': its upload time, then its CSE id (ids grow over time)."""
    if rid is None:
        return datetime(1900, 1, 1), 0
    r = s.get(FinancialReport, rid)
    return ((r.uploaded if r is not None and r.uploaded else datetime(1900, 1, 1)), rid)


def _same(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= max(1.0, 0.0005 * max(abs(a), abs(b)))


def _put(s: Session, symbol: str, period_end: date, ptype: str, vals: dict[str, float | None], source: str, *, months: int | None,
         have: dict | None = None, detail: dict[str, Any] | None = None, entity: str | None = None, report_id: int | None = None,
         replace: bool = True) -> CashFlow:
    """Write a statement-side row (pdf / derived / manual). TradingView's values already on the row move into detail['tv'].

    Restatements (2 Dec 2026): a figure printed by a newer statement wins, whether it is that period's own column or a
    later statement's comparative column ("as restated"); the figure it replaces is kept in detail['restated']. An older
    statement never overwrites a newer one's figure (a re-read can come in any order). `replace=False` (the derived rows'
    callers) keeps the old behaviour of not touching a printed row."""
    row = _row(s, symbol, period_end, ptype, have)
    now = datetime.utcnow()
    restated = None
    if row is None:
        row = CashFlow(symbol=symbol, period_end=period_end, period_type=ptype, source=source, detail={})
        s.add(row)
        if have is not None:
            have[(symbol, period_end, ptype)] = row
    elif row.source == "manual" and source != "manual":
        return row
    elif row.source in ("pdf", "derived") and not replace:
        return row
    elif row.source == "pdf" and source == "pdf" and report_id is not None and row.report_id is not None and row.report_id != report_id:
        if _report_age(s, report_id) < _report_age(s, row.report_id):
            return row                                       # an older statement: the newer figure stays
        if all(_same(getattr(row, k), vals.get(k)) for k in ("cfo", "cfi", "cff")):
            return row                                       # the same figures reprinted: keep the original source
        restated = {"was": {k: getattr(row, k) for k in ("cfo", "cfi", "cff", "capex", "dividends_paid") if getattr(row, k) is not None},
                    "was_report": row.report_id, "in_report": report_id}
    d = dict(row.detail or {})
    if row.source == "tv":                                   # TradingView's figures stay, beside the printed ones
        d["tv"] = {k: getattr(row, k) for k in FLOWS if getattr(row, k) is not None} | d.get("tv", {})
    for k in FLOWS:
        setattr(row, k, vals.get(k))
    for k in BALANCES:
        if k in vals:
            setattr(row, k, vals.get(k))
    if row.fcf is None and row.cfo is not None and row.capex is not None:
        row.fcf = row.cfo + row.capex
    row.source, row.months, row.entity, row.report_id, row.updated_at = source, months, entity, report_id, now
    row.detail = d | (detail or {})
    if restated:
        rep = s.get(FinancialReport, restated["in_report"])
        restated["on"] = str(rep.uploaded.date()) if rep is not None and rep.uploaded else None
        row.detail = {**row.detail, "restated": restated}
    _compare(row)
    if (row.detail or {}).get("restated"):
        was = row.detail["restated"]["was"].get("cfo")
        note = f"restated in a later statement (operating was {was / 1e6:,.1f} mn)" if was is not None else "restated in a later statement"
        row.check = (note + "; " + (row.check or "")).strip("; ")[:300]
    return row


def _put_tv(s: Session, symbol: str, period_end: date, ptype: str, vals: dict[str, float | None], months: int | None,
            have: dict | None = None) -> CashFlow | None:
    """TradingView's figures: the row's values when nothing printed is there, else a note beside the printed ones."""
    vals = {k: v for k, v in vals.items() if v is not None}
    if not vals:
        return None
    row = _row(s, symbol, period_end, ptype, have)
    now = datetime.utcnow()
    if row is None:
        row = CashFlow(symbol=symbol, period_end=period_end, period_type=ptype, source="tv", status="unverified", months=months, detail={})
        s.add(row)
        if have is not None:
            have[(symbol, period_end, ptype)] = row
    if row.source == "tv":
        for k, v in vals.items():
            setattr(row, k, v)
        if row.fcf is None and row.cfo is not None and row.capex is not None:
            row.fcf = row.cfo + row.capex
        row.status, row.check, row.updated_at = "unverified", "TradingView", now
        row.months = row.months or months
        return row
    d = dict(row.detail or {})
    d["tv"] = (d.get("tv") or {}) | vals
    row.detail = d
    if row.source != "manual":
        _compare(row)
    return row


# ---------------------------------------------------------------- TradingView (whole market, one request: earnings_data.refresh_tv)
def store_tv(s: Session, r: dict[str, Any], symbol: str, q_end: date | None, have: dict | None = None,
             annual_have: dict | None = None) -> dict[str, int]:
    """One TradingView scanner row: the company's balance-sheet figures, its latest quarter / year / TTM cash flows, its
    free-cash-flow history and its yearly history."""
    out = {"cash_rows": 0, "years": 0}
    c = s.get(EarningsCompany, symbol)
    fy_end = _ts(r.get("fiscal_period_end_fy"))
    if c is not None:
        fin = {k: _f(r.get(v)) for k, v in FIN_KEYS.items()}
        fin = {k: v for k, v in fin.items() if v is not None}
        if fy_end:
            fin["fy_end"] = fy_end.isoformat()
        if fin:
            c.tv_fin = fin
    fym = fy_end.month if fy_end else 3
    if q_end is not None:
        q = {"cfo": _f(r.get("cash_f_operating_activities_fq")), "cfi": _f(r.get("cash_f_investing_activities_fq")),
             "cff": _f(r.get("cash_f_financing_activities_fq")), "capex": _f(r.get("capital_expenditures_fq")), "fcf": _f(r.get("free_cash_flow_fq"))}
        if _put_tv(s, symbol, q_end, "Q", q, 3, have):
            out["cash_rows"] += 1
        t = {"cfo": _f(r.get("cash_f_operating_activities_ttm")), "cfi": _f(r.get("cash_f_investing_activities_ttm")),
             "cff": _f(r.get("cash_f_financing_activities_ttm")), "capex": _f(r.get("capital_expenditures_ttm")), "fcf": _f(r.get("free_cash_flow_ttm"))}
        if _put_tv(s, symbol, q_end, "TTM", t, 12, have):
            out["cash_rows"] += 1
        for i, v in enumerate((r.get("free_cash_flow_fq_h") or [])[1:32], start=1):
            if v is not None and _put_tv(s, symbol, q_back(q_end, i), "Q", {"fcf": _f(v)}, 3, have):
                out["cash_rows"] += 1
    if fy_end is not None:
        y = {"cfo": _f(r.get("cash_f_operating_activities_fy")), "cfi": _f(r.get("cash_f_investing_activities_fy")),
             "cff": _f(r.get("cash_f_financing_activities_fy")), "capex": _f(r.get("capital_expenditures_fy")), "fcf": _f(r.get("free_cash_flow_fy"))}
        if _put_tv(s, symbol, fy_end, "FY", y, 12, have):
            out["cash_rows"] += 1
        hist = {k: (r.get(col) or []) for k, col in ANNUAL.items()}
        n = max((len(v) for v in hist.values()), default=0)
        now = datetime.utcnow()
        for i in range(min(n, 20)):
            vals = {k: _f(v[i]) if i < len(v) else None for k, v in hist.items()}
            if all(v is None for v in vals.values()):
                continue
            end = years_back(fy_end, i)
            key = (symbol, end)
            a = annual_have.get(key) if annual_have is not None else s.scalar(select(AnnualFigure).where(AnnualFigure.symbol == symbol, AnnualFigure.fy_end == end))
            if a is None:
                a = AnnualFigure(symbol=symbol, fy_end=end)
                s.add(a)
                if annual_have is not None:
                    annual_have[key] = a
            if a.source == "manual":
                continue
            for k, v in vals.items():
                setattr(a, k, v)
            a.source, a.updated_at = "tv", now
            out["years"] += 1
    _ = fym
    return out


def store_tv_all(s: Session, rows: list[dict[str, Any]], q_ends: dict[str, date]) -> dict[str, int]:
    have = {(c.symbol, c.period_end, c.period_type): c for c in s.scalars(select(CashFlow))}
    annual = {(a.symbol, a.fy_end): a for a in s.scalars(select(AnnualFigure))}
    out = {"companies": 0, "cash_rows": 0, "years": 0}
    for r in rows:
        sym = r.get("name")
        if not sym:
            continue
        got = store_tv(s, r, sym, q_ends.get(sym), have, annual)
        out["companies"] += 1
        out["cash_rows"] += got["cash_rows"]
        out["years"] += got["years"]
    return out


# ---------------------------------------------------------------- statements
def _derive_quarter(s: Session, symbol: str, p: date, fym: int) -> CashFlow | None:
    """One quarter from two year-to-date statements: YTD(p) - YTD(previous quarter-end), or YTD(p) for the first quarter."""
    m = months_into(p, fym)
    cur = _row(s, symbol, p, "YTD")
    if cur is None or cur.source not in ("pdf", "manual"):
        return None
    if m == 3:
        vals = {k: getattr(cur, k) for k in FLOWS}
        detail = {"sum_ok": (cur.detail or {}).get("sum_ok"), "from": [str(p)]}
    else:
        prev = _row(s, symbol, q_back(p, 1), "YTD")
        if prev is None or prev.months != m - 3:
            return None
        vals = {k: (getattr(cur, k) - getattr(prev, k)) if getattr(cur, k) is not None and getattr(prev, k) is not None else None for k in FLOWS}
        if vals.get("capex") is None and cur.capex is not None and prev.capex is None:
            vals["capex"] = None
        ok = (cur.detail or {}).get("sum_ok"), (prev.detail or {}).get("sum_ok")
        detail = {"sum_ok": bool(ok[0] and ok[1]), "from": [str(p), str(q_back(p, 1))]}
        if bool((cur.detail or {}).get("restated")) != bool((prev.detail or {}).get("restated")):
            detail["mixed_basis"] = True                     # one year to date restated, the other as first printed
    vals["cash_end"] = cur.cash_end
    row = _put(s, symbol, p, "Q", vals, "derived", months=3, detail=detail, entity=cur.entity, report_id=cur.report_id)
    row.check = ("this year to date less the last one; " + (row.check or "")).strip("; ")[:300]
    return row


def store_statement(s: Session, symbol: str, res: dict[str, Any], period_end: date, report_id: int | None = None) -> list[CashFlow]:
    """Store one statement's cash flows: the year to date (and the full year when it is the last quarter), the same period a
    year earlier from the comparative column (only where nothing is stored yet), and the quarters they give."""
    if not res.get("found"):
        return []
    fym = fy_month(s, symbol)
    m = months_into(period_end, fym)
    if res.get("months") and res["months"] != m:
        log.info("%s %s: the statement header says %s months, the financial year gives %s", symbol, period_end, res["months"], m)
    ent = res.get("entity")
    out = []
    det = {"sum_ok": res.get("sum_ok"), "evidence": res.get("evidence"), "unit": res.get("unit"), "note": res.get("note")}
    out.append(_put(s, symbol, period_end, "YTD", res["current"], "pdf", months=m, detail=det, entity=ent, report_id=report_id))
    if m == 12:
        out.append(_put(s, symbol, period_end, "FY", res["current"], "pdf", months=12, detail=det, entity=ent, report_id=report_id))
    py = years_back(period_end, 1)
    if res.get("prior") and any(v is not None for v in res["prior"].values()):
        pdet = {"sum_ok": res.get("prior_sum_ok"), "from_report": report_id, "note": "from the comparative column of a later statement"}
        out.append(_put(s, symbol, py, "YTD", res["prior"], "pdf", months=m, detail=pdet, entity=ent, report_id=report_id))
        if m == 12:
            out.append(_put(s, symbol, py, "FY", res["prior"], "pdf", months=12, detail=pdet, entity=ent, report_id=report_id))
    s.flush()
    for p in (period_end, q_back(period_end, -1), py, q_back(py, -1)):
        q = _derive_quarter(s, symbol, p, fym)
        if q is not None:
            out.append(q)
    s.flush()
    return out


def read_report(s: Session, rep: FinancialReport, text: str | None = None) -> dict[str, Any]:
    """Read one interim statement's cash flow page. `rep.cf_status` remembers the result so the PDF is read once."""
    from .cse_client import client
    from .earnings_data import report_period
    period = report_period(rep)
    if period is None:
        rep.cf_status = "skipped"
        return {"status": "skipped"}
    if text is None:
        text = client().document_text(rep.path, max_bytes=15_000_000, max_pages=45, page_marks=True)
    if not text or len(text) < 1500:
        rep.cf_status = "unreadable"
        return {"status": "unreadable"}
    rep.cf_rev = CF_REV
    bank = store_bank(s, rep.symbol, text, period, rep.id) if is_lender(s, rep.symbol) else None
    res = extract_cashflow(text, rep.title or "")
    if not res["found"]:
        rep.cf_status = "none"
        return {"status": "none", "note": res.get("note"), "bank": bank}
    rows = store_statement(s, rep.symbol, res, period, rep.id)
    rep.cf_status = "verified" if res.get("sum_ok") else "unverified"
    return {"status": rep.cf_status, "period": str(period), "rows": len(rows), "entity": res.get("entity"),
            "cfo": res["current"].get("cfo"), "note": res.get("note"), "bank": bank}


# ---------------------------------------------------------------- banks and finance companies: loans and deposits
def is_lender(s: Session, symbol: str) -> bool:
    from .analysis.cashflow import profile_of
    from .db import ListedMeta
    meta = s.get(ListedMeta, symbol)
    return profile_of(meta.industry if meta else None, meta.sector if meta else None, symbol) == "lender"


def prior_fy_end(period_end: date, fym: int) -> date:
    """The last financial year-end before `period_end` (a year earlier when `period_end` is itself a year-end)."""
    y = period_end.year if period_end.month > fym else period_end.year - 1
    return month_end(y, fym)


def _put_bank(s: Session, symbol: str, d: date, vals: dict[str, float], source: str, report_id: int | None, entity: str | None,
              detail: dict[str, Any]) -> BankFigure | None:
    row = s.scalar(select(BankFigure).where(BankFigure.symbol == symbol, BankFigure.period_end == d))
    if row is not None and row.source == "manual":
        return row
    if row is not None and row.report_id is not None and report_id is not None and _report_age(s, report_id) < _report_age(s, row.report_id):
        return row                                           # a newer statement's figure stays
    if row is None:
        row = BankFigure(symbol=symbol, period_end=d)
        s.add(row)
    elif row.loans is not None and not (_same(row.loans, vals.get("loans")) and _same(row.deposits, vals.get("deposits"))) and row.report_id != report_id:
        detail = {**detail, "restated": {"was": {"loans": row.loans, "deposits": row.deposits}, "was_report": row.report_id}}
    row.loans, row.deposits, row.entity, row.source, row.report_id = vals.get("loans"), vals.get("deposits"), entity, source, report_id
    row.detail, row.updated_at = detail, datetime.utcnow()
    return row


def store_bank(s: Session, symbol: str, text: str, period_end: date, report_id: int | None) -> dict[str, Any]:
    """Loans and deposits from the statement of financial position: this quarter-end, and the last financial year-end
    when the header names it."""
    from .analysis.bank_parser import extract_bank_position
    pfy = prior_fy_end(period_end, fy_month(s, symbol))
    try:
        res = extract_bank_position(text, period_end, pfy)
    except Exception as exc:  # noqa: BLE001 - one odd layout must not stop the cash flow read
        log.warning("bank figures for %s %s: %s", symbol, period_end, exc)
        return {"found": False, "note": str(exc)[:120]}
    if not res["found"]:
        return {"found": False, "note": res.get("note")}
    det = {"evidence": res.get("evidence"), "unit": res.get("unit"), "note": res.get("note")}
    _put_bank(s, symbol, period_end, res["current"], "pdf", report_id, res.get("entity"), det)
    if res.get("prior"):
        _put_bank(s, symbol, pfy, res["prior"], "pdf_prior", report_id, res.get("entity"), det | {"from_report": report_id})
    s.flush()
    return {"found": True, "loans": res["current"].get("loans"), "deposits": res["current"].get("deposits"), "prior": bool(res.get("prior"))}


def pick_reports(s: Session, symbol: str, n_recent: int = 6, n_years: int = 3, re_read: bool = False) -> list[FinancialReport]:
    """Which statements give the most: the newest quarter-ends, plus the last quarter of each recent financial year
    (12 months of cash flow, and the year before from its comparative column). The '(Extractable Version)' when CSE
    has two; ones already read are left out, unless `re_read` and they were read by an older version of the reader
    (once, for restated comparatives, loans / deposits and borrowings). Newest first."""
    from .earnings_data import report_period
    fym = fy_month(s, symbol)
    by: dict[date, list[FinancialReport]] = {}
    for r in s.scalars(select(FinancialReport).where(FinancialReport.symbol == symbol, FinancialReport.kind == "quarterly")):
        p = report_period(r)
        if p is not None and p <= date.today():
            by.setdefault(p, []).append(r)
    periods = sorted(by, reverse=True)
    want = periods[:n_recent] + [p for p in periods if p.month == fym][:n_years]
    out = []
    for p in dict.fromkeys(want):
        rs = sorted(by[p], key=lambda r: ("extractable" not in (r.title or "").lower(), -(r.uploaded or datetime(2000, 1, 1)).timestamp()))
        done = [r for r in rs if r.cf_status is not None]
        if not done:
            out.append(rs[0])
        elif re_read and not any((r.cf_rev or 1) >= CF_REV for r in done):
            old = [r for r in done if r.cf_status in ("verified", "unverified")]
            if old:
                out.append(old[0])
    return out


def _deep(s: Session) -> set[str]:
    """Stocks that get the longer history (12 quarters, 5 year-ends) and the one-off re-read: every account's watchlist
    and holdings."""
    from .ingest import watchlist_symbols
    try:
        return set(watchlist_symbols(s))
    except Exception:  # noqa: BLE001 - no accounts table yet (tests)
        return set()


def backfill(symbols: list[str] | None = None, max_reads: int = 60) -> dict[str, Any]:
    """Resumable: read the cash flow pages of each company's recent statements (tracked stocks first when `symbols` is
    None). One PDF at a time; each is marked read."""
    from .db import Security
    from .cse_client import client
    out: dict[str, Any] = {"read": 0, "verified": 0, "companies": 0}
    with SessionLocal() as s:
        if symbols is None:
            tracked = [x for (x,) in s.execute(select(Security.symbol))]
            others = [x for (x,) in s.execute(select(EarningsCompany.symbol)) if x not in set(tracked)]
            symbols = tracked + others
        deep = _deep(s)
        todo = []
        for sym in symbols:
            mine = sym in deep
            # every statement read by an older reader is read once more (restatements, loans / deposits, and the Group
            # column on pages that don't name their columns: HNB's Bank column had been read as the Group's)
            ids = [r.id for r in pick_reports(s, sym, *((12, 5) if mine else (6, 3)), re_read=True)]
            new = any(s.get(FinancialReport, i).cf_status is None for i in ids)
            todo.append((sym, ids, (0 if new else 1, 0 if mine else 1 if is_lender(s, sym) else 2)))
        # new statements first, then the re-reads: your stocks, then banks and finance companies, then the rest
        todo.sort(key=lambda t: t[2])
        todo = [(sym, ids) for sym, ids, _ in todo]
    for sym, ids in todo:
        if not ids:
            continue
        out["companies"] += 1
        for rid in ids:
            if out["read"] >= max_reads:
                return out | {"more": True}
            with SessionLocal() as s:
                rep = s.get(FinancialReport, rid)
                path = rep.path if rep else None
            if not path:
                continue
            text = client().document_text(path, max_bytes=15_000_000, max_pages=45, page_marks=True)
            with SessionLocal.begin() as s:
                rep = s.get(FinancialReport, rid)
                if rep is None or (rep.cf_status is not None and (rep.cf_rev or 1) >= CF_REV):
                    continue
                got = read_report(s, rep, text)
            out["read"] += 1
            out["verified"] += got.get("status") == "verified"
    return out | {"more": False}


# ---------------------------------------------------------------- reading back
def history(s: Session, symbol: str) -> dict[str, list[CashFlow]]:
    rows = list(s.scalars(select(CashFlow).where(CashFlow.symbol == symbol).order_by(CashFlow.period_end)))
    out: dict[str, list[CashFlow]] = {"Q": [], "YTD": [], "FY": [], "TTM": []}
    for r in rows:
        out.setdefault(r.period_type, []).append(r)
    return out


def as_dict(r: CashFlow) -> dict[str, Any]:
    return {"period_end": str(r.period_end), "type": r.period_type, "months": r.months, "cfo": r.cfo, "cfi": r.cfi, "cff": r.cff,
            "capex": r.capex, "fcf": r.fcf, "dividends_paid": r.dividends_paid, "net_change": r.net_change,
            "borrowing_raised": r.borrowing_raised, "cash_end": r.cash_end, "source": r.source,
            "status": r.status, "entity": r.entity, "check": r.check, "tv": (r.detail or {}).get("tv"),
            "evidence": (r.detail or {}).get("evidence"), "report_id": r.report_id, "restated": (r.detail or {}).get("restated"),
            "mixed_basis": bool((r.detail or {}).get("mixed_basis"))}


# ---------------------------------------------------------------- the four periods the card offers (2 Dec 2026)
def _mon(d: date) -> str:
    return d.strftime("%b %Y")


def period_start(end: date, months: int) -> date:
    """The first day of a `months`-long period ending on `end` (12 months to Sep 2026 start on 1 Oct 2025)."""
    k = end.year * 12 + (end.month - 1) - months + 1
    return date(k // 12, k % 12 + 1, 1)


def _report_label(s: Session, rid: int | None, period_end: date | None = None) -> dict[str, Any]:
    """'the Sep 2026 statement', with its posted date and file path, for one report id."""
    rep = s.get(FinancialReport, rid) if rid else None
    if rep is None:
        return {"report": f"the {_mon(period_end)} statement" if period_end else None, "posted": None, "path": None}
    from .earnings_data import report_period
    p = report_period(rep) or period_end
    return {"report": f"the {_mon(p)} statement" if p else "a statement", "posted": str(rep.uploaded.date()) if rep.uploaded else None,
            "path": rep.path}


def _block(s: Session, label: str, vals: dict[str, float | None], end: date, months: int, how: str, *, source: str, status: str | None,
           report_id: int | None = None, restated: list[str] | None = None, parts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    out = {k: vals.get(k) for k in FLOWS + BALANCES}
    if out.get("fcf") is None and out.get("cfo") is not None and out.get("capex") is not None:
        out["fcf"] = out["cfo"] + out["capex"]
    return out | {"label": label, "from": str(period_start(end, months)), "to": str(end), "period_end": str(end), "months": months,
                  "how": how, "source": source, "status": status, "report_id": report_id, "restated": restated or [],
                  "parts": parts or [], **_report_label(s, report_id, end)}


def _months_words(m: int) -> str:
    return "the year" if m == 12 else f"{m} months"


def periods(s: Session, symbol: str, hist: dict[str, list[CashFlow]] | None = None) -> dict[str, Any]:
    """The four ways of looking at a company's cash flows, each with its exact dates and how it was worked out:
    - ttm: the last 12 months = this year to date + last full year - the same months a year earlier (that one as
      restated in the newest statement), else four consecutive quarters, else TradingView's, else the last full year;
    - ytd: the newest statement exactly as printed (matches its PDF);
    - quarter: the latest single quarter (this year to date less the last), with the same quarter a year earlier;
    - fy: the last full financial year."""
    h = hist or history(s, symbol)
    printed = [r for r in h.get("YTD", []) if r.source in ("pdf", "manual") and r.cfo is not None and r.months]
    out: dict[str, Any] = {"ttm": None, "ytd": None, "quarter": None, "fy": None}
    ytd = printed[-1] if printed else None
    by = {(r.period_type, r.period_end): r for t in ("YTD", "FY", "Q", "TTM") for r in h.get(t, [])}

    def rest(r: CashFlow | None) -> list[str]:
        if r is None or not (r.detail or {}).get("restated"):
            return []
        x = r.detail["restated"]
        was = (x.get("was") or {}).get("cfo")
        lab = _report_label(s, x.get("in_report"))
        return [f"{_months_words(r.months or 12)} to {_mon(r.period_end)} as restated in {lab['report']}"
                + (f" (operating was {was / 1e9:,.2f} bn as first printed)" if was is not None else "")]

    if ytd is not None:
        m = ytd.months
        out["ytd"] = _block(s, f"As printed: {_months_words(m)} to {_mon(ytd.period_end)}", {k: getattr(ytd, k) for k in FLOWS + BALANCES},
                            ytd.period_end, m,
                            f"exactly as printed in {_report_label(s, ytd.report_id, ytd.period_end)['report']}'s cash flow statement"
                            + (f" ({ytd.entity} column)" if ytd.entity else ""),
                            source=ytd.source, status=ytd.status, report_id=ytd.report_id, restated=rest(ytd))
    # the last 12 months
    if ytd is not None and ytd.months == 12:
        out["ttm"] = dict(out["ytd"], label=f"Last 12 months: {_mon(period_start(ytd.period_end, 12))} – {_mon(ytd.period_end)}",
                          how=f"the full financial year to {_mon(ytd.period_end)}, as printed")
    elif ytd is not None:
        m, p = ytd.months, ytd.period_end
        fy = by.get(("FY", prior_fy_end(p, fy_month(s, symbol))))
        py = by.get(("YTD", years_back(p, 1)))
        if fy is not None and py is not None and fy.cfo is not None and py.cfo is not None and py.months == m and fy.source in ("pdf", "manual"):
            vals = {}
            for k in FLOWS:
                a, b_, c = getattr(ytd, k), getattr(fy, k), getattr(py, k)
                vals[k] = (a + b_ - c) if None not in (a, b_, c) else None
            vals["cash_end"] = ytd.cash_end
            parts = [{"sign": "+", "what": f"{_months_words(m)} to {_mon(p)}", "cfo": ytd.cfo, "cfi": ytd.cfi, "cff": ytd.cff,
                      **_report_label(s, ytd.report_id, p)},
                     {"sign": "+", "what": f"the year to {_mon(fy.period_end)}", "cfo": fy.cfo, "cfi": fy.cfi, "cff": fy.cff,
                      **_report_label(s, fy.report_id, fy.period_end)},
                     {"sign": "−", "what": f"{_months_words(m)} to {_mon(py.period_end)}", "cfo": py.cfo, "cfi": py.cfi, "cff": py.cff,
                      **_report_label(s, py.report_id, py.period_end), "restated": bool((py.detail or {}).get("restated"))}]
            how = (f"{_months_words(m)} to {_mon(p)} + the year to {_mon(fy.period_end)} − {_months_words(m)} to {_mon(py.period_end)}"
                   + (" (as restated)" if (py.detail or {}).get("restated") else ""))
            st = "verified" if all(r.status == "verified" for r in (ytd, fy, py)) else "unverified"
            out["ttm"] = _block(s, f"Last 12 months: {_mon(period_start(p, 12))} – {_mon(p)}", vals, p, 12, how, source="statements",
                                status=st, report_id=ytd.report_id, restated=rest(py) + rest(fy), parts=parts)
    if out["ttm"] is None:
        t = ttm_quarters(s, symbol, h)
        if t is not None:
            end = date.fromisoformat(t["period_end"])
            out["ttm"] = _block(s, f"Last 12 months: {_mon(period_start(end, 12))} – {_mon(end)}", t, end, 12, t["basis"],
                                source="+".join(t["sources"]), status="verified" if t["verified"] else "unverified")
    # the latest quarter, and the same quarter a year earlier
    qs = [r for r in h.get("Q", []) if r.cfo is not None and r.source in ("derived", "pdf", "manual")]
    if qs:
        q = qs[-1]
        ly = by.get(("Q", q_back(q.period_end, 4)))
        blk = _block(s, f"Latest quarter: {_mon(period_start(q.period_end, 3))} – {_mon(q.period_end)}", {k: getattr(q, k) for k in FLOWS + BALANCES},
                     q.period_end, 3, "this year to date less the last one (statements print years to date)"
                     if q.source == "derived" else "as printed", source=q.source, status=q.status, report_id=q.report_id)
        if ly is not None and ly.cfo is not None:
            blk["vs_last_year"] = {"period_end": str(ly.period_end), "cfo": ly.cfo, "cfi": ly.cfi, "cff": ly.cff, "fcf": ly.fcf, "source": ly.source}
        blk["mixed_basis"] = bool((q.detail or {}).get("mixed_basis"))
        out["quarter"] = blk
    # the last full year
    fys = [r for r in h.get("FY", []) if r.cfo is not None]
    fys.sort(key=lambda r: (r.period_end, r.source in ("pdf", "manual")))
    if fys:
        f = fys[-1]
        out["fy"] = _block(s, f"Last full year: {_mon(period_start(f.period_end, 12))} – {_mon(f.period_end)}", {k: getattr(f, k) for k in FLOWS + BALANCES},
                           f.period_end, 12, "as printed in the year-end statement" if f.source in ("pdf", "manual") else "TradingView's figure",
                           source=f.source, status=f.status, report_id=f.report_id, restated=rest(f))
    return out


def ttm(s: Session, symbol: str, hist: dict[str, list[CashFlow]] | None = None) -> dict[str, Any] | None:
    """The last twelve months, as the card's default (periods()['ttm']), in the shape the valuation code reads:
    the flows plus period_end, basis, sources and verified."""
    t = periods(s, symbol, hist)["ttm"]
    if t is None:
        return None
    return t | {"basis": t["how"], "sources": [t["source"]], "verified": t["status"] == "verified"}


def ttm_quarters(s: Session, symbol: str, hist: dict[str, list[CashFlow]] | None = None) -> dict[str, Any] | None:
    """The last twelve months: four consecutive quarters with all three flows (statement first), else TradingView's TTM,
    else the latest full year."""
    h = hist or history(s, symbol)
    qs = [q for q in h.get("Q", []) if q.cfo is not None and q.cfi is not None and q.cff is not None]
    if len(qs) >= 4:
        last = qs[-4:]
        ends = [q.period_end for q in last]
        if all(q_back(ends[-1], 3 - i) == ends[i] for i in range(4)):
            out = {k: (sum(getattr(q, k) for q in last) if all(getattr(q, k) is not None for q in last) else None) for k in FLOWS}
            srcs = {q.source for q in last}
            return out | {"period_end": str(ends[-1]), "basis": "last four quarters", "sources": sorted(srcs),
                          "verified": all(q.status == "verified" for q in last)}
    t = h.get("TTM", [])
    if t and t[-1].cfo is not None:
        r = t[-1]
        return {k: getattr(r, k) for k in FLOWS} | {"period_end": str(r.period_end), "basis": "TradingView, last 12 months", "sources": ["tv"],
                                                    "verified": False}
    fy = [r for r in h.get("FY", []) if r.cfo is not None]
    if fy:
        r = fy[-1]
        return {k: getattr(r, k) for k in FLOWS} | {"period_end": str(r.period_end), "basis": f"financial year to {r.period_end}",
                                                    "sources": [r.source], "verified": r.status == "verified"}
    return None
