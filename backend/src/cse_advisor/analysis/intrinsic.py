"""Intrinsic value per share, with the model that suits the company's industry (DES tab). Display only: not in the
fundamental score or BUY/HOLD until a study shows it helps and the user approves (plan C6).

Discount rate (each input shown with its date and source):
- risk-free: the LKR 7-year government benchmark yield (lk_rates `lk_y7`; then 5 years, the 12-month T-bill, settings).
  No 10-year Sri Lanka yield is quoted in the market reports the app reads, so 7 years is the longest available.
- beta: the CSE's published beta against the ASPI, else TradingView's 5-year beta, Blume-adjusted (0.67 b + 0.33) and
  held to 0.5-1.8.
- equity risk premium: settings `intrinsic.erp_pct` (default 6.0), editable on the tab.
- cost of equity Ke = Rf + beta x ERP; WACC = E/(D+E) Ke + D/(D+E) Kd (1 - t), Kd = the company's own interest rate on
  debt (TradingView) held between Rf and Rf + 8 pp, t = 30% (Sri Lanka's corporate rate).

Models, by the cash flow profile (analysis/cashflow.py):
- ordinary companies (trading / consumer / services, capital-heavy, developers): a 10-year two-stage DCF on free cash flow
  to the firm (main), the earnings power value (no-growth value), and a dividend model for steady payers (else excess return);
- banks, finance companies, insurers: excess return (residual income) on book value (main), and the dividend model;
- holding / investment companies: net assets per share (main), and excess return on those net assets (else the dividend
  model). TradingView files several CSE conglomerates under one business (JKH "Food Retail"): see cashflow.PROFILE_OVERRIDES.
The dividend model is built on earnings: today's payout for five years, then the mature payout 1 - g / Ke.
Reference lines, not blended: the Graham number and Graham's revised formula with the LKR 7-year yield.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import AnnualFigure, EarningsCompany, ListedMeta, Security

TAX = 0.30
DEFAULTS = {"erp_pct": 6.0, "terminal_g_pct": 5.0, "g1_min_pct": -5.0, "g1_max_pct": 15.0, "years": 10, "explicit_years": 5,
            "rf_fallback_pct": 10.0, "scenario": {"g1_pp": 3.0, "ke_pp": 1.5, "tg_pp": 1.0},
            "weights": {"ordinary": {"dcf": 0.6, "epv": 0.2, "third": 0.2}, "financial": {"ri": 0.7, "ddm": 0.3},
                        "holding": {"nav": 0.6, "second": 0.4}}}
MODEL_LABEL = {"dcf": "DCF on free cash flow", "epv": "Earnings power value", "ri": "Excess return (residual income)",
               "ddm": "Dividend discount", "nav": "Net assets per share"}


def cfg() -> dict[str, Any]:
    """The defaults, with settings.yaml's `intrinsic` block merged in (nested blocks key by key)."""
    def merge(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
        out = dict(a)
        for k, v in (b or {}).items():
            out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
        return out
    return merge(DEFAULTS, settings().get("intrinsic") or {})


# ---------------------------------------------------------------- the formulas (pure)
def growth_path(g1: float, gt: float, years: int = 10, explicit: int = 5) -> list[float]:
    """Growth for years 1..`years`: g1 for the first `explicit`, then a straight line down (or up) to gt by the last year."""
    out = []
    for t in range(1, years + 1):
        if t <= explicit:
            out.append(g1)
        else:
            k = (t - explicit) / (years - explicit)
            out.append(g1 + (gt - g1) * k)
    return out


def dcf_ev(base: float, g1: float, gt: float, r: float, years: int = 10, explicit: int = 5) -> dict[str, float]:
    """Enterprise value of a free cash flow `base` growing on growth_path and then at gt forever, discounted at r."""
    if r <= gt:
        raise ValueError("discount rate must be above terminal growth")
    pv, cf = 0.0, base
    for t, g in enumerate(growth_path(g1, gt, years, explicit), start=1):
        cf *= 1 + g
        pv += cf / (1 + r) ** t
    tv = cf * (1 + gt) / (r - gt)
    pv_tv = tv / (1 + r) ** years
    return {"pv_years": pv, "pv_terminal": pv_tv, "ev": pv + pv_tv, "last_cf": cf}


def residual_income(bv0: float, roe0: float, ke: float, payout: float, years: int = 10, fade_to: float | None = None) -> dict[str, float]:
    """V = BV0 + sum (ROE_t - Ke) BV_{t-1} / (1+Ke)^t, ROE fading in a straight line from roe0 to `fade_to` (Ke: no
    excess return after the horizon). Book value grows by the retained part of profit."""
    target = ke if fade_to is None else fade_to
    bv, pv = bv0, 0.0
    for t in range(1, years + 1):
        roe = roe0 + (target - roe0) * (t / years)
        pv += (roe - ke) * bv / (1 + ke) ** t
        bv *= 1 + roe * (1 - payout)
    return {"value": bv0 + pv, "pv_excess": pv}


def ddm(d0: float, g: float, gt: float, ke: float, years: int = 5) -> float:
    """Two-stage dividend discount: d0 grows at g for `years`, then at gt forever."""
    if ke <= gt:
        raise ValueError("cost of equity must be above terminal growth")
    pv, d = 0.0, d0
    for t in range(1, years + 1):
        d *= 1 + g
        pv += d / (1 + ke) ** t
    return pv + d * (1 + gt) / (ke - gt) / (1 + ke) ** years


def ddm_earnings(eps0: float, payout: float, g: float, gt: float, ke: float, years: int = 5) -> float:
    """Two-stage dividend discount built on earnings: EPS grows at g for `years` with today's payout; after that the
    company is mature and pays out what it does not need to grow at gt, 1 - gt / Ke (return on new equity = the cost of
    equity), so a bank that keeps most of its profit today is not valued as if it always would."""
    if ke <= gt:
        raise ValueError("cost of equity must be above terminal growth")
    pv, e = 0.0, eps0
    for t in range(1, years + 1):
        e *= 1 + g
        pv += e * payout / (1 + ke) ** t
    stable = 1 - gt / ke
    return pv + e * (1 + gt) * stable / (ke - gt) / (1 + ke) ** years


def epv(ebit: float, wacc: float, net_debt: float, shares: float, tax: float = TAX) -> float:
    return (ebit * (1 - tax) / wacc - net_debt) / shares


def graham_number(eps: float, bvps: float) -> float | None:
    return math.sqrt(22.5 * eps * bvps) if eps > 0 and bvps > 0 else None


def graham_revised(eps: float, g_pct: float, y_pct: float) -> float | None:
    """Graham's 1974 revision: V = EPS x (8.5 + 2g) x 4.4 / Y (g in % a year, Y the long bond yield in %)."""
    return eps * (8.5 + 2 * g_pct) * 4.4 / y_pct if eps > 0 and y_pct > 0 else None


def solve(f, target: float, lo: float, hi: float, it: int = 80) -> float | None:
    """x in [lo, hi] with f(x) = target (f increasing), by bisection; None when outside the range."""
    try:
        flo, fhi = f(lo), f(hi)
    except (ValueError, ZeroDivisionError):
        return None
    if not (flo <= target <= fhi):
        return None
    for _ in range(it):
        mid = (lo + hi) / 2
        if f(mid) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _cagr(first: float | None, last: float | None, years: int) -> float | None:
    if not first or not last or first <= 0 or last <= 0 or years <= 0:
        return None
    return (last / first) ** (1 / years) - 1


# ---------------------------------------------------------------- inputs from the database
def _rate(s: Session) -> dict[str, Any]:
    from .. import lk_rates as LR
    for code, label in (("lk_y7", "LKR 7-year government yield (bond curve)"), ("lk_y5", "LKR 5-year government yield (bond curve)"), ("lk_tb12m", "12-month T-bill")):
        got = LR.last(s, code)
        if got:
            return {"pct": got[1], "as_of": str(got[0]), "source": label}
    return {"pct": cfg()["rf_fallback_pct"], "as_of": None, "source": "settings (no stored yield)"}


def gather(s: Session, symbol: str, price: float | None = None) -> dict[str, Any]:
    from . import cashflow as CF
    from .earnings import latest_price
    from .valuation_inputs import inputs as v_inputs
    from .. import cashflow_data as CD
    meta = s.get(ListedMeta, symbol)
    sec = s.get(Security, symbol)
    comp = s.get(EarningsCompany, symbol)
    fin = (comp.tv_fin or {}) if comp else {}
    if price is None:
        lp = latest_price(s, symbol)
        price = lp["price"] if lp else None
    shares = (comp.shares if comp and comp.shares else None) or (sec.shares_issued if sec else None)
    vi = v_inputs(s, symbol) or {}
    ttm = vi.get("ttm") or {}
    nav = (vi.get("nav") or {}).get("value")
    years = list(s.scalars(select(AnnualFigure).where(AnnualFigure.symbol == symbol).order_by(AnnualFigure.fy_end)))
    cf_ttm = CD.ttm(s, symbol)
    d12 = vi.get("dividend_12m")
    d_src = "ex-dividend dates in the last 12 months" if d12 else None
    if not d12 and years and years[-1].dps and (date.today() - years[-1].fy_end).days <= 550:
        d12, d_src = float(years[-1].dps), f"TradingView, financial year to {years[-1].fy_end}"
    beta_src = None
    beta = None
    if sec is not None and sec.beta_aspi:
        beta, beta_src = float(sec.beta_aspi), "CSE (against the ASPI)"
    elif fin.get("beta_5y"):
        beta, beta_src = float(fin["beta_5y"]), "TradingView 5-year"
    return {"symbol": symbol, "price": price, "shares": shares, "industry": meta.industry if meta else None, "sector": meta.sector if meta else None,
            "profile": CF.profile_of(meta.industry if meta else None, meta.sector if meta else None, symbol),
            "eps_ttm": ttm.get("eps"), "net_income_ttm": ttm.get("net_income") or (comp.net_income_ttm if comp else None),
            "eps_growth": ttm.get("growth"), "nav": nav, "nav_as_of": str((vi.get("nav") or {}).get("period_end") or "") or None,
            "dividend_12m": d12, "dividend_source": d_src, "years": years, "fin": fin, "cf_ttm": cf_ttm, "beta": beta, "beta_source": beta_src,
            "rf": _rate(s)}


# ---------------------------------------------------------------- the valuation
def _payout(x: dict[str, Any]) -> float | None:
    eps, d = x.get("eps_ttm"), x.get("dividend_12m")
    if eps and eps > 0 and d is not None:
        return max(0.0, min(1.0, d / eps))
    p = (x.get("fin") or {}).get("payout_ttm")
    if p:                                                   # TradingView's 0 often means "not known"
        return max(0.0, min(1.0, p / 100))
    return 0.0 if eps and eps > 0 else None


def _roe(x: dict[str, Any]) -> tuple[float | None, str]:
    """Return on equity: latest checked EPS / NAV, averaged with TradingView's last financial year's when both exist."""
    vals, src = [], []
    if x.get("eps_ttm") is not None and x.get("nav") and x["nav"] > 0:
        vals.append(x["eps_ttm"] / x["nav"])
        src.append("last 12 months' EPS ÷ NAV")
    r = (x.get("fin") or {}).get("roe_fy")
    if r is not None:
        vals.append(r / 100)
        src.append("TradingView, last financial year")
    if not vals:
        return None, ""
    return sum(vals) / len(vals), " and ".join(src)


def value(x: dict[str, Any], overrides: dict[str, float] | None = None) -> dict[str, Any]:
    """The intrinsic value from gathered inputs (gather()); `overrides` = erp_pct, g1_pct, tg_pct, beta (what-if, not saved)."""
    c = cfg()
    o = overrides or {}
    out: dict[str, Any] = {"symbol": x["symbol"], "price": x.get("price"), "profile": x["profile"], "models": {}, "notes": [], "available": False,
                           "note": "Display only: not in the fundamental score or BUY/HOLD until a study shows it helps."}
    shares, price = x.get("shares"), x.get("price")
    if not shares or shares <= 0:
        out["reason"] = "shares in issue unknown"
        return out
    fin = x.get("fin") or {}
    rf = x["rf"]["pct"] / 100
    b_raw = o.get("beta") if o.get("beta") is not None else x.get("beta")
    beta = 1.0 if b_raw is None else (b_raw if o.get("beta") is not None else 0.67 * b_raw + 0.33)
    beta = max(0.5, min(1.8, beta))
    erp = (o.get("erp_pct") if o.get("erp_pct") is not None else c["erp_pct"]) / 100
    ke = rf + beta * erp
    tg = (o.get("tg_pct") if o.get("tg_pct") is not None else c["terminal_g_pct"]) / 100
    tg = min(tg, rf - 0.01, ke - 0.02)
    debt = fin.get("total_debt") or 0.0
    cash = fin.get("cash") or 0.0
    net_debt = fin.get("net_debt") if fin.get("net_debt") is not None else debt - cash
    mcap = price * shares if price else None
    kd_raw = fin.get("interest_rate")
    kd = max(rf, min(rf + 0.08, kd_raw / 100)) if kd_raw else rf + 0.03
    wd = debt / (debt + mcap) if mcap and debt > 0 else 0.0
    wacc = (1 - wd) * ke + wd * kd * (1 - TAX)
    p = x["profile"]
    payout = _payout(x)
    roe, roe_src = _roe(x)
    sust_g = roe * (1 - payout) if roe is not None and payout is not None else None
    years = x.get("years") or []
    # growth for the first five years: revenue and profit growth over 5 years, and the sustainable rate
    # growth: 3-year averages at each end, over 5 and 10 years, so one trough or boom year does not set the rate
    gs, gsrc = [], []
    for span in (5, 10):
        if len(years) < span + 3:
            continue
        for lab, key in (("revenue", "revenue"), ("profit", "net_income")):
            end = [getattr(y, key) for y in years[-3:]]
            start = [getattr(y, key) for y in years[-3 - span:-span]]
            if None in end or None in start:
                continue
            g = _cagr(sum(start) / 3, sum(end) / 3, span)
            if g is not None:
                gs.append(g)
                gsrc.append(f"{lab} {g * 100:+.1f}%/yr over {span} yrs")
    if sust_g is not None:
        gs.append(sust_g)
        gsrc.append(f"ROE × retained {sust_g * 100:+.1f}%")
    g1 = sorted(gs)[len(gs) // 2] if gs else tg
    g1 = max(c["g1_min_pct"] / 100, min(c["g1_max_pct"] / 100, g1))
    if o.get("g1_pct") is not None:
        g1 = o["g1_pct"] / 100
    yrs, expl = int(c["years"]), int(c["explicit_years"])
    inp = {"rf_pct": rf * 100, "rf_source": x["rf"]["source"], "rf_as_of": x["rf"]["as_of"], "beta_raw": x.get("beta"), "beta": beta,
           "beta_source": x.get("beta_source") or "none stored: 1.0 used", "erp_pct": erp * 100, "ke_pct": ke * 100, "kd_pct": kd * 100,
           "wacc_pct": wacc * 100, "debt_weight_pct": wd * 100, "tax_pct": TAX * 100, "g1_pct": g1 * 100, "g1_from": gsrc, "tg_pct": tg * 100,
           "payout_pct": payout * 100 if payout is not None else None, "roe_pct": roe * 100 if roe is not None else None, "roe_source": roe_src,
           "net_debt": net_debt, "total_debt": debt, "cash": cash, "shares": shares, "market_cap": mcap,
           "nav": x.get("nav"), "nav_as_of": x.get("nav_as_of"), "eps_ttm": x.get("eps_ttm"), "dividend_12m": x.get("dividend_12m")}
    # free cash flow to the firm: TradingView's free cash flow (operating less capex; CSE statements mostly put interest paid
    # inside operating) plus interest after tax, averaged over the last five years to smooth lumpy investment
    rate = (kd_raw or 0) / 100
    fcff = []
    for y in years[-5:]:
        if y.fcf is not None:
            fcff.append(y.fcf + rate * (y.total_debt or debt) * (1 - TAX))
    ttm_cf = x.get("cf_ttm") or {}
    base = sum(fcff) / len(fcff) if len(fcff) >= 3 else None
    inp["fcff_years"] = len(fcff)
    inp["base_fcff"] = base
    inp["fcf_ttm"] = ttm_cf.get("fcf")

    def run(g1_: float, ke_: float, tg_: float) -> dict[str, float | None]:
        """Each model's value per share under one set of assumptions."""
        wacc_ = (1 - wd) * ke_ + wd * kd * (1 - TAX)
        tg_ = min(tg_, wacc_ - 0.02, ke_ - 0.02)
        r: dict[str, float | None] = {}
        if p not in ("lender", "insurer") and base is not None and base > 0:
            try:
                r["dcf"] = (dcf_ev(base, g1_, tg_, wacc_, yrs, expl)["ev"] - net_debt) / shares
            except ValueError:
                r["dcf"] = None
        ebit = fin.get("oper_income_ttm")
        if p not in ("lender", "insurer") and ebit and ebit > 0:
            # today's operating profit at the 5-year average margin (rupee levels are distorted by 2022's inflation)
            ms = [y.ebitda / y.revenue for y in years[-5:] if y.ebitda and y.revenue]
            rev_now = years[-1].revenue if years else None
            norm = ebit
            if len(ms) >= 3 and fin.get("ebitda_ttm") and rev_now and fin["ebitda_ttm"] > 0:
                norm = ebit * (sum(ms) / len(ms)) / (fin["ebitda_ttm"] / rev_now)
            r["epv"] = epv(norm, wacc_, net_debt, shares)
        nav = x.get("nav")
        if nav and nav > 0 and roe is not None and payout is not None and (p in ("lender", "insurer", "holding") or roe <= 0.40):
            r["ri"] = residual_income(nav, roe, ke_, payout, yrs)["value"]    # book value means little at ROE far above 40%
        d0 = x.get("dividend_12m")
        paid = sum(1 for y in years[-5:] if y.dps and y.dps > 0)
        steady = bool(d0 and d0 > 0 and (paid >= 4 or (len(years) < 5 and paid >= 2)) and payout is not None and 0.1 <= payout <= 1.0)
        if steady:
            g_d = max(0.0, min(tg_ + 0.05, sust_g if sust_g is not None else tg_))
            eps0 = x.get("eps_ttm")
            try:
                r["ddm"] = ddm_earnings(eps0, payout, g_d, tg_, ke_) if eps0 and eps0 > 0 else ddm(d0, g_d, tg_, ke_)
            except ValueError:
                r["ddm"] = None
        if nav and nav > 0:
            r["nav"] = nav
        return r

    def blend(r: dict[str, float | None]) -> tuple[float | None, dict[str, float]]:
        w = c["weights"]
        if p in ("lender", "insurer"):
            plan = {"ri": w["financial"]["ri"], "ddm": w["financial"]["ddm"]}
        elif p == "holding":
            # does what it owns earn more than it costs? (excess return on its net assets), else what it pays out
            plan = {"nav": w["holding"]["nav"], ("ri" if r.get("ri") is not None else "ddm"): w["holding"]["second"]}
        else:
            plan = {"dcf": w["ordinary"]["dcf"], "epv": w["ordinary"]["epv"], ("ddm" if r.get("ddm") is not None else "ri"): w["ordinary"]["third"]}
        use = {k: v for k, v in plan.items() if r.get(k) is not None and r[k] > 0}
        tot = sum(use.values())
        if not tot:
            return None, {}
        wts = {k: v / tot for k, v in use.items()}
        return sum(r[k] * wt for k, wt in wts.items()), wts

    base_r = run(g1, ke, tg)
    iv, wts = blend(base_r)
    sc = c["scenario"]
    bear_r = run(g1 - sc["g1_pp"] / 100, ke + sc["ke_pp"] / 100, tg - sc["tg_pp"] / 100)
    bull_r = run(g1 + sc["g1_pp"] / 100, ke - sc["ke_pp"] / 100, tg + sc["tg_pp"] / 100)
    bear, _ = blend(bear_r)
    bull, _ = blend(bull_r)
    for k, v in base_r.items():
        out["models"][k] = {"label": MODEL_LABEL[k], "value": v, "bear": bear_r.get(k), "bull": bull_r.get(k), "weight": wts.get(k, 0.0),
                            "used": k in wts}
    out["inputs"] = inp
    out["weights"] = wts
    if iv is None:
        out["reason"] = ("no model could be run: " + ("free cash flow history and book value missing" if p not in ("lender", "insurer")
                                                      else "book value or return on equity missing"))
        _refs(out, x, g1)
        return _round(out)
    out.update(available=True, base=iv, bear=min(bear or iv, iv), bull=max(bull or iv, iv))
    out["scenario"] = {"g1_pp": sc["g1_pp"], "ke_pp": sc["ke_pp"], "tg_pp": sc["tg_pp"]}   # what bear / bull change (for the card's explainer)
    main = max(wts, key=wts.get)
    out["main_model"] = main
    out["why_model"] = _why(p, main, x)
    if price:
        out["mos_pct"] = (iv / price - 1) * 100
        out["verdict"] = ("below" if price < out["bear"] else "lower half" if price < iv else "upper half" if price <= out["bull"] else "above")
    # sensitivity: cost of equity x terminal growth
    grid = []
    for dk in (-2, -1, 0, 1, 2):
        row = []
        for dg in (-2, -1, 0, 1, 2):
            v, _ = blend(run(g1, ke + dk / 100, tg + dg / 100))
            row.append(v)
        grid.append({"ke_pct": (ke + dk / 100) * 100, "values": row})
    out["sensitivity"] = {"tg_pct": [(tg + dg / 100) * 100 for dg in (-2, -1, 0, 1, 2)], "rows": grid}
    # what the price assumes
    if price and main == "dcf" and base and base > 0:
        g = solve(lambda gg: (dcf_ev(base, gg, tg, wacc, yrs, expl)["ev"] - net_debt) / shares, price, -0.5, 0.8)
        out["implied"] = {"what": "growth a year for 5 years", "pct": g * 100 if g is not None else None,
                          "text": (f"the price assumes free cash flow grows {g * 100:.1f}% a year for five years" if g is not None
                                   else "the price is outside what any growth rate from −50% to +80% gives")}
    elif price and main == "ri" and x.get("nav") and payout is not None:
        r_ = solve(lambda rr: residual_income(x["nav"], rr, ke, payout, yrs)["value"], price, -0.5, 1.0)
        out["implied"] = {"what": "return on equity", "pct": r_ * 100 if r_ is not None else None,
                          "text": (f"the price assumes a return on equity of {r_ * 100:.1f}% now, fading to the cost of equity" if r_ is not None
                                   else "outside the range of returns tried")}
    elif price and main == "nav" and x.get("nav"):
        out["implied"] = {"what": "price to NAV", "pct": (price / x["nav"] - 1) * 100,
                          "text": f"the price is {abs(price / x['nav'] - 1) * 100:.1f}% {'below' if price < x['nav'] else 'above'} net assets per share"}
    _refs(out, x, g1)
    out["grade"], out["grade_why"] = _grade(x, inp, p)
    used = [base_r[k] for k in wts if base_r.get(k)]
    if len(used) >= 2 and max(used) / min(used) > 3:
        out["grade"], out["grade_why"] = "C", "the models disagree by more than three times: treat the value as rough"
    inp["dividend_source"] = x.get("dividend_source")
    if p in ("holding",):
        out["notes"].append("Listed holding companies usually trade below their net assets; NAV is the asset value, not a price target.")
    if p not in ("lender", "insurer", "holding"):
        out["notes"].append("Group free cash flow includes subsidiaries' minority shareholders' part (TradingView has no figure to take it out), "
                            "so a group with large minority interests can look a little rich on the DCF.")
    return _round(out)


def _refs(out: dict[str, Any], x: dict[str, Any], g1: float) -> None:
    eps, nav = x.get("eps_ttm"), x.get("nav")
    out["references"] = {
        "graham_number": graham_number(eps, nav) if eps and nav else None,
        "graham_revised": graham_revised(eps, min(g1 * 100, 15.0), x["rf"]["pct"]) if eps else None,
        "note": "Graham's formulas are reference lines only (built for 1970s US bond yields); not part of the value.",
    }


def _why(p: str, main: str, x: dict[str, Any]) -> str:
    from .cashflow import PROFILES
    lab = PROFILES[p]["label"].lower()
    return {
        "dcf": f"a {lab}: its value is the cash it will produce, so a DCF on free cash flow leads, checked against its no-growth earnings power",
        "ri": f"a {lab}: free cash flow has no real meaning when money is the product, so value is book value plus the return earned above the cost of equity",
        "nav": f"a {lab}: its value sits in what it owns, so net assets per share lead, checked against what it pays out",
        "ddm": f"a {lab} valued on the dividends it pays",
        "epv": f"a {lab} valued on its current earnings power",
    }.get(main, "")


def _grade(x: dict[str, Any], inp: dict[str, Any], p: str) -> tuple[str, str]:
    t = x.get("cf_ttm") or {}
    yrs = inp.get("fcff_years") or 0
    if p in ("lender", "insurer"):
        if x.get("nav") and inp.get("roe_pct") is not None and x.get("eps_ttm") is not None:
            return "A", "checked EPS and book value"
        return "C", "book value or return on equity missing"
    if p == "holding":
        return ("A", "printed net assets per share") if x.get("nav") else ("C", "no net assets per share")
    if yrs >= 5 and t.get("verified"):
        return "A", "5 years of free cash flow and statement-checked cash flows"
    if yrs >= 3:
        return "B", f"{yrs} years of free cash flow (TradingView)" + ("" if t.get("verified") else "; latest cash flows not yet checked against a statement")
    return "C", "under 3 years of free cash flow: rough"


def _round(o: Any) -> Any:
    if isinstance(o, float):
        return round(o, 6) if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _round(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_round(v) for v in o]
    return o


def intrinsic(s: Session, symbol: str, overrides: dict[str, float] | None = None, price: float | None = None) -> dict[str, Any]:
    x = gather(s, symbol, price)
    out = value(x, overrides)
    out["industry"], out["sector"] = x.get("industry"), x.get("sector")
    out["asof"] = date.today().isoformat()
    return out
