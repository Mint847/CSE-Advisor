"""A world stock's filings and fundamentals (the FIL tab).

US-listed companies file with the SEC: the filings feed (10-K, 10-Q, 8-K with its items in words, Form 4 insider
trades, 13D/G large holders, S-1 / 424B4 for new listings) comes from EDGAR's submissions list, and the fundamentals
table from the XBRL financial data in those filings (revenue, profit, EPS, cash, debt, equity, shares, operating cash
flow), annual and quarterly. A fourth quarter, which has no 10-Q, is the year minus the first three quarters (marked).
Other exchanges (KRX, TSE...) have no SEC filings: the table is TradingView's quarterly figures, labelled.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import world_sources as ws
from .db import GlobalEarnings, GlobalFundamentals, GlobalStock

ITEMS_8K = {
    "1.01": "material agreement", "1.02": "agreement ended", "1.03": "bankruptcy", "1.05": "cybersecurity incident",
    "2.01": "acquisition or sale completed", "2.02": "results", "2.03": "new debt", "2.04": "debt accelerated", "2.05": "restructuring costs",
    "2.06": "impairment", "3.01": "delisting notice", "3.02": "unregistered share sale", "3.03": "shareholder rights changed",
    "4.01": "auditor changed", "4.02": "past statements not reliable", "5.01": "control changed", "5.02": "executive or director change",
    "5.03": "bylaws changed", "5.07": "shareholder vote results", "5.08": "director nominations", "7.01": "Regulation FD disclosure",
    "8.01": "other events", "9.01": "exhibits",
}
FORM_LABEL = {"10-K": "annual report", "10-Q": "quarterly report", "8-K": "current report", "8-K/A": "current report (amended)",
              "4": "insider trade", "4/A": "insider trade (amended)", "SC 13D": "large holder (active)", "SC 13G": "large holder (passive)",
              "SC 13D/A": "large holder update", "SC 13G/A": "large holder update", "SCHEDULE 13D": "large holder (active)",
              "SCHEDULE 13G": "large holder (passive)", "SCHEDULE 13D/A": "large holder update", "SCHEDULE 13G/A": "large holder update",
              "DEF 14A": "proxy statement", "S-1": "IPO registration", "S-1/A": "IPO registration (amended)", "424B4": "final prospectus",
              "20-F": "annual report (foreign)", "6-K": "current report (foreign)", "10-K/A": "annual report (amended)", "10-Q/A": "quarterly report (amended)"}
KEEP_FORMS = set(FORM_LABEL)

# label, XBRL concepts tried in order, unit, kind (flow = over a period, point = at a date)
CONCEPTS: list[tuple[str, str, list[str], str, str]] = [
    ("revenue", "Revenue", ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"], "USD", "flow"),
    ("net_income", "Net income", ["NetIncomeLoss", "ProfitLoss"], "USD", "flow"),
    ("eps", "EPS (diluted)", ["EarningsPerShareDiluted"], "USD/shares", "flow"),
    ("cfo", "Operating cash flow", ["NetCashProvidedByUsedInOperatingActivities"], "USD", "flow"),
    ("cash", "Cash", ["CashAndCashEquivalentsAtCarryingValue"], "USD", "point"),
    ("debt", "Long-term debt", ["LongTermDebtNoncurrent", "LongTermDebt"], "USD", "point"),
    ("equity", "Shareholders' equity", ["StockholdersEquity"], "USD", "point"),
    ("assets", "Total assets", ["Assets"], "USD", "point"),
]


def _filings(subs: dict[str, Any], cik: int, limit: int = 60) -> list[dict[str, Any]]:
    rec = ((subs or {}).get("filings") or {}).get("recent") or {}
    out = []
    forms = rec.get("form") or []
    for i, form in enumerate(forms):
        if form not in KEEP_FORMS:
            continue
        items = [x.strip() for x in str((rec.get("items") or [""] * len(forms))[i] or "").split(",") if x.strip()]
        words = [f"{x} {ITEMS_8K[x]}" for x in items if x in ITEMS_8K and x != "9.01"]
        acc, doc = rec["accessionNumber"][i], rec["primaryDocument"][i]
        out.append({"form": form, "label": FORM_LABEL.get(form, form), "date": rec["filingDate"][i], "report_date": (rec.get("reportDate") or [""] * len(forms))[i] or None,
                    "items": words, "results": "2.02" in items, "url": ws.filing_url(cik, acc, doc if not doc.startswith("xsl") else None),
                    "insider": form in ("4", "4/A")})
        if len(out) >= limit:
            break
    return out


def _facts_table(facts: dict[str, Any]) -> dict[str, Any]:
    """Quarterly and annual rows (newest first) from XBRL company facts."""
    gaap = ((facts or {}).get("facts") or {}).get("us-gaap") or {}
    qt: dict[str, dict[str, Any]] = {}
    yr: dict[str, dict[str, Any]] = {}
    labels = {}
    for key, label, names, unit, kind in CONCEPTS:
        labels[key] = label
        vals: list[dict[str, Any]] = []
        for n in names:
            vals = ((gaap.get(n) or {}).get("units") or {}).get(unit) or []
            if vals:
                break
        latest: dict[tuple[str, str], dict[str, Any]] = {}
        for v in vals:                                  # the newest filing's figure for each period (restatements win)
            k = (v.get("start") or "", v["end"])
            if k not in latest or v.get("filed", "") > latest[k].get("filed", ""):
                latest[k] = v
        q_flow: dict[str, float] = {}
        y_flow: dict[str, tuple[str, float, str]] = {}
        for (st, en), v in latest.items():
            if kind == "point":                         # balance-sheet figures: at each quarter end; year ends also in the annual table
                qt.setdefault(en, {})[key] = v["val"]
                if v.get("fp") == "FY":
                    yr.setdefault(en, {})[key] = v["val"]
                continue
            days = (date.fromisoformat(en) - date.fromisoformat(st)).days if st else 0
            if 80 <= days <= 100:
                q_flow[en] = v["val"]
                qt.setdefault(en, {})[key] = v["val"]
            elif 350 <= days <= 380:
                y_flow[en] = (st, v["val"], v.get("form", ""))
                yr.setdefault(en, {})[key] = v["val"]
        for en, (st, total, _) in y_flow.items():       # Q4 = the year minus the three quarters inside it
            if en in q_flow or key == "eps":
                continue
            inside = [x for e, x in q_flow.items() if st < e < en]
            if len(inside) == 3:
                row = qt.setdefault(en, {})
                row[key] = total - sum(inside)
                row.setdefault("_derived", []).append(key)
    quarters = [{"period_end": k, **v} for k, v in sorted(qt.items(), reverse=True) if any(x in v for x in ("revenue", "net_income", "eps"))][:12]
    years = [{"period_end": k, **v} for k, v in sorted(yr.items(), reverse=True) if any(x in v for x in ("revenue", "net_income"))][:6]
    return {"labels": labels, "quarters": quarters, "years": years}


def _ratios(table: dict[str, Any], market_cap: float | None) -> dict[str, Any]:
    q = table["quarters"]
    four = q[:4]
    ttm = lambda k: sum(r[k] for r in four) if len(four) == 4 and all(r.get(k) is not None for r in four) else None   # noqa: E731
    rev, ni, cfo = ttm("revenue"), ttm("net_income"), ttm("cfo")
    bal = next((r for r in q if r.get("equity") is not None), {})
    eq, debt = bal.get("equity"), bal.get("debt")
    div = lambda a, b: a / b if a is not None and b not in (None, 0) else None   # noqa: E731
    return {"revenue_ttm": rev, "net_income_ttm": ni, "cfo_ttm": cfo, "net_margin": div(ni, rev), "roe": div(ni, eq) if eq and eq > 0 else None,
            "debt_to_equity": div(debt, eq) if eq and eq > 0 else None, "ps": div(market_cap, rev), "pb": div(market_cap, eq) if eq and eq > 0 else None,
            "cfo_to_profit": div(cfo, ni) if ni and ni > 0 else None, "as_of": bal.get("period_end"), "market_cap": market_cap}


def insiders_summary(rows: list[dict[str, Any]], days: int = 90, today: date | None = None) -> dict[str, Any]:
    """Finnhub insider transactions -> open-market buys and sells (codes P and S) over the last `days`."""
    today = today or date.today()
    since = today - timedelta(days=days)
    buys = sells = 0.0
    nb = ns = 0
    people: dict[str, float] = {}
    for r in rows:
        try:
            d = date.fromisoformat(str(r.get("transactionDate") or r.get("filingDate"))[:10])
        except ValueError:
            continue
        if d < since or r.get("transactionCode") not in ("P", "S"):
            continue
        val = abs(float(r.get("change") or 0)) * float(r.get("transactionPrice") or 0)
        if r["transactionCode"] == "P":
            buys += val
            nb += 1
        else:
            sells += val
            ns += 1
        people[r.get("name") or "?"] = people.get(r.get("name") or "?", 0) + (val if r["transactionCode"] == "P" else -val)
    top = sorted(people.items(), key=lambda kv: -abs(kv[1]))[:5]
    return {"days": days, "buys": nb, "buy_value": buys, "sells": ns, "sell_value": sells,
            "people": [{"name": n, "net": v} for n, v in top]}


def view(s: Session, symbol: str, subs: dict[str, Any] | None = None, facts: dict[str, Any] | None = None,
         insiders: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    from .globalstocks import split
    gs = s.get(GlobalStock, symbol)
    gf = s.get(GlobalFundamentals, symbol)
    ex, t = split(symbol)
    tv = (gf.tv if gf else None) or {}
    out: dict[str, Any] = {"symbol": symbol, "name": gs.name if gs else symbol, "us": ex in ("NASDAQ", "NYSE", "AMEX", "NYSEARCA"),
                           "sec_enabled": ws.sec_enabled(), "finnhub_enabled": ws.finnhub_enabled(), "filings": [], "fundamentals": None,
                           "insiders": None, "notes": []}
    if out["us"] and (subs is not None or ws.sec_enabled()):
        cik = gf.cik if gf and gf.cik else None
        try:
            cik = cik or (int(subs["cik"]) if subs and subs.get("cik") else ws.sec_cik(t))
        except Exception as exc:  # noqa: BLE001
            out["notes"].append(f"SEC lookup failed: {exc}")
            cik = None
        if cik:
            out["cik"] = cik
            out["sec_url"] = f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}"
            try:
                subs = subs or ws.sec_submissions(cik)
                out["filings"] = _filings(subs, cik)
                out["sic"] = subs.get("sicDescription")
                out["fiscal_year_end"] = subs.get("fiscalYearEnd")
            except Exception as exc:  # noqa: BLE001
                out["notes"].append(f"SEC filings could not be read: {exc}")
            try:
                tab = _facts_table(facts or ws.sec_facts(cik))
                out["fundamentals"] = {"source": "sec", **tab, "ratios": _ratios(tab, tv.get("market_cap_basic")), "currency": "USD"}
            except Exception as exc:  # noqa: BLE001
                out["notes"].append(f"SEC financial data could not be read: {exc}")
        else:
            out["notes"].append("No SEC registration found for this ticker (a foreign company may file 20-F / 6-K under another name).")
    elif out["us"]:
        out["notes"].append("SEC filings are off: put your email in SEC_CONTACT in backend/.env (the SEC asks every program for a contact) and restart.")
    if out["fundamentals"] is None:                     # TradingView's quarters (every exchange)
        rows = list(s.scalars(select(GlobalEarnings).where(GlobalEarnings.symbol == symbol).order_by(GlobalEarnings.period_end.desc()).limit(12)))
        if rows:
            out["fundamentals"] = {"source": "tradingview", "currency": tv.get("currency") or (gs.currency if gs else None),
                                   "labels": {"revenue": "Revenue", "net_income": "Net income", "eps": "EPS (diluted)"},
                                   "quarters": [{"period_end": str(r.period_end), "revenue": r.revenue, "net_income": r.net_income, "eps": r.eps} for r in rows],
                                   "years": [], "ratios": {"net_margin": (tv.get("net_margin_ttm") or 0) / 100 if tv.get("net_margin_ttm") is not None else None,
                                                           "roe": (tv.get("return_on_equity_fq") or 0) / 100 if tv.get("return_on_equity_fq") is not None else None,
                                                           "debt_to_equity": tv.get("debt_to_equity_fq"), "ps": tv.get("price_sales_current"),
                                                           "revenue_ttm": tv.get("total_revenue_ttm"), "net_income_ttm": tv.get("net_income_ttm"),
                                                           "market_cap": tv.get("market_cap_basic"), "pb": None, "cfo_to_profit": None, "as_of": None}}
    if out["us"]:
        if insiders is not None:
            out["insiders"] = {"source": "finnhub", **insiders_summary(insiders)}
        elif ws.finnhub_enabled():
            try:
                out["insiders"] = {"source": "finnhub", **insiders_summary(ws.fh_insiders(t, date.today() - timedelta(days=120)))}
            except Exception as exc:  # noqa: BLE001
                out["notes"].append(f"Finnhub insider trades: {exc}")
        n4 = [f for f in out["filings"] if f["insider"]]
        if out["insiders"] is None and n4:
            out["insiders"] = {"source": "sec", "forms": len(n4), "since": n4[-1]["date"]}
    return out
