"""The latest quarter's EPS from a CSE interim statement, read by anchoring on the company's known history.

Interim statements differ a lot (column order, Group / Company, quarter / cumulative, % columns, numbers printed before
the label by the PDF text layer). Guessing the layout from headers is fragile (see report_parser.py). Every statement,
however, prints each current figure next to the same figure a year earlier, and that earlier figure is already known
(TradingView's quarterly history, or statements read before). So:

- a (current, prior) number pair whose prior equals the same quarter last year is the 3-month Group figure: EPS = current;
- a pair whose prior equals the sum of last year's 2, 3 or 4 quarters is a 6, 9 or 12-month cumulative figure: the
  quarter = current - this fiscal year's earlier quarters (known);
- Company-only columns rarely match the Group history, so they drop out on their own.

When nothing matches (no history yet, or an unusual layout) the result is 'unverified' and never graded.
"""
from __future__ import annotations

import calendar
import re
from datetime import date
from typing import Any

EPS_LABEL = re.compile(r"(earn\w*|profit|loss|deficit)[\s/(),]*(\(?(loss|earnings?|profit|deficit)\)?[\s/()]*)?\s*per\s+(ordinary\s+)?share|\bEPS\b", re.I)
NOT_EPS = re.compile(r"net\s+assets?|dividends?\s+per|\bNAV\b|market\s+price|price\s+per\s+share|book\s+value|diluted\s*-\s*-", re.I)
NOTE = re.compile(r"\(?\bnotes?[\s.-]*\d+(\.\d+)*\)?", re.I)
# a lone dash followed by words is part of the label ("Basic Earnings Per Share - Rs. 0.28", "- From continuing operations"),
# not a nil figure: LWL's statements read as 0 because of it (14 Dec 2026)
LABEL_DASH = re.compile(r"(?<!\S)-(?=\s*\(?[A-Za-z])")
TOKEN = re.compile(r"(?<![\w.])\(?-?\d[\d,]*(?:\.\d+)?\)?%?(?![\w])|(?<!\S)-(?!\S)")


def month_end(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def q_back(d: date, n: int) -> date:
    """The quarter-end n quarters before d (n may be 0)."""
    k = d.year * 12 + (d.month - 1) - 3 * n
    return month_end(k // 12, k % 12 + 1)


def _num(tok: str) -> float | None:
    if tok == "-":
        return 0.0
    if tok.endswith("%"):
        return None
    neg = tok.startswith("(") or tok.startswith("-")
    try:
        v = float(tok.strip("()-").replace(",", ""))
    except ValueError:
        return None
    return -v if neg else v


def _tokens(line: str) -> list[float]:
    line = LABEL_DASH.sub(" ", NOTE.sub(" ", line))
    out = []
    for m in TOKEN.finditer(line):
        t = m.group(0)
        if re.fullmatch(r"(19|20)\d\d", t):          # a year in a header, not a figure
            continue
        v = _num(t)
        if v is not None:
            out.append(v)
    return out


def eps_rows(text: str) -> list[tuple[str, list[float]]]:
    """Every EPS-looking row with its numbers (numbers on the next lines are joined when the label line has none)."""
    lines = [ln.strip() for ln in text.splitlines()]
    rows = []
    for i, ln in enumerate(lines):
        if not EPS_LABEL.search(ln) or NOT_EPS.search(ln) or len(ln) > 260:
            continue
        nums = _tokens(ln)
        ev = ln
        j, seen = i + 1, 0
        vertical = not nums                     # figures printed one per line under the label (LWL, Mar 2026)
        # blank lines don't count; a vertical block is read to its end (up to 12 figures), else up to 2 figures
        while j < min(len(lines), i + 40) and seen < (14 if vertical else 3):
            nxt = lines[j]
            j += 1
            if not nxt:
                continue
            seen += 1
            if NOT_EPS.search(nxt) or nxt.startswith("==="):
                break
            more = _tokens(nxt)
            if more:
                nums += more
                ev += " | " + nxt
            if len(nums) >= (12 if vertical else 2) or (vertical and len(nums) >= 2 and not more and re.search(r"[A-Za-z]{3,}", nxt)):
                break
        if len(nums) >= 2:
            rows.append((ev[:240], nums))
        # a "Basic ... / Diluted ..." pair under one heading: the next line may be its own row
        for k in range(i + 1, min(len(lines), i + 3)):
            if re.match(r"^(basic|diluted)\b", lines[k], re.I) and not NOT_EPS.search(lines[k]):
                more = _tokens(lines[k])
                if len(more) >= 2:
                    rows.append((lines[k][:240], more))
    return rows


def _close(x: float, ref: float) -> bool:
    if abs(ref) < 0.05:                       # tiny EPS: only an exact match (to the cent) counts
        return abs(x - ref) <= 0.005
    return abs(x - ref) <= max(0.006 * abs(ref), 0.0101)


def read_quarter_eps(text: str, period: date, history: dict[date, float], ytd_only: bool = False) -> dict[str, Any]:
    """EPS for the quarter ending `period`. `history`: known quarterly EPS by quarter-end (the period itself excluded).
    `ytd_only`: the statement prints only year-to-date columns (e.g. six months, no three-month column), so a figure is
    never taken as the quarter's own: only a year-to-date figure less the year's earlier quarters counts.

    Returns {status: verified | unverified | no_eps | unreadable, eps, basis, prior (same quarter last year), evidence,
    agree (how many independent columns gave the same number), candidates, ytd_eps / ytd_months when the statement's
    year-to-date EPS was recognised}."""
    if len(text) < 2000:
        return {"status": "unreadable", "eps": None, "basis": None, "prior": history.get(q_back(period, 4)), "evidence": None, "agree": 0}
    rows = eps_rows(text)
    if not rows:
        return {"status": "no_eps", "eps": None, "basis": None, "prior": history.get(q_back(period, 4)), "evidence": None, "agree": 0}
    prior = history.get(q_back(period, 4))
    found: list[dict[str, Any]] = []
    ytds: list[dict[str, Any]] = []            # year-to-date EPS recognised by last year's matching total (this year's earlier quarters may be unknown)
    order = 0
    for ev, nums in rows:
        for gap in (1, 2):
            for i in range(len(nums) - gap):
                order += 1
                cur, pv = nums[i], nums[i + gap]
                if prior is not None and _close(pv, prior):
                    found.append({"eps": round(cur, 4), "kind": "quarter", "basis": "3-month column", "gap": gap, "order": order, "evidence": ev})
                for k in (2, 3, 4):
                    last = [history.get(q_back(period, 4 + j)) for j in range(k)]
                    now = [history.get(q_back(period, j)) for j in range(1, k)]
                    if None in last:
                        continue
                    if None in now:
                        if abs(sum(last)) >= 0.05 and _close(pv, sum(last)):
                            ytds.append({"cumulative": round(cur, 4), "months": 3 * k, "order": order})
                        continue
                    if abs(sum(last)) >= 0.05 and _close(pv, sum(last)):
                        found.append({"eps": round(cur - sum(now), 4), "kind": "derived", "basis": f"{3 * k}-month figure less earlier quarters",
                                      "gap": gap, "order": order, "evidence": ev, "cumulative": round(cur, 4)})
    if ytd_only:
        found = [f for f in found if f["kind"] == "derived"]
    if not found:
        if ytd_only:
            return {"status": "no_eps", "eps": None, "basis": None, "prior": prior, "evidence": rows[0][0], "agree": 0,
                    "note": "the statement gives only year-to-date figures and the year's earlier quarters are not known yet"}
        adj = _adjusted(rows, history, period, prior)
        if adj:
            return {"status": "verified", "eps": adj["eps"], "basis": "3-month column (earlier EPS since adjusted for a share issue)",
                    "prior": prior, "evidence": adj["evidence"], "agree": 2, "candidates": [adj["eps"]],
                    "note": f"the statement's earlier EPS figures are {adj['factor']:.3f}x the known ones (adjusted since for a rights / bonus issue)",
                    "ytd_eps": adj["ytd"], "ytd_months": adj["ytd_months"]}
        return _fallback(rows, history, period, prior)
    # The statement's own 3-month column is the authority; a cumulative figure minus earlier quarters leans on history
    # that may since have been restated, so it only confirms (or stands in when no 3-month column matched).
    # Values within a cent / 1% are the same figure (Group and Company columns of a one-company group, or rounding).
    quarter = [f for f in found if f["kind"] == "quarter"]
    derived = [f for f in found if f["kind"] == "derived"]
    groups = _cluster(quarter or derived)

    def score(g: list[dict[str, Any]]) -> tuple:
        # one vote per printed row (a value matched at two spacings in the same row is one finding, not two)
        rows_ = len({x["evidence"] for x in g})
        support = len({d["evidence"] for d in derived if quarter and _same(d["eps"], g[0]["eps"])})
        return (-(2 * rows_ + support), min(x["gap"] for x in g), min(x["order"] for x in g))
    groups.sort(key=score)
    best = groups[0]
    pick = min(best, key=lambda x: x["order"])
    conflict = len(groups) > 1 and score(groups[1])[0] <= score(best)[0]
    notes = []
    if conflict:
        notes.append("columns disagree: " + ", ".join(f"{min(g, key=lambda x: x['order'])['eps']:g}" for g in groups[:3]))
    if quarter and derived and not any(_same(d["eps"], pick["eps"]) for d in derived):
        alt = derived[0]
        notes.append(f"the {alt['basis'].split(' ')[0]} figure implies {alt['eps']:g}: an earlier quarter may have been restated")
    agree = len({x["evidence"] for x in best}) + len({d["evidence"] for d in derived if quarter and _same(d["eps"], pick["eps"])})
    tiny = abs(pick["eps"]) < 0.05 and (prior is None or abs(prior) < 0.05)
    if tiny:
        notes.append("figures too small (under 5 cents) to confirm the column")
    out = {"status": "unverified" if conflict or tiny else "verified", "eps": pick["eps"], "basis": pick["basis"], "prior": prior,
           "evidence": pick["evidence"], "agree": agree, "candidates": [min(g, key=lambda x: x["order"])["eps"] for g in groups[:4]]}
    if "cumulative" in pick:
        out["cumulative"] = pick["cumulative"]
    if derived:                                  # the statement's year-to-date EPS (it can correct an earlier quarter)
        d0 = min(derived, key=lambda x: x["order"])
        out["ytd_eps"], out["ytd_months"] = d0["cumulative"], int(d0["basis"].split("-")[0])
    elif ytds:
        y0 = min(ytds, key=lambda x: x["order"])
        out["ytd_eps"], out["ytd_months"] = y0["cumulative"], y0["months"]
    if notes:
        out["note"] = "; ".join(notes)
    return out


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= max(0.01 * max(abs(a), abs(b)), 0.011)


def _cluster(fs: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    groups: list[list[dict[str, Any]]] = []
    for f in sorted(fs, key=lambda x: x["order"]):
        g = next((g for g in groups if _same(g[0]["eps"], f["eps"])), None)
        (g.append(f) if g is not None else groups.append([f]))
    return groups


def _adjusted(rows: list[tuple[str, list[float]]], history: dict[date, float], period: date, prior: float | None) -> dict[str, Any] | None:
    """Known history restated for a share issue since: TradingView adjusts past EPS for rights / bonus issues, the statement
    prints the figures as first reported (LWL Sep 2026: prior-year quarter 1.04 vs 1.0277 known, six months 1.15 vs 1.1349).
    Accepted only when two columns of one row, the prior-year quarter and the prior-year year to date, differ from the
    known figures by the same factor (within 0.4%), between 0.8 and 1.25."""
    if prior is None or abs(prior) < 0.05:
        return None
    for ev, nums in rows:
        for gap in (1, 2):
            for i in range(len(nums) - gap):
                cur, pv = nums[i], nums[i + gap]
                f = pv / prior
                if not 0.8 <= f <= 1.25 or abs(f - 1) < 0.002:
                    continue
                for k in (2, 3, 4):
                    last = [history.get(q_back(period, 4 + j)) for j in range(k)]
                    if None in last or abs(sum(last)) < 0.05:
                        continue
                    for a in range(len(nums) - gap):
                        if a != i and abs(nums[a + gap] / sum(last) - f) <= 0.004 * f:
                            return {"eps": round(cur, 4), "factor": f, "ytd": round(nums[a], 4), "ytd_months": 3 * k, "evidence": ev}
    return None


def _fallback(rows: list[tuple[str, list[float]]], history: dict[date, float], period: date, prior: float | None) -> dict[str, Any]:
    """No column matched known history: offer the first figure on the EPS line, unverified, only if it is plausible."""
    recent = [abs(history[q]) for q in (q_back(period, j) for j in range(1, 9)) if q in history]
    ev, nums = rows[0]
    v = nums[0]
    if recent and abs(v) > 10 * max(max(recent), 0.05):
        return {"status": "no_eps", "eps": None, "basis": None, "prior": prior, "evidence": ev, "agree": 0,
                "note": f"the EPS line could not be read reliably ({v:g} is far from this company's usual range)"}
    if not recent and abs(v) >= 10_000:
        return {"status": "no_eps", "eps": None, "basis": None, "prior": prior, "evidence": ev, "agree": 0, "note": "the EPS line could not be read"}
    return {"status": "unverified", "eps": round(v, 4), "basis": "first figure on the EPS line (no column matched known history)",
            "prior": prior, "evidence": ev, "agree": 0, "candidates": []}
