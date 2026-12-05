"""What a company's three cash flows say, read the way its industry should be read (DES tab, CN scorecard). Display only:
nothing here feeds the fundamental score or BUY/HOLD until a study shows it helps and the user approves (plan C6).

- Each flow gets a sign and a verdict: positive / negative / normal for this industry / not meaningful, with a plain
  sentence and an industry sentence. A bank's operating cash flow moves with deposits and loans, so its sign says little;
  a hotel or power producer spending heavily on investment is normal during a build-out; a distributor whose operating
  cash flow is negative while it reports a profit is a red flag (working capital).
- The life-cycle stage from the sign pattern (Dickinson 2011, "Cash flow patterns as a proxy for firm life cycle",
  The Accounting Review 86(6)): +-- mature, +-+ growth, --+ introduction, -+ decline, the rest shake-out.
- Ratios against the industry's median (TradingView industry; the sector when fewer than 4 companies).
"""
from __future__ import annotations

import statistics
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import AnnualFigure, CashFlow, EarningsCompany, ListedMeta, Security

# TradingView industry -> cash flow profile
PROFILES: dict[str, dict[str, Any]] = {
    "lender": {"label": "Bank / finance company", "industries": {"Major Banks", "Regional Banks", "Finance/Rental/Leasing", "Investment Banks/Brokers"},
               "why": "lends and borrows for a living: deposits, loans and repayments run through its operating and financing cash flows"},
    "insurer": {"label": "Insurer", "industries": {"Multi-Line Insurance", "Life/Health Insurance"},
                "why": "collects premiums before it pays claims and invests the money it holds (the float)"},
    "holding": {"label": "Holding / investment company", "industries": {"Industrial Conglomerates", "Investment Trusts/Mutual Funds", "Investment Managers",
                                                                       "Financial Conglomerates", "Miscellaneous"},
                "why": "owns businesses or a portfolio: buying and selling stakes runs through investing, dividends from them through operating"},
    "developer": {"label": "Property developer", "industries": {"Real Estate Development", "Homebuilding"},
                  "why": "spends on land and construction (held as stock) before units are sold, so operating cash flow is lumpy"},
    "capital_heavy": {"label": "Capital-heavy business", "industries": {
        "Hotels/Resorts/Cruise lines", "Agricultural Commodities/Milling", "Electric Utilities", "Alternative Power Generation", "Wireless Telecommunications",
        "Major Telecommunications", "Construction Materials", "Forest Products", "Aluminum", "Containers/Packaging", "Textiles", "Chemicals: Specialty",
        "Chemicals: Agricultural", "Industrial Specialties", "Hospital/Nursing Management", "Marine Shipping", "Oil Refining/Marketing", "Integrated Oil",
        "Miscellaneous Manufacturing", "Electrical Products", "Building Products", "Metal Fabrication", "Trucks/Construction/Farm Machinery",
        "Telecommunications Equipment", "Other Transportation"},
        "why": "needs plant, property or estates to earn: heavy investment is normal, and free cash flow is judged over several years"},
    "asset_light": {"label": "Trading / consumer / services business", "industries": set(),          # everything else
                    "why": "earns from selling goods and services with modest investment: operating cash flow should track profit"},
}
PROFILE_ORDER = ["lender", "insurer", "holding", "developer", "capital_heavy", "asset_light"]
# TradingView files several CSE conglomerates under one of their businesses (JKH "Food Retail", CARS "Food Distributors",
# SPEN "Hotels", HHL "Medical/Nursing Services"): their value sits in many businesses with minority partners, so they are
# read as holding companies. More can be added in settings (cashflow.profile_overrides: {SYMBOL: profile}).
PROFILE_OVERRIDES = {
    "JKH.N0000": "holding", "HAYL.N0000": "holding", "CARS.N0000": "holding", "SPEN.N0000": "holding", "HHL.N0000": "holding",
    "SUN.N0000": "holding", "CIC.N0000": "holding", "CIC.X0000": "holding", "BUKI.N0000": "holding", "MELS.N0000": "holding",
    "VONE.N0000": "holding", "RICH.N0000": "holding", "SHL.N0000": "holding", "BREW.N0000": "holding", "GREG.N0000": "holding",
    "CTHR.N0000": "holding",
}

STAGES = {
    "introduction": ("Early stage", "spending more than it earns in cash and funding it with new capital or loans"),
    "growth": ("Growth", "cash from the business, plus borrowing or new capital, going into expansion"),
    "mature": ("Mature", "the business pays for its own investment and returns cash (dividends, repaying debt)"),
    "shake_out": ("Shake-out", "a mixed pattern: often a business in transition"),
    "decline": ("Decline", "selling assets to cover cash the business is not producing"),
}
FLOW_LABEL = {"cfo": "Operating", "cfi": "Investing", "cff": "Financing", "fcf": "Free cash flow"}


def profile_of(industry: str | None, sector: str | None = None, symbol: str | None = None) -> str:
    if symbol:
        from ..config import settings
        extra = ((settings().get("cashflow") or {}).get("profile_overrides") or {})
        got = extra.get(symbol) or PROFILE_OVERRIDES.get(symbol)
        if got in PROFILES:
            return got
    for k in PROFILE_ORDER[:-1]:
        if industry and industry in PROFILES[k]["industries"]:
            return k
    if not industry and sector == "Finance":
        return "lender"
    return "asset_light"


def stage(cfo: float | None, cfi: float | None, cff: float | None) -> str | None:
    """Dickinson's life-cycle stage from the three signs."""
    if None in (cfo, cfi, cff):
        return None
    o, i, f = cfo >= 0, cfi >= 0, cff >= 0
    if not o and not i and f:
        return "introduction"
    if o and not i and f:
        return "growth"
    if o and not i and not f:
        return "mature"
    if not o and i:
        return "decline"
    return "shake_out"


def _sgn(x: float | None) -> str:
    return "" if x is None else "+" if x >= 0 else "−"


def _mn(x: float | None) -> str:
    if x is None:
        return "–"
    a = abs(x)
    return f"{'−' if x < 0 else ''}Rs {a / 1e9:,.2f} bn" if a >= 1e9 else f"{'−' if x < 0 else ''}Rs {a / 1e6:,.1f} mn"


def _flow_verdicts(p: str, cfo: float | None, cfi: float | None, cff: float | None, fcf: float | None, profit: float | None,
                   capex: float | None, divs: float | None, fcf_5y: float | None) -> list[dict[str, Any]]:
    out = []
    ind = PROFILES[p]["label"].lower()
    # operating
    if cfo is not None:
        if p == "lender":
            v, t = "not meaningful", "moves with deposits taken and loans made, so its sign says little about how the business is doing"
            it = "for a bank or finance company, judge profit, loan quality and book value (the excess-return value) instead"
        elif cfo >= 0:
            q = (cfo / profit) if profit and profit > 0 else None
            v = "positive"
            t = "the business brings in cash" + (f": {q:.2f}× its profit" if q is not None else "")
            it = {"insurer": "normal for an insurer: premiums come in before claims are paid",
                  "developer": "unit sales are bringing in cash",
                  "holding": "includes dividends from the companies it owns",
                  "capital_heavy": "the cash that pays for the plant and estates it needs",
                  "asset_light": "for a trading or services business, operating cash should track profit"}[p]
            if q is not None and q < 0.5:
                v, t = "watch", f"positive, but only {q:.2f}× reported profit: profit is not turning into cash (earnings quality)"
        else:
            if p == "developer":
                v, t, it = "normal for this industry", "cash going into land and construction ahead of sales", "normal while projects are being built; it should turn positive as units are handed over"
            elif p == "insurer":
                v, t, it = "negative", "claims and costs paid out exceed premiums received", "unusual for an insurer: check claims and premium growth"
            else:
                v = "negative"
                t = "the business used cash" + (" while reporting a profit: usually money tied up in stock and receivables (working capital)" if profit and profit > 0 else "")
                it = {"asset_light": "a red flag for a trading or services business, which should turn profit into cash",
                      "capital_heavy": "the business is not yet paying its way in cash", "holding": "the holding company's own costs exceed dividends received"}.get(p, "")
        out.append({"key": "cfo", "label": FLOW_LABEL["cfo"], "value": cfo, "sign": _sgn(cfo), "verdict": v, "text": t, "industry": it})
    # investing
    if cfi is not None:
        heavy = (capex is not None and cfo and cfo > 0 and abs(capex) / cfo)
        if cfi < 0:
            if p in ("lender", "insurer"):
                v, t, it = "normal for this industry", "buying government securities and other investments", f"normal for an {ind}: it invests the money it holds"
            elif p == "holding":
                v, t, it = "normal for this industry", "investing in businesses or its portfolio", "normal for a holding company; the question is the return on what it buys"
            elif p == "capital_heavy":
                v, t = "normal for this industry", "investing in plant, property or estates" + (f" ({heavy:.1f}× its operating cash)" if heavy else "")
                it = "normal for a capital-heavy business; heavy spending now should lift capacity and cash later"
            else:
                v = "normal" if not heavy or heavy < 1 else "watch"
                t = "investing in the business" + (f" ({heavy:.1f}× its operating cash)" if heavy else "")
                it = "modest investment is normal for a trading or services business" if v == "normal" else "unusually heavy investment for this kind of business"
        else:
            if cfo is not None and cfo < 0 and p not in ("lender", "insurer", "holding"):
                v, t, it = "negative", "selling assets or investments while the business itself uses cash", "a warning sign: assets are being sold to cover the shortfall"
            else:
                v, t = "neutral", "more cash came in from selling investments or assets than went out on new ones"
                it = "normal portfolio turnover for this industry" if p in ("lender", "insurer", "holding") else "check what was sold: a one-off sale flatters the year"
        out.append({"key": "cfi", "label": FLOW_LABEL["cfi"], "value": cfi, "sign": _sgn(cfi), "verdict": v, "text": t, "industry": it})
    # financing
    if cff is not None:
        if cff < 0:
            paid = f" (dividends {_mn(divs)})" if divs else ""
            if fcf is not None and divs and fcf < abs(divs) and fcf_5y is not None and fcf_5y < 0:
                v, t = "watch", "paying out more than the business earns in free cash" + paid
            else:
                v, t = "positive", "returning cash: paying dividends or repaying debt" + paid
            it = "for a lender, repaying borrowings can also mean the loan book is shrinking" if p == "lender" else "a sign of a business that funds itself"
        else:
            if p == "lender":
                v, t, it = "normal for this industry", "raising funds (deposits, borrowings, debentures) to lend", "normal for a finance company growing its loan book"
            elif cfo is not None and cfo < 0:
                v, t, it = "negative", "borrowing or raising capital to cover cash the business does not produce", "a warning sign when the operating side is negative too"
            elif cfi is not None and cfi < 0:
                v, t = "neutral", "borrowing or raising capital to fund investment"
                it = "normal during a build-out for a capital-heavy business" if p == "capital_heavy" else "watch the debt this adds"
            else:
                v, t, it = "neutral", "borrowing or raising capital", ""
        out.append({"key": "cff", "label": FLOW_LABEL["cff"], "value": cff, "sign": _sgn(cff), "verdict": v, "text": t, "industry": it})
    # free cash flow
    if fcf is not None and p != "lender":
        if fcf >= 0:
            v, t = "positive", "cash left after investment, available for dividends and debt"
            it = ""
        elif p in ("capital_heavy", "developer", "holding") and (fcf_5y is None or fcf_5y >= 0):
            v, t = "normal for this industry", "negative this year after heavy investment"
            it = "judged over several years for this kind of business" + (f": {_mn(fcf_5y)} over the last 5 years" if fcf_5y is not None else "")
        else:
            v, t = "negative", "investment is more than the business brings in"
            it = (f"and {_mn(fcf_5y)} over the last 5 years" if fcf_5y is not None else "")
        out.append({"key": "fcf", "label": FLOW_LABEL["fcf"], "value": fcf, "sign": _sgn(fcf), "verdict": v, "text": t, "industry": it})
    return out


# ---------------------------------------------------------------- industry medians (all listed companies; 30-minute cache)
_peer_cache: dict[str, Any] = {}


def _peer_figures(s: Session) -> dict[str, dict[str, Any]]:
    now = time.time()
    if _peer_cache.get("at", 0) > now - 1800:
        return _peer_cache["figs"]
    meta = {m.symbol: m for m in s.scalars(select(ListedMeta))}
    comps = {c.symbol: c for c in s.scalars(select(EarningsCompany))}
    ttm = {r.symbol: r for r in s.scalars(select(CashFlow).where(CashFlow.period_type == "TTM"))}
    years: dict[str, list[AnnualFigure]] = {}
    for a in s.scalars(select(AnnualFigure).order_by(AnnualFigure.fy_end)):
        years.setdefault(a.symbol, []).append(a)
    out = {}
    for sym, m in meta.items():
        c, t, ys = comps.get(sym), ttm.get(sym), years.get(sym) or []
        last = ys[-1] if ys else None
        rev = last.revenue if last else None
        f: dict[str, Any] = {"symbol": sym, "industry": m.industry, "sector": m.sector}
        if t is not None and c is not None and c.net_income_ttm and c.net_income_ttm > 0 and t.cfo is not None:
            f["cfo_to_profit"] = t.cfo / c.net_income_ttm
        if t is not None and t.fcf is not None and rev:
            f["fcf_margin_pct"] = t.fcf / rev * 100
        if t is not None and t.capex is not None and rev:
            f["capex_to_revenue_pct"] = abs(t.capex) / rev * 100
        if t is not None and t.fcf is not None and m.market_cap:
            f["fcf_yield_pct"] = t.fcf / m.market_cap * 100
        out[sym] = f
    _peer_cache.update(at=now, figs=out)
    return out


def industry_compare(s: Session, symbol: str, me: dict[str, Any]) -> dict[str, Any] | None:
    figs = _peer_figures(s)
    mine = figs.get(symbol)
    if mine is None:
        return None
    group, by = mine.get("industry"), "industry"
    peers = [f for f in figs.values() if group and f.get("industry") == group]
    if len(peers) < 4:
        group, by = mine.get("sector"), "sector"
        peers = [f for f in figs.values() if group and f.get("sector") == group]
    if len(peers) < 3:
        return None
    med, n = {}, {}
    for k in ("cfo_to_profit", "fcf_margin_pct", "capex_to_revenue_pct", "fcf_yield_pct"):
        xs = [f[k] for f in peers if f.get(k) is not None and abs(f[k]) < 1e4]
        if len(xs) >= 3:
            med[k], n[k] = statistics.median(xs), len(xs)
    words = []
    if me.get("cfo_to_profit") is not None and "cfo_to_profit" in med:
        a, b = me["cfo_to_profit"], med["cfo_to_profit"]
        words.append(f"turns {a:.2f}× its profit into operating cash against {b:.2f}× for the median {by} peer")
    if me.get("fcf_yield_pct") is not None and "fcf_yield_pct" in med:
        words.append(f"free cash flow yield {me['fcf_yield_pct']:.2f}% against {med['fcf_yield_pct']:.2f}% for the {by}")
    if me.get("capex_to_revenue_pct") is not None and "capex_to_revenue_pct" in med:
        words.append(f"invests {me['capex_to_revenue_pct']:.1f}% of revenue against {med['capex_to_revenue_pct']:.1f}% for the {by}")
    return {"group": group, "by": by, "peers": len(peers), "median": med, "n": n, "words": words}


# ---------------------------------------------------------------- the reading
def reading(s: Session, symbol: str, price: float | None = None, profit_ttm: float | None = None) -> dict[str, Any]:
    """Everything the DES "Cash flows" card shows, for one company."""
    from .. import cashflow_data as CD
    meta = s.get(ListedMeta, symbol)
    sec = s.get(Security, symbol)
    comp = s.get(EarningsCompany, symbol)
    p = profile_of(meta.industry if meta else None, meta.sector if meta else None, symbol)
    hist = CD.history(s, symbol)
    t = CD.ttm(s, symbol, hist)
    years = list(s.scalars(select(AnnualFigure).where(AnnualFigure.symbol == symbol).order_by(AnnualFigure.fy_end)))
    out: dict[str, Any] = {"symbol": symbol, "industry": meta.industry if meta else None, "sector": meta.sector if meta else None,
                           "profile": {"key": p, "label": PROFILES[p]["label"], "why": PROFILES[p]["why"]},
                           "ttm": t, "available": bool(t or years), "flags": [],
                           "note": "Display only: cash flows are not in the fundamental score or BUY/HOLD until a study shows they help."}
    if profit_ttm is None and comp is not None:
        profit_ttm = comp.net_income_ttm
    shares = (comp.shares if comp and comp.shares else None) or (sec.shares_issued if sec else None)
    mcap = price * shares if price and shares else (meta.market_cap if meta else None)
    fcf_5 = [y.fcf for y in years[-5:] if y.fcf is not None]
    fcf_5y = sum(fcf_5) if len(fcf_5) >= 3 else None
    ni_5 = [y.net_income for y in years[-5:] if y.net_income is not None]
    if t:
        cfo, cfi, cff, capex, fcf = t.get("cfo"), t.get("cfi"), t.get("cff"), t.get("capex"), t.get("fcf")
        if fcf is None and cfo is not None and capex is not None:
            fcf = cfo + capex
        out["flows"] = _flow_verdicts(p, cfo, cfi, cff, fcf, profit_ttm, capex, t.get("dividends_paid"), fcf_5y)
        st = stage(cfo, cfi, cff)
        if st:
            out["stage"] = {"key": st, "label": STAGES[st][0], "text": STAGES[st][1],
                            "note": "the sign pattern says little for a bank or finance company" if p == "lender" else None}
        ratios = {
            "cfo_to_profit": (cfo / profit_ttm) if cfo is not None and profit_ttm and profit_ttm > 0 else None,
            "fcf_yield_pct": (fcf / mcap * 100) if fcf is not None and mcap else None,
            "capex_to_cfo": (abs(capex) / cfo) if capex is not None and cfo and cfo > 0 else None,
            "dividend_cover_fcf": (fcf / abs(t["dividends_paid"])) if fcf is not None and t.get("dividends_paid") else None,
            "fcf_5y": fcf_5y,
            "fcf_to_profit_5y": (fcf_5y / sum(ni_5)) if fcf_5y is not None and len(ni_5) >= 3 and sum(ni_5) > 0 else None,
        }
        last_fy = years[-1] if years else None
        if last_fy and last_fy.revenue and capex is not None:
            ratios["capex_to_revenue_pct"] = abs(capex) / last_fy.revenue * 100
        if last_fy and last_fy.revenue and fcf is not None:
            ratios["fcf_margin_pct"] = fcf / last_fy.revenue * 100
        out["ratios"] = {k: (round(v, 6) if isinstance(v, float) else v) for k, v in ratios.items()}
        if p == "lender":                    # free cash flow ratios mean nothing for a lender (its operating cash is lending)
            out["ratios"] = None
        out["vs_industry"] = industry_compare(s, symbol, ratios) if p != "lender" else None
        # flags (display)
        f = out["flags"]
        if p not in ("lender", "insurer"):
            if ratios["cfo_to_profit"] is not None and ratios["cfo_to_profit"] < 0.5:
                f.append(f"Operating cash flow only {ratios['cfo_to_profit']:.2f}× profit (last 12 months)")
            neg_years = [y for y in years[-3:] if y.fcf is not None and y.fcf < 0]
            if len(neg_years) == 3 and p not in ("capital_heavy", "developer"):
                f.append("Free cash flow negative three years running")
            if cfo is not None and cfo < 0 and cfi is not None and cfi > 0:
                f.append("Asset or investment sales covering a cash shortfall in the business")
        if p != "lender" and t.get("dividends_paid") and fcf is not None and fcf < abs(t["dividends_paid"]) and cff is not None and cff > 0:
            f.append("Dividends paid above free cash flow while borrowing (financing inflow)")
        verdicts = [x["verdict"] for x in out["flows"]]
        good = sum(v in ("positive",) for v in verdicts)
        bad = sum(v in ("negative",) for v in verdicts) + len(f)
        if p == "lender":
            overall = ("Not meaningful", None, "for a bank or finance company the three cash flows are shown for completeness; value comes from profit and book value")
        elif bad == 0 and good >= 2:
            overall = ("Strong", "bull", "the business makes cash, invests within its means and returns cash")
        elif bad == 0:
            overall = ("Sound", "bull", "nothing worrying in the cash flows for this kind of business")
        elif bad >= 2 and good == 0:
            overall = ("Weak", "bear", "the business is not producing the cash it needs")
        else:
            overall = ("Mixed", None, "some strengths, some points to watch (below)")
        out["overall"] = {"label": overall[0], "tone": overall[1], "text": overall[2]}
    # ---- the four periods, each with its own verdicts (2 Dec 2026)
    pers = CD.periods(s, symbol, hist)
    ni_by_fy = {str(y.fy_end): y.net_income for y in years}
    for key, blk in pers.items():
        if not blk:
            continue
        prof = profit_ttm if key == "ttm" else ni_by_fy.get(blk["to"]) if key == "fy" else None
        fcf_b = blk.get("fcf")
        blk["flows"] = _flow_verdicts(p, blk.get("cfo"), blk.get("cfi"), blk.get("cff"), fcf_b, prof, blk.get("capex"), blk.get("dividends_paid"),
                                      fcf_5y)
        stg = stage(blk.get("cfo"), blk.get("cfi"), blk.get("cff"))
        blk["stage"] = {"key": stg, "label": STAGES[stg][0], "text": STAGES[stg][1]} if stg else None
    out["periods"] = pers
    out["default_period"] = "ttm" if pers.get("ttm") else next((k for k in ("ytd", "fy", "quarter") if pers.get(k)), None)
    out["quarterly"] = quarterly_trend(hist)
    out["annual"] = annual_table(hist, years)
    out["vs_tradingview"] = vs_tradingview(hist, pers)
    out["freshness"] = freshness(s, symbol, pers)
    out["bank"] = bank_reading(s, symbol, pers) if p == "lender" else None
    out["quarters"] = [CD.as_dict(r) for r in hist.get("Q", []) if r.cfo is not None][-8:]
    out["years_cf"] = [CD.as_dict(r) for r in hist.get("FY", [])][-6:]
    out["years"] = [{"fy_end": str(y.fy_end), "revenue": y.revenue, "net_income": y.net_income, "fcf": y.fcf, "ebitda": y.ebitda,
                     "total_debt": y.total_debt, "dps": y.dps} for y in years[-10:]]
    out["fy_end"] = (comp.tv_fin or {}).get("fy_end") if comp else None
    out["sources_note"] = ("Printed statement figures win (Group column, checked that the three add up to the change in cash); "
                           "TradingView fills the rest and the 20-year free cash flow history.")
    return out


def scorecard_row(r: dict[str, Any]) -> dict[str, Any] | None:
    """The CN scorecard's weight-0 "Cash flow" row (shown, not counted)."""
    ov = r.get("overall")
    if not ov:
        return None
    d = {"bull": 1, "bear": -1}.get(ov.get("tone") or "", 0)
    st = r.get("stage") or {}
    return {"signal": "Cash flow", "reading": ov["label"] + (f" · {st.get('label')}" if st.get("label") else ""), "direction": d,
            "why": ov["text"] + " (shown, not counted until tested)", "weight": 0}


# ---------------------------------------------------------------- trends, checks and bank figures (2 Dec 2026)
BAND_SAME, BAND_FAR = 0.05, 0.25      # statement vs TradingView: within 5% matches; beyond 25% differs a lot


def _statement_first(rows: list[CashFlow]) -> dict[Any, CashFlow]:
    """One row per period end: the printed / derived figure before TradingView's."""
    out: dict[Any, CashFlow] = {}
    for r in rows:
        if r.cfo is None:
            continue
        cur = out.get(r.period_end)
        if cur is None or (cur.source == "tv" and r.source != "tv"):
            out[r.period_end] = r
    return out


def quarterly_trend(hist: dict[str, list[CashFlow]], n: int = 12) -> list[dict[str, Any]]:
    """Up to n quarters, oldest first: the three flows and free cash flow, the rolling 12 months of operating cash flow
    (four consecutive quarters, else none: a gap breaks the line) and the same quarter a year earlier."""
    from ..analysis.eps_reader import q_back
    by = _statement_first(hist.get("Q", []))
    ends = sorted(by)[-n:]
    out = []
    for e in ends:
        r = by[e]
        four = [by.get(q_back(e, i)) for i in range(4)]
        roll = sum(x.cfo for x in four) if all(x is not None and x.cfo is not None for x in four) else None
        ly = by.get(q_back(e, 4))
        out.append({"period_end": str(e), "cfo": r.cfo, "cfi": r.cfi, "cff": r.cff, "fcf": r.fcf, "source": r.source,
                    "cfo_12m": roll, "cfo_last_year": ly.cfo if ly is not None else None,
                    "cfo_change": (r.cfo - ly.cfo) if ly is not None and ly.cfo is not None and r.cfo is not None else None,
                    "mixed_basis": bool((r.detail or {}).get("mixed_basis"))})
    return out


def annual_table(hist: dict[str, list[CashFlow]], years: list[AnnualFigure], n: int = 5) -> list[dict[str, Any]]:
    """The last n financial years, oldest first: the statement's full-year cash flows (TradingView's where none was read),
    with net profit, and TradingView's free cash flow for years without any cash flow row."""
    by = _statement_first(hist.get("FY", []))
    ann = {y.fy_end: y for y in years}
    ends = sorted(set(by) | {e for e, y in ann.items() if y.fcf is not None or y.net_income is not None})[-n:]
    out = []
    for e in ends:
        r, y = by.get(e), ann.get(e)
        row = {"fy_end": str(e), "cfo": None, "cfi": None, "cff": None, "capex": None, "fcf": None, "dividends_paid": None,
               "net_income": y.net_income if y is not None else None, "source": None, "restated": False}
        if r is not None:
            row.update(cfo=r.cfo, cfi=r.cfi, cff=r.cff, capex=r.capex, fcf=r.fcf, dividends_paid=r.dividends_paid, source=r.source,
                       restated=bool((r.detail or {}).get("restated")))
        elif y is not None and y.fcf is not None:
            row.update(fcf=y.fcf, source="tv")
        out.append(row)
    return out


def _band(a: float, b: float) -> tuple[float | None, str]:
    m = max(abs(a), abs(b))
    if m == 0:
        return 0.0, "matches"
    rel = abs(a - b) / m
    return rel, "matches" if rel <= BAND_SAME else "differs" if rel <= BAND_FAR else "differs a lot"


def vs_tradingview(hist: dict[str, list[CashFlow]], pers: dict[str, Any]) -> list[dict[str, Any]]:
    """Where the printed statement and TradingView both have a figure: the two and how far apart (the statement's is used)."""
    out: list[dict[str, Any]] = []

    def add(label: str, period_end: str, mine: dict[str, Any], tv: dict[str, Any]) -> None:
        for k in ("cfo", "cfi", "cff"):
            a, b = mine.get(k), tv.get(k)
            if a is None or b is None:
                continue
            rel, band = _band(a, b)
            out.append({"period": label, "period_end": period_end, "key": k, "label": FLOW_LABEL[k], "statement": a, "tradingview": b,
                        "diff_pct": round(rel * 100, 1) if rel is not None else None, "band": band})

    t = pers.get("ttm")
    if t and t.get("source") == "statements":
        tv_t = next((r for r in hist.get("TTM", []) if str(r.period_end) == t["to"] and r.source == "tv"), None)
        if tv_t is not None:
            add(t["label"], t["to"], t, {k: getattr(tv_t, k) for k in ("cfo", "cfi", "cff")})
    for typ, lab in (("FY", "Full year to {}"), ("Q", "Quarter to {}")):
        rows = [r for r in hist.get(typ, []) if r.source != "tv" and (r.detail or {}).get("tv")][-2:]
        for r in rows:
            add(lab.format(r.period_end.strftime("%b %Y")), str(r.period_end), {k: getattr(r, k) for k in ("cfo", "cfi", "cff")}, r.detail["tv"])
    return out


def freshness(s: Session, symbol: str, pers: dict[str, Any]) -> dict[str, Any]:
    """Where the figures came from and when the next ones are due."""
    from datetime import date as _date

    from .. import results_watch
    y = pers.get("ytd") or pers.get("fy")
    out: dict[str, Any] = {"report": y.get("report") if y else None, "posted": y.get("posted") if y else None,
                           "path": y.get("path") if y else None, "next": None}
    try:
        nd = results_watch.next_due(s, symbol, _date.today())
        if nd:
            out["next"] = {"period": nd.get("period"), "expected": nd.get("expected"), "deadline": nd.get("deadline"), "overdue": nd.get("overdue")}
    except Exception:  # noqa: BLE001 - the calendar is a nicety
        pass
    return out


def _pct(a: float | None, b: float | None) -> float | None:
    return (a / b - 1) * 100 if a is not None and b else None


def bank_reading(s: Session, symbol: str, pers: dict[str, Any]) -> dict[str, Any] | None:
    """What matters for a lender, beside the three flows: loan growth against deposit growth, loans per rupee of deposits,
    new borrowing raised, dividends paid and the cash it holds (loans and deposits from its statement of financial
    position; the rest from its cash flow statement)."""
    from .. import cashflow_data as CD
    from ..analysis.eps_reader import q_back
    from ..db import BankFigure
    rows = list(s.scalars(select(BankFigure).where(BankFigure.symbol == symbol, BankFigure.loans.is_not(None)).order_by(BankFigure.period_end)))
    t, y = pers.get("ttm") or {}, pers.get("ytd") or {}
    out: dict[str, Any] = {"available": bool(rows), "as_at": None, "loans": None, "deposits": None, "loans_to_deposits": None,
                           "growth": {}, "borrowing_12m": t.get("borrowing_raised"), "borrowing_ytd": y.get("borrowing_raised"),
                           "dividends_12m": t.get("dividends_paid"), "cash_end": y.get("cash_end") or t.get("cash_end"),
                           "history": [], "words": [], "statements_needed": not rows}
    if not rows:
        out["words"].append("Loans and deposits are read from each statement's balance sheet: they appear once its statements have been read "
                            "(the nightly run works through them, or press 'Read its latest statements now').")
        return out
    by = {r.period_end: r for r in rows}
    last = rows[-1]
    fym = CD.fy_month(s, symbol)
    ago = {"12m": by.get(CD.years_back(last.period_end, 1)), "ytd": by.get(CD.prior_fy_end(last.period_end, fym)),
           "quarter": by.get(q_back(last.period_end, 1))}
    out.update(as_at=str(last.period_end), loans=last.loans, deposits=last.deposits,
               loans_to_deposits=(last.loans / last.deposits) if last.deposits else None, entity=last.entity,
               history=[{"period_end": str(r.period_end), "loans": r.loans, "deposits": r.deposits} for r in rows[-12:]])
    for k, r in ago.items():
        if r is not None and r.period_end != last.period_end:
            out["growth"][k] = {"since": str(r.period_end), "loans_pct": _pct(last.loans, r.loans), "deposits_pct": _pct(last.deposits, r.deposits)}
    w = out["words"]
    g = out["growth"].get("12m") or out["growth"].get("ytd")
    if g and g["loans_pct"] is not None and g["deposits_pct"] is not None:
        span = "over the last 12 months" if "12m" in out["growth"] else f"since {CD._mon(_dt(g['since']))}"
        lp, dp = g["loans_pct"], g["deposits_pct"]
        s1 = f"Loans grew {lp:+.1f}% and deposits {dp:+.1f}% {span}"
        if lp > dp + 3:
            s1 += ": lending is running ahead of deposits"
            if out["borrowing_12m"]:
                s1 += f", helped by new borrowing ({_mn(out['borrowing_12m'])} raised in the last 12 months)"
        elif dp > lp + 3:
            s1 += ": deposits are growing faster than loans (more cash to lend, or fewer borrowers)"
        else:
            s1 += ": loans and deposits are growing in step"
        w.append(s1 + ".")
    if out["loans_to_deposits"] is not None:
        r = out["loans_to_deposits"]
        w.append(f"Rs {r:.2f} lent for every rupee of deposits"
                 + (" (more than it holds in deposits: the rest is funded by borrowing and its own capital)" if r > 1 else "") + ".")
    if out["dividends_12m"]:
        w.append(f"Dividends paid in the last 12 months: {_mn(abs(out['dividends_12m']))}.")
    return out


def _dt(x: str) -> Any:
    from datetime import date as _date
    return _date.fromisoformat(x)
