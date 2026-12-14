"""ECO, the Sri Lanka economy page (Phase E): one tile per headline figure, and the measured links between macro moves
and the CSE, each with its n and its caveat. Read-only: everything here is already stored by lk_rates, lk_econ,
admin_prices, lk_imf, lk_isb, lk_ratings, instruments and the studies. Display only."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import MacroDaily, RateEvent


def _pts(s: Session, code: str, since: date | None = None) -> list[tuple[date, float]]:
    q = select(MacroDaily.date, MacroDaily.close).where(MacroDaily.code == code)
    if since:
        q = q.where(MacroDaily.date >= since)
    return [(d, float(v)) for d, v in s.execute(q.order_by(MacroDaily.date))]


def _num(v: float, dp: int) -> str:
    return f"{v:,.{dp}f}"


def tile(tid: str, label: str, pts: list[tuple[date, float]], *, unit: str = "", dp: int = 2, to: str = "/rates", scale: float = 1.0,
         spark_n: int = 24, change_as: str = "diff", prefix: str = "", note: str = "", good_up: bool | None = None) -> dict[str, Any]:
    """A figure, its change on the one before (points, or % for prices), its date and a sparkline. `good_up`: whether a
    rise is good news for the economy (green) - None leaves the change uncoloured."""
    if not pts:
        return {"id": tid, "label": label, "value": None, "text": "–", "to": to, "note": note or "not loaded yet", "spark": []}
    vals = [v * scale for _, v in pts]
    last, prev = vals[-1], (vals[-2] if len(vals) > 1 else None)
    ch = None if prev is None else (last - prev if change_as == "diff" else (last / prev - 1) * 100 if prev else None)
    ch_text = None if ch is None else (f"{ch:+.{dp}f}{unit}" if change_as == "diff" else f"{ch:+.2f}%")
    tone = None if ch is None or good_up is None or abs(ch) < 1e-9 else ("good" if (ch > 0) == good_up else "bad")
    return {"id": tid, "label": label, "value": round(last, 4), "text": f"{prefix}{_num(last, dp)}{unit}", "date": pts[-1][0].isoformat(),
            "change": None if ch is None else round(ch, 4), "change_text": ch_text, "tone": tone, "to": to, "note": note,
            "spark": [round(v, 4) for v in vals[-spark_n:]]}


def _steps(pts: list[tuple[date, float]]) -> list[tuple[date, float]]:
    """A daily step series (the policy rate) -> the points where it changed."""
    out: list[tuple[date, float]] = []
    for d, v in pts:
        if not out or abs(v - out[-1][1]) > 1e-9:
            out.append((d, v))
    return out


def tiles(s: Session, today: date | None = None) -> list[dict[str, Any]]:
    from . import admin_prices, econ_api, instruments, lk_imf, lk_isb, lk_rates, lk_ratings
    today = today or date.today()
    out = []
    opr = _steps(lk_rates.series(s, lk_rates.OPR))
    t = tile("opr", "CBSL policy rate", opr, unit="%", dp=2, note="the overnight policy rate; change at the last move")
    if opr:
        t["date"] = opr[-1][0].isoformat()
        t["note"] = f"last moved {opr[-1][0]:%d %b %Y}"
    out.append(t)
    cpi = tile("cpi", "Inflation (Colombo CPI)", lk_rates.series(s, lk_rates.CPI), unit="%", dp=1, good_up=False)
    core = _pts(s, "lk_core_cpi")
    if core:
        cpi["note"] = f"core {core[-1][1]:.1f}% ({core[-1][0]:%b %Y})"
    out.append(cpi)
    out.append(tile("gdp", "GDP growth", _pts(s, "lk_gdp_yy"), unit="%", dp=1, good_up=True, note="on the same quarter a year before"))
    out.append(tile("reserves", "Foreign reserves", _pts(s, "lk_fer"), unit=" US$ bn", dp=2, scale=1e-9, good_up=True, note="gross official reserves (CBSL)"))
    fx = instruments.closes(s, "USDLKR")
    fx_pts = [(date.fromisoformat(d), v) for d, v in fx[-60:]]
    out.append(tile("usdlkr", "US dollar / rupee", fx_pts, dp=2, to="/sec/USDLKR", spark_n=60, change_as="pct", good_up=False,
                    note="a rise is a weaker rupee"))
    out.append(tile("tbill", "12-month T-bill", lk_rates.series(s, lk_rates.BILLS[12]), unit="%", dp=2, note="weekly auction yield"))
    v = lk_isb.view(s, today)
    ix = v.get("index")
    isb = {"id": "isb", "label": "Dollar bonds (ISB index)", "value": None, "text": "–", "to": "/rates#isb", "note": "not loaded yet", "spark": []}
    if ix:
        isb.update(value=ix["level"], text=f"{ix['level']:.1f}", date=v["asof"], change=ix["day_pts"], change_text=f"{ix['day_pts']:+.2f} pts",
                   tone=None if abs(ix["day_pts"]) < 1e-9 else ("good" if ix["day_pts"] > 0 else "bad"),
                   note=f"average of {ix['n']} bonds; 1 month {ix['m1_pct']:+.1f}%" if ix.get("m1_pct") is not None else f"average of {ix['n']} bonds",
                   spark=[p["level"] for p in ix["points"][-60:]])
    out.append(isb)
    rl = lk_ratings.view(s)["latest"]
    out.append({"id": "rating", "label": "Credit rating", "value": None, "to": "/rates",
                "text": " · ".join(f"{r['agency']} {r['rating']}" for r in rl) if rl else "–",
                "date": max((r["date"] for r in rl), default=None),
                "note": "; ".join(f"{r['agency']} outlook {r['outlook']}" for r in rl if r.get("outlook")) or ("foreign-currency ratings" if rl else "none stored yet"),
                "spark": []})
    st = lk_imf.status(s, today)
    nx = st.get("next")
    lb = st["last"].get("imf_board")
    out.append({"id": "imf", "label": "IMF programme", "value": None, "to": "/rates#imf", "text": st.get("stage") or "–",
                "date": lb["date"] if lb else None,
                "note": " · ".join(x for x in ((f"last approval US${lb['amount']:,.0f}mn" if lb and lb.get("amount") else ""),
                                               (f"next review {nx['date']} ({nx['basis']})" if nx else "")) if x) or "nothing stored yet",
                "spark": []})
    petrol = _pts(s, "lk_petrol92")
    fuel = s.scalar(select(RateEvent).where(RateEvent.kind == "fuel", RateEvent.id.like("%:petrol92")).order_by(RateEvent.date.desc()).limit(1))
    pt = tile("petrol", "Petrol 92", petrol, dp=0, prefix="Rs ", good_up=False)
    if fuel is not None:
        ch = float(fuel.actual or 0)
        if not petrol:
            pt.update(text=f"{'−' if ch < 0 else '+'}Rs {abs(ch):.0f}" if ch else "no change", value=ch, date=fuel.date.isoformat())
        pt.update(change=ch, change_text=(f"{ch:+.0f} Rs" if ch else "no change"), tone=None if not ch else ("good" if ch < 0 else "bad"),
                  note=f"last revision {fuel.date:%d %b}; next expected {admin_prices.next_fuel_review(today):%d %b}")
    out.append(pt)
    out.append(tile("liquidity", "Excess liquidity", _pts(s, "lk_liq", today - timedelta(days=730)), unit=" bn", prefix="Rs ", dp=0,
                    note="as EconomyNext reports it (irregular)"))
    val = econ_api.valuation(s)
    sp = [(date.fromisoformat(p["date"]), p["spread"]) for p in val["points"]]
    ey = tile("ey", "Shares vs the 12-month bill", sp, unit=" pp", dp=2, to="/sec/ASPI", spark_n=60,
              note="ASPI earnings yield minus the T-bill: negative = the bill pays more")
    if val.get("last"):
        ey["text"] = f"{val['last']['ey']:.1f}% vs {val['last']['tbill']:.2f}%"
    out.append(ey)
    return out


# ---------------------------------------------------------------- what has moved the CSE
VERDICT = {"none": "no link", "weak": "only over the whole period (weak)", "one_half": "only in one half of the years", "held": "held in both halves"}
NAME = {"ndx": "Nasdaq-100", "spx": "S&P 500", "usdlkr": "US dollar / rupee", "nifty": "India's Nifty 50", "brent": "Brent crude", "gold": "Gold"}


def links() -> dict[str, Any]:
    """The measured links, from the studies already saved (macro_study, rates_study, factor_links), with n and caveat."""
    from . import factor_links, macro, rates_study
    out: dict[str, Any] = {"series": [], "events": [], "rates": [], "factors": [],
                           "note": "Measured on past prices. 'Both halves' means the link held in 2013-19 and in 2020-26 separately; a "
                                   "link that held in one half only is weak. None of these is a buy or sell signal."}
    js = macro.links() or {}
    for k, row in (js.get("series") or {}).items():
        out["series"].append({"key": k, "name": NAME.get(k, k), "together": row.get("verdict_together"), "together_words": VERDICT.get(row.get("verdict_together") or "", row.get("verdict_together")),
                              "ahead": row.get("verdict"), "ahead_words": VERDICT.get(row.get("verdict") or "", row.get("verdict")),
                              "text": row.get("verdict_text"), "to": f"/sec/{ {'ndx': 'NDX', 'spx': 'SPX', 'usdlkr': 'USDLKR', 'nifty': 'NIFTY', 'brent': 'BRENT', 'gold': 'GOLD'}.get(k, k.upper())}"})
    out["period"] = js.get("period")
    ev = js.get("events") or {}
    us = ev.get("us_down_2")
    if us and us.get("n"):
        out["events"].append({"key": "us_down_2", "label": "US market fell 2% or more", "n": us["n"],
                              "text": f"The next CSE session averaged {us['next_mean']:+.2f}% and fell on {us['next_down_pct']:.0f}% of them "
                                      f"(all days: {us['base_mean']:+.2f}%, down {us['base_down_pct']:.0f}%)"
                                      + (f"; 2013-19 {us['mean_2013_19']:+.2f}% (n {us['n_2013_19']}), 2020-26 {us['mean_2020_26']:+.2f}% (n {us['n_2020_26']})"
                                         if us.get("mean_2013_19") is not None else "") + "."})
    avg = ev.get("avg_week")
    for key, lab in (("brent_week_up_8", "Brent up 8% or more in a week"), ("brent_week_down_8", "Brent down 8% or more in a week")):
        e = ev.get(key)
        if e and e.get("n"):
            out["events"].append({"key": key, "label": lab, "n": e["n"],
                                  "text": f"The ASPI that week {e['same_week']:+.2f}%, the next week {e['next_week']:+.2f}%"
                                          + (f" (an average week {avg:+.2f}%)" if isinstance(avg, (int, float)) else "") + "."})
    rs = rates_study.saved() or {}
    for kind, lab in (("hike", "CBSL raised the policy rate"), ("cut", "CBSL cut the policy rate")):
        a = ((rs.get("by_kind") or {}).get(kind) or {}).get("^ASPI") or {}
        r20 = a.get("20") or {}
        if r20.get("n"):
            out["rates"].append({"key": kind, "label": lab, "n": r20["n"],
                                 "text": f"20 sessions later the ASPI was {r20['median'] * 100:+.1f}% (median), up in {r20['up'] * 100:.0f}% of cases"
                                         + (" (few cases)" if r20.get("few") else "") + "."})
    fl = factor_links.saved() or {}
    for k, f in (fl.get("factors") or {}).items():
        c = (fl.get("links") or {}).get(k) or {}
        if c.get("tested"):
            out["factors"].append({"key": k, "label": f["label"], "clear": c["clear"], "tested": c["tested"], "chance": c.get("chance"),
                                   "text": f"a clear link in {c['clear']} of {c['tested']} stocks (about {c.get('chance', 0):g} expected by chance)"})
    return out


# ---------------------------------------------------------------- the morning brief's economy line
def brief_line(s: Session, today: date) -> str | None:
    """Yesterday's (and the weekend's) releases with their surprise, IMF events and fuel / power changes: one line."""
    from . import lk_imf, releases
    since = today - timedelta(days=3 if today.weekday() == 0 else 1)
    bits: list[str] = []
    for r in releases.recent(s, days=4, today=today):
        if since.isoformat() <= r["date"] < today.isoformat():
            exp = "" if r["expected"] is None else (f", expected {r['expected']:g}" if r["basis"] == "consensus" else f", previous {r['expected']:g}")
            size = f" ({r['size']} surprise)" if r.get("size") in ("big", "notable") else ""
            bits.append(f"{r['label']} {r['actual']:g}{r['unit'] if r['unit'].startswith('%') else ''}{exp}{size}")
    for e in s.scalars(select(RateEvent).where(RateEvent.kind.in_(lk_imf.DONE_KINDS), RateEvent.date >= since, RateEvent.date < today)):
        amt = f" US${e.actual:,.0f}mn" if e.kind == "imf_board" and e.actual else ""
        bits.append(f"IMF {lk_imf.LABEL[e.kind].lower()}{amt}")
    for e in s.scalars(select(RateEvent).where(RateEvent.kind.in_(("fuel", "power")), RateEvent.date >= since, RateEvent.date < today)):
        ch = float(e.actual or 0)
        if e.kind == "fuel" and ch:
            bits.append(f"{e.title.split(':')[0]} {'−' if ch < 0 else '+'}Rs {abs(ch):.0f}")
        elif e.kind == "power":
            bits.append("electricity tariff " + ("unchanged" if not ch else f"{ch:+g}%"))
    seen, uniq = set(), []
    for b in bits:
        if b not in seen:
            seen.add(b)
            uniq.append(b)
    return ("Economy: " + "; ".join(uniq[:6]) + ".") if uniq else None
