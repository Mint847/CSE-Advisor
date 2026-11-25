"""The RATES page's read of the Sri Lankan rate picture: where rates look to be heading, shares against T-bills, the
weekly T-bill auctions, and monthly credit, money and reserves.

- Bill pricing: the 12-month T-bill minus the policy rate in force on each auction day, against its own median over
  the year before. Well above usual -> the bill market is pricing a hike; well below -> a cut (settings
  rates.signals.pricing_bp; a rule of thumb, not CBSL guidance).
- Inflation against CBSL's 5% CCPI target (±2 pp band) and the real policy rate (policy rate minus CCPI).
- Stance: Tightening / Easing / On hold, from the last decision, the bill pricing, the 5-year yield's month and
  inflation against the band; each part with its reason.
- Shares vs T-bills: the CSE's earnings yield (1 / the CSE's own market P/E) and dividend yield against the 12-month
  T-bill. T-bill interest is tax-free for individuals (Inland Revenue notice PN/IT/2024-03); dividends carry 15%
  withholding tax. Both rates are settings.
- Auctions: sold / offered each week; weak demand (< 75% sold) and what the 12-month yield did by the next auction.
- Monthly: bank lending rate, private-sector credit and M2 growth (a year), foreign reserves (TradingView economics).

Display and alerts only: no engine uses any of it.
"""
from __future__ import annotations

import statistics
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import lk_rates as L
from .config import settings
from .db import BillAuction, MarketClose, MarketDaily, Position, Preference

STATE_KEY = "rates_signal_state"


def cfg() -> dict[str, Any]:
    return {"pricing_bp": 40, "pricing_exit_bp": 30, "settle_days": 45, "inflation_target": 5.0, "inflation_band": 2.0,
            "tbill_tax_pct": 0.0, "dividend_tax_pct": 15.0, "auction_weak_pct": 75, "gap_flip_pp": 0.5,
            "decision_recent_days": 180, "y5_move_bp": 25,
            **((settings().get("rates") or {}).get("signals") or {})}


def _r(v: float | None, nd: int = 2) -> float | None:
    return None if v is None else round(float(v), nd)


# ---------------------------------------------------------------- bill pricing (pure)
def spreads(bills: list[tuple[date, float]], opr: list[tuple[date, float]]) -> list[tuple[date, float]]:
    """Each auction's yield minus the policy rate in force that day, in basis points."""
    out, j, cur = [], 0, None
    opr = sorted(opr)
    for d, v in sorted(bills):
        while j < len(opr) and opr[j][0] <= d:
            cur = opr[j][1]
            j += 1
        if cur is not None:
            out.append((d, round((v - cur) * 100, 1)))
    return out


def pricing_from(sp: list[tuple[date, float]], today: date, c: dict[str, Any] | None = None, prev: str | None = None,
                 last_change: tuple[date, int] | None = None) -> dict[str, Any] | None:
    """The latest spread against its median over the year before. `prev` (the last verdict) keeps a call until the
    excess falls back under pricing_exit_bp, so the verdict doesn't flicker around the line. Within settle_days of a
    policy-rate change, a call against that change reads as the market settling, not as the next move."""
    c = c or cfg()
    if not sp:
        return None
    d, now = sp[-1]
    window = [v for dd, v in sp if d - timedelta(days=365) <= dd < d]
    out: dict[str, Any] = {"date": str(d), "spread_bp": now, "usual_bp": None, "excess_bp": None, "n": len(window),
                           "stale": (today - d).days > 21, "verdict": "unknown", "settling": False}
    if len(window) < 8:
        return out
    usual = statistics.median(window)
    ex = round(now - usual, 1)
    th, keep = float(c["pricing_bp"]), float(c["pricing_exit_bp"])
    verdict = "hike" if ex >= th else "cut" if ex <= -th else "none"
    if verdict == "none" and prev in ("hike", "cut") and (ex >= keep if prev == "hike" else ex <= -keep):
        verdict = prev
    if last_change and verdict in ("hike", "cut") and (d - last_change[0]).days <= int(c["settle_days"]) \
            and (verdict == "hike") != (last_change[1] > 0) and last_change[1] != 0:
        out["settling"], verdict = True, "none"
    out.update(usual_bp=round(usual, 1), excess_bp=ex, verdict=verdict)
    return out


VERDICT_WORDS = {"hike": "pricing a hike", "cut": "pricing a cut", "none": "no change priced", "unknown": "not enough auctions yet"}


def pricing(s: Session, today: date | None = None, prev: str | None = None) -> dict[str, Any]:
    today = today or date.today()
    opr = L.series(s, L.OPR)
    last_dec = L.last_decision(s)
    last_change = None
    if last_dec and last_dec.previous is not None:
        ch = round((last_dec.actual - last_dec.previous) * 100)
        last_change = (last_dec.date, ch)
    out: dict[str, Any] = {}
    for tenor in (12, 3):
        bills = L.series(s, L.BILLS[tenor], today - timedelta(days=800))
        sp = spreads(bills, opr)
        p = pricing_from(sp, today, prev=prev if tenor == 12 else None, last_change=last_change)
        if p:
            p["yield"] = bills[-1][1] if bills else None
            p["history"] = [[str(d), v] for d, v in sp if d >= today - timedelta(days=400)]
        out[f"m{tenor}"] = p
    m12 = out.get("m12")
    verdict = (m12 or {}).get("verdict", "unknown")
    if m12 and m12.get("usual_bp") is not None:
        diff = m12["excess_bp"]
        text = (f"The 12-month T-bill ({m12['yield']:.2f}%, {m12['date']}) is {m12['spread_bp']:+.0f} bp from the policy rate in force that day; "
                f"over the year before it was usually {m12['usual_bp']:+.0f} bp, so {abs(diff):.0f} bp {'more' if diff >= 0 else 'less'} than usual: "
                f"{VERDICT_WORDS[verdict]}.")
        if m12["settling"]:
            text += f" (Read as the market settling after the {last_change[0]:%d %b} change, not as the next move.)"
        if m12["stale"]:
            text += " The last auction is over three weeks old."
    elif m12:
        text = "Fewer than 8 auctions stored for the year before: the bill pricing shows once more auctions are read."
    else:
        text = "No 12-month T-bill auctions stored yet."
    out.update(verdict=verdict, words=VERDICT_WORDS[verdict], text=text, threshold_bp=cfg()["pricing_bp"])
    return out


# ---------------------------------------------------------------- inflation and the real rate
def inflation(s: Session, today: date | None = None) -> dict[str, Any] | None:
    c = cfg()
    today = today or date.today()
    cpi = L.series(s, L.CPI)
    if not cpi:
        return None
    d, v = cpi[-1]
    three = L.value_on_or_before(s, L.CPI, d - timedelta(days=85))
    opr = L.value_on_or_before(s, L.OPR, today)
    target, band = float(c["inflation_target"]), float(c["inflation_band"])
    zone = "above" if v > target + band else "below" if v < target - band else "inside"
    move = None if not three or three[0] >= d else round(v - three[1], 2)
    trend = None if move is None else "rising" if move >= 0.5 else "falling" if move <= -0.5 else "steady"
    real = None if opr is None else round(opr[1] - v, 2)
    words = {"above": f"above the {target - band:g}–{target + band:g}% band", "below": f"below the {target - band:g}–{target + band:g}% band",
             "inside": f"inside the {target - band:g}–{target + band:g}% band"}[zone]
    text = (f"CCPI inflation {v:.1f}% ({d:%b %Y}): {v - target:+.1f} pp from CBSL's {target:g}% target, {words}"
            + (f", {trend} ({move:+.1f} pp in 3 months)" if trend else "") + "."
            + (f" Real policy rate {real:+.2f}%: {'money is still tight in real terms' if real > 0 else 'inflation is above the policy rate, so real rates are negative'}."
               if real is not None else ""))
    return {"value": v, "date": str(d), "target": target, "band": band, "zone": zone, "gap_pp": round(v - target, 2), "move_3m": move,
            "trend": trend, "real_rate": real, "opr": opr[1] if opr else None, "text": text,
            "history": [[str(a), b] for a, b in cpi if a >= today - timedelta(days=760)]}


# ---------------------------------------------------------------- the stance
def stance_from(last_dec: dict[str, Any] | None, verdict: str | None, y5_month_bp: float | None, infl: dict[str, Any] | None,
                today: date, c: dict[str, Any] | None = None) -> dict[str, Any]:
    """last_dec: {date, change_bp}. Each part scores +1 (tighter), -1 (easier) or 0; total >= 2 Tightening, <= -2 Easing."""
    c = c or cfg()
    parts = []
    if last_dec and last_dec.get("change_bp"):
        days = (today - last_dec["date"]).days
        ch = last_dec["change_bp"]
        recent = days <= int(c["decision_recent_days"])
        parts.append({"factor": "Last decision", "sign": (1 if ch > 0 else -1) if recent else 0,
                      "text": f"CBSL {'raised' if ch > 0 else 'cut'} the policy rate {abs(ch)} bp on {last_dec['date']:%d %b %Y} ({days} days ago)"
                              + ("" if recent else ": too long ago to count")})
    elif last_dec:
        parts.append({"factor": "Last decision", "sign": 0, "text": f"CBSL held the policy rate on {last_dec['date']:%d %b %Y}"})
    if verdict and verdict != "unknown":
        parts.append({"factor": "Bill market", "sign": {"hike": 1, "cut": -1}.get(verdict, 0), "text": f"12-month T-bill: {VERDICT_WORDS[verdict]}"})
    if y5_month_bp is not None:
        th = float(c["y5_move_bp"])
        parts.append({"factor": "Bond yields", "sign": 1 if y5_month_bp >= th else -1 if y5_month_bp <= -th else 0,
                      "text": f"the 5-year yield moved {y5_month_bp:+.0f} bp in a month" + ("" if abs(y5_month_bp) >= th else f" (under ±{th:g} bp: no signal)")})
    if infl:
        sign = 1 if infl["zone"] == "above" and infl.get("trend") != "falling" else -1 if infl["zone"] == "below" and infl.get("trend") != "rising" else 0
        parts.append({"factor": "Inflation", "sign": sign,
                      "text": f"CCPI {infl['value']:.1f}% is {infl['zone']} the {infl['target'] - infl['band']:g}–{infl['target'] + infl['band']:g}% band"
                              + (f" and {infl['trend']}" if infl.get("trend") else "")})
    score = sum(p["sign"] for p in parts)
    label = "Tightening" if score >= 2 else "Easing" if score <= -2 else "On hold"
    lean = None if label != "On hold" or score == 0 else ("leaning tighter" if score > 0 else "leaning easier")
    return {"label": label, "score": score, "lean": lean, "parts": parts}


def _y5_month(s: Session) -> float | None:
    now = L.last(s, L.BENCH[5])
    if not now:
        return None
    then = L.value_on_or_before(s, L.BENCH[5], now[0] - timedelta(days=30))
    return None if not then or (now[0] - then[0]).days < 20 else round((now[1] - then[1]) * 100, 1)


def _study_after(kind: str, h: str = "60") -> dict[str, Any] | None:
    from .rates_study import saved
    cell = ((((saved() or {}).get("by_kind") or {}).get(kind) or {}).get("^ASPI") or {}).get(h)
    return cell if cell and cell.get("n") else None


def stance(s: Session, today: date | None = None, verdict: str | None = None, infl: dict[str, Any] | None = None) -> dict[str, Any]:
    today = today or date.today()
    ld = L.last_decision(s)
    last = None
    if ld:
        last = {"date": ld.date, "change_bp": round((ld.actual - ld.previous) * 100) if ld.previous is not None else 0}
        if not last["change_bp"]:                       # a hold: the stance counts the last actual change
            for e in L.decisions_since(s, ld.date - timedelta(days=int(cfg()["decision_recent_days"]))):
                last = e
    out = stance_from(last, verdict, _y5_month(s), infl, today)
    kind = {"Tightening": "hike", "Easing": "cut"}.get(out["label"], "hold")
    cell = _study_after(kind)
    if cell:
        out["history"] = {"kind": kind, "n": cell["n"], "median": cell["median"], "up": cell.get("up"), "few": cell.get("few"),
                          "text": f"After past {kind}s ({cell['n']}), the ASPI's median change 60 sessions later was {cell['median'] * 100:+.1f}%"
                                  f" and it was higher {round((cell.get('up') or 0) * 100)}% of the time" + (" (few cases)" if cell.get("few") else "") + "."}
    return out


def preview(s: Session, today: date | None = None) -> dict[str, Any] | None:
    """The next decision with what the bills price, inflation and the stance (the RATES card and the day-before alert)."""
    today = today or date.today()
    nxt = L.next_decision(s, today)
    if nxt is None:
        return None
    pr = pricing(s, today, prev=signal_state(s).get("pricing"))
    infl = inflation(s, today)
    st = stance(s, today, pr["verdict"], infl)
    cur = L.last(s, L.OPR)
    bits = [f"bills: {pr['words']}"]
    if infl:
        bits.append(f"CCPI {infl['value']:.1f}% vs the {infl['target']:g}% target")
    bits.append(f"stance: {st['label']}" + (f" ({st['lean']})" if st.get("lean") else ""))
    return {"date": str(nxt.date), "days": (nxt.date - today).days, "forecast": nxt.forecast, "now": cur[1] if cur else None,
            "verdict": pr["verdict"], "stance": st["label"], "text": "; ".join(bits) + "."}


# ---------------------------------------------------------------- shares vs T-bills
def gap_from(pe: float | None, dy: float | None, bill: float | None, c: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Earnings yield (100 / P/E) and after-tax dividend yield against the after-tax T-bill, in % points."""
    c = c or cfg()
    if bill is None or not pe or pe <= 0:
        return None
    bill_net = bill * (1 - float(c["tbill_tax_pct"]) / 100)
    ey = 100 / pe
    dy_net = None if dy is None else dy * (1 - float(c["dividend_tax_pct"]) / 100)
    return {"pe": pe, "earnings_yield": round(ey, 2), "dividend_yield": dy, "dividend_yield_net": _r(dy_net), "bill": bill,
            "bill_net": round(bill_net, 2), "gap_pp": round(ey - bill_net, 2), "dy_gap_pp": None if dy_net is None else round(dy_net - bill_net, 2)}


def gap_now(s: Session) -> dict[str, Any] | None:
    md = s.scalar(select(MarketDaily).where(MarketDaily.per.is_not(None)).order_by(MarketDaily.date.desc()).limit(1))
    b = _bill(s)
    return gap_from(md.per, md.dy, b[1][1], cfg()) if md and b else None


def _bill(s: Session, d: date | None = None) -> tuple[str, tuple[date, float]] | None:
    """The 12-month T-bill on or before `d` (falling back to the 6- and 3-month bills when the 12-month isn't stored)."""
    from .quant.rates import TBILL
    for label, code in (("12-month", L.BILLS[12]), ("6-month", L.BILLS[6]), ("3-month", L.BILLS[3]), ("3-month", TBILL)):
        v = L.value_on_or_before(s, code, d) if d else L.last(s, code)
        if v and (d is None or (d - v[0]).days <= 45):
            return label, v
    return None


def portfolio_yield(s: Session, uid: str, today: date) -> dict[str, Any] | None:
    from .analysis.earnings import _dividends_12m
    rows = list(s.scalars(select(Position).where(Position.user_id == uid, Position.closed.is_(False))))
    if not rows:
        return None
    value = income = 0.0
    held: dict[str, int] = {}
    for p in rows:
        held[p.symbol] = held.get(p.symbol, 0) + int(p.quantity or 0)
    each = []
    for sym, qty in held.items():
        px = s.scalar(select(MarketClose.close).where(MarketClose.symbol == sym).order_by(MarketClose.date.desc()).limit(1))
        if not px or qty <= 0:
            continue
        dps = _dividends_12m(s, sym, today) or 0.0
        value += qty * px
        income += qty * dps
        each.append({"symbol": sym, "yield": round(dps / px * 100, 2) if px else None})
    if value <= 0:
        return None
    return {"yield": round(income / value * 100, 2), "value": round(value), "income": round(income), "stocks": sorted(each, key=lambda x: -(x["yield"] or 0))}


def vs_bills(s: Session, uid: str | None = None, today: date | None = None) -> dict[str, Any]:
    c = cfg()
    today = today or date.today()
    md = s.scalar(select(MarketDaily).where(MarketDaily.per.is_not(None)).order_by(MarketDaily.date.desc()).limit(1))
    pe, dy, pe_src, pe_date = (md.per, md.dy, "the CSE's market P/E", md.date) if md else (None, None, None, None)
    if pe is None:
        from .analysis.earnings import market_peers
        pe, pe_src, pe_date = market_peers(s).get("market_median"), "the median P/E of companies with four checked quarters", today
    b = _bill(s)
    now = gap_from(pe, dy, b[1][1] if b else None, c)
    out: dict[str, Any] = {"now": now, "pe_source": pe_src, "pe_date": str(pe_date) if pe_date else None,
                           "bill_label": b[0] if b else None, "bill_date": str(b[1][0]) if b else None,
                           "tbill_tax_pct": c["tbill_tax_pct"], "dividend_tax_pct": c["dividend_tax_pct"]}
    if now:
        g = now["gap_pp"]
        out["text"] = (f"Shares earn {now['earnings_yield']:.1f}% a year (1 ÷ the market P/E of {pe:.1f}) against {now['bill_net']:.2f}% on the "
                       f"{b[0]} T-bill" + (" after tax" if c["tbill_tax_pct"] else " (tax-free for individuals)") + ": "
                       + (f"shares pay {g:.1f} pp more." if g > 0 else f"T-bills pay {-g:.1f} pp more, with no risk." if g < 0 else "about the same."))
    hist = []
    for d, per, dyv in s.execute(select(MarketDaily.date, MarketDaily.per, MarketDaily.dy).where(MarketDaily.per.is_not(None)).order_by(MarketDaily.date)):
        bb = _bill(s, d)
        g = gap_from(per, dyv, bb[1][1] if bb else None, c)
        if g:
            hist.append([str(d), g["gap_pp"], g["earnings_yield"], g["bill_net"]])
    out["history"] = hist
    since = date(2024, 1, 1)
    out["aspi"] = [[str(d), v] for d, v in s.execute(select(MarketDaily.date, MarketDaily.aspi).where(MarketDaily.date >= since, MarketDaily.aspi.is_not(None))
                                                      .order_by(MarketDaily.date))]
    from .quant.rates import TBILL
    out["bills"] = {"lk_tb12m": [[str(d), v] for d, v in L.series(s, L.BILLS[12], since)],
                    "lk_tbill_3m": [[str(d), v] for d, v in L.series(s, TBILL, since)]}
    if uid:
        p = portfolio_yield(s, uid, today)
        if p:
            blr = L.last(s, "lk_blr")
            p["blr"] = blr[1] if blr else None
            p["dividend_net"] = round(p["yield"] * (1 - float(c["dividend_tax_pct"]) / 100), 2)
            p["vs_bill_pp"] = None if not now else round(p["dividend_net"] - now["bill_net"], 2)
        out["portfolio"] = p
    return out


# ---------------------------------------------------------------- auctions
def auction_rows(s: Session, since: date | None = None) -> list[dict[str, Any]]:
    q = select(BillAuction).order_by(BillAuction.date)
    if since:
        q = q.where(BillAuction.date >= since)
    by: dict[date, dict[str, Any]] = {}
    for r in s.scalars(q):
        a = by.setdefault(r.date, {"date": str(r.date), "tenors": {}, "offered": None, "sold": None, "ratio": None})
        if r.tenor == 0:
            a["offered"], a["sold"] = r.offered_bn, r.sold_bn
        else:
            a["tenors"][str(r.tenor)] = {"yield": r.yield_pct, "change_bp": r.change_bp, "offered": r.offered_bn, "sold": r.sold_bn}
    for a in by.values():
        if a["offered"] and a["sold"] is not None:
            a["ratio"] = round(a["sold"] / a["offered"], 3)
    return list(by.values())


def after_weak(rows: list[dict[str, Any]], weak: float) -> dict[str, Any]:
    """What the 12-month yield did from each auction to the next one, after weak and after normal demand (bp)."""
    out: dict[str, list[float]] = {"weak": [], "normal": []}
    for a, b in zip(rows, rows[1:]):
        y0, y1 = (a["tenors"].get("12") or {}).get("yield"), (b["tenors"].get("12") or {}).get("yield")
        if a["ratio"] is None or y0 is None or y1 is None:
            continue
        out["weak" if a["ratio"] < weak else "normal"].append(round((y1 - y0) * 100, 1))
    return {k: {"n": len(v), "median_bp": statistics.median(v) if v else None, "up": (sum(x > 0 for x in v) / len(v)) if v else None}
            for k, v in out.items()}


def auctions(s: Session, today: date | None = None) -> dict[str, Any]:
    c = cfg()
    today = today or date.today()
    weak = float(c["auction_weak_pct"]) / 100
    every = auction_rows(s)
    recent = [a for a in every if a["date"] >= str(today - timedelta(days=190))]
    last = next((a for a in reversed(every) if a["ratio"] is not None), None)
    text = None
    if last:
        text = (f"Last auction {last['date']}: {last['sold']:.1f} bn sold of {last['offered']:.0f} bn offered ({last['ratio'] * 100:.0f}%)"
                + (": weak demand. Weak auctions usually mean the government has to pay more, so yields tend to rise." if last["ratio"] < weak
                   else ": demand covered the offer." if last["ratio"] >= 1 else "."))
    return {"rows": recent, "last": last, "weak_pct": c["auction_weak_pct"], "after": after_weak(every, weak), "text": text, "n_all": len(every)}


# ---------------------------------------------------------------- monthly credit, money, reserves
def _yoy(pts: list[tuple[date, float]]) -> list[tuple[date, float]]:
    by = {(d.year, d.month): v for d, v in pts}
    return [(d, round((v / by[(d.year - 1, d.month)] - 1) * 100, 2)) for d, v in pts if by.get((d.year - 1, d.month))]


def monthly(s: Session, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    since = today - timedelta(days=365 * 6)
    blr = L.series(s, "lk_blr", since)
    psc = _yoy(L.series(s, "lk_psc", since))
    m2 = _yoy(L.series(s, "lk_m2", since))
    fer = [(d, round(v / 1e9, 3)) for d, v in L.series(s, "lk_fer", since)]

    def card(pts: list[tuple[date, float]], label: str, unit: str, what: str) -> dict[str, Any] | None:
        if not pts:
            return None
        d, v = pts[-1]
        back = next((x for x in reversed(pts) if (d - x[0]).days >= 85), None)
        return {"label": label, "unit": unit, "value": v, "date": str(d), "change_3m": None if not back else round(v - back[1], 2),
                "what": what, "points": [[str(a), b] for a, b in pts if a >= today - timedelta(days=760)]}

    out = {"blr": card(blr, "Bank lending rate (AWPR-type average)", "%", "what banks charge borrowers on average; follows the policy rate with a lag"),
           "psc": card(psc, "Private-sector credit growth", "% a year", "how fast bank loans to businesses and households grow"),
           "m2": card(m2, "Money supply (M2) growth", "% a year", "broad money; fast growth can feed inflation later"),
           "fer": card(fer, "Foreign reserves", "USD bn", "the central bank's buffer for the rupee and imports")}
    notes = []
    if out["psc"] and out["m2"] and out["psc"]["value"] > out["m2"]["value"]:
        notes.append(f"Credit is growing faster than money ({out['psc']['value']:.1f}% vs {out['m2']['value']:.1f}% a year): rising credit demand, "
                     "one of the things CBSL watches before tightening.")
    if out["fer"] and out["fer"]["change_3m"] is not None and out["fer"]["change_3m"] <= -0.3:
        notes.append(f"Reserves fell {abs(out['fer']['change_3m']):.2f} bn USD in 3 months: watch the rupee.")
    out["notes"] = notes
    return out


# ---------------------------------------------------------------- signal state (rates_alerts.signals keeps it)
def signal_state(s: Session) -> dict[str, Any]:
    p = s.get(Preference, STATE_KEY)
    return dict(p.value) if p and isinstance(p.value, dict) else {}


def outlook(s: Session, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    pr = pricing(s, today, prev=signal_state(s).get("pricing"))
    infl = inflation(s, today)
    return {"pricing": pr, "inflation": infl, "stance": stance(s, today, pr["verdict"], infl), "preview": preview(s, today)}
