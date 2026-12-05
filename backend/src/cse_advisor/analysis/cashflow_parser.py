"""The cash flow statement from a CSE interim statement (text PDF), by rules: no LLM.

Layouts checked on real statements in Nov 2026 (JKH, HAYL, DIPD, CTC, AEL, CARS, COMB, DIST, GUAR, LOLC, ...):
- the statement is year to date ("six months ended", "for the year ended"): one quarter is this YTD minus the last;
- columns: (current, prior year) per entity; Group before Company, or Group before Bank (COMB); some print the Group and
  the Company on separate pages (JKH, CARS), some only the Company (CTC);
- HAYL and DIPD print last full year's figures *before* the label ("(17,124,910) 5,947,820 Net cash generated ..."):
  only the numbers after the label are this period's;
- units: Rs '000 mostly, Rs millions (CTC), full rupees (AEL);
- labels: "Net cash flow from/(used in) operating activities", "Net cash inflow/(outflow) from ...", "Net cash generated
  from / (used in) ...", "Net cash flows used in investing activities"; the net change in cash closes the statement.

Self-check without outside data: operating + investing + financing = the printed net change in cash (within a small
tolerance for exchange differences). Which column is the Group's is read from the entity header above the statement.
"""
from __future__ import annotations

import re
from typing import Any

from .report_parser import NUM, UNIT, period_from_title, to_number

LEAD_NUMS = re.compile(r"^\s*(?:[`'\"*]\s*)?(?:(?:\(?\d[\d,]*(?:\.\d+)?\)?|-)\s+)+(?=[A-Za-z])")
NET_CASH = re.compile(r"^net\s+cash", re.I)
ACT = {"cfo": re.compile(r"operating\s+activit", re.I), "cfi": re.compile(r"invest(ing|ment)\s+activit", re.I),
       "cff": re.compile(r"financing\s+activit", re.I)}
BEFORE = re.compile(r"\bbefore\b", re.I)                   # "Net cash inflow/(outflow) before financing activities"
CASH_GEN = re.compile(r"^cash\s+(flows?\s+)?(generated|from|used|inflow|outflow)", re.I)   # without "net" (fallback)
NET_CHANGE = re.compile(r"^(net\s+)?[\s(]*(increase|decrease)[\s)/&(]*(increase|decrease)?[\s)]*in\s+cash|"
                        r"^net\s+(change|movement)\s+in\s+cash", re.I)
CAPEX = re.compile(r"^(payments?\s+for\s+|cash\s+paid\s+for\s+)?(purchase|acquisition|additions?|construction|capital\s+expenditure|investment)s?\b"
                   r"(?!.*\b(subsidiar|associate|joint|shares|securities|treasury|bills|bonds|deposits|investment\s+in|financial))"
                   r".*(property|plant|equipment|intangible|capital\s+work|software|bearer|biological|PPE)", re.I)
DIV_PAID = re.compile(r"^(dividends?|final\s+dividend|interim\s+dividend)s?\s+(paid|to\s+(equity|share))", re.I)
DIV_NOT_OURS = re.compile(r"non[\s-]*controlling|minority|subsidiar(y|ies)\s+to", re.I)
# new money raised in the financing section (banks and finance companies: term loans, debentures, securitisations)
BORROW_IN = re.compile(r"^(proceeds|receipts?|funds?\s+(raised|received)|net\s+proceeds|issue|issuance)\b(?!.*\b(repay|redemption|settle))"
                       r".*\b(borrow|debenture|loan|debt|bond|term|subordinated|securiti|notes|commercial\s+paper)|"
                       r"^(net\s+)?increase\s+in\s+(borrowings|term\s+loans|long[\s-]+term\s+loans|debentures)|"
                       r"^(borrowings|loans|term\s+loans|bank\s+loans)\s+(obtained|raised|received)", re.I)
CASH_END = re.compile(r"cash\s+(and|&)\s+cash\s+equivalents\s+at\s+(the\s+)?(end|close)", re.I)
HEADING = re.compile(r"statements?\s+of\s+cash\s*flows?|cash\s*flow\s+statements?|statement\s+of\s+cash\s+flow", re.I)
THOUSANDS = re.compile(r"(?:Rs|LKR)\.?\s*[’‘'`]?\s*000|'000s?|’000|rupees\s+thousands?|\bin\s+thousands\b", re.I)
MILLIONS = re.compile(r"(?:\b(?:Rs\.?|LKR|rupees)\s*(?:mn|million|millions)\b)|rupees\s+millions|\bin\s+millions\b|Rs\.?\s*Mn\b", re.I)
MONTH_WORDS = [(re.compile(r"\b(three|3)\s*months|quarter\s+ended|\b03\s+months", re.I), 3),
               (re.compile(r"\b(six|6)\s*months|half[\s-]+year", re.I), 6),
               (re.compile(r"\b(nine|9)\s*months|\b09\s+months", re.I), 9),
               (re.compile(r"\b(twelve|12)\s*months|year\s+ended|for\s+the\s+year", re.I), 12)]
GROUP_W = re.compile(r"\b(group|consolidated)\b", re.I)
SOLO_W = re.compile(r"\b(company|bank)\b", re.I)


def _clean(line: str) -> str:
    """Drop numbers printed before the label (last year's columns) and stray marks."""
    return LEAD_NUMS.sub("", line.strip()).strip()


def _row(line: str) -> tuple[str, list[float | None]] | None:
    """(label, numbers after the label) for a statement line, or None."""
    s = _clean(line)
    m = None
    for x in NUM.finditer(s):
        if re.search(r"[A-Za-z]{3,}", s[:x.start()]):
            m = x
            break
    if m is None:
        return None
    label = s[:m.start()].strip(" .:")
    rest = s[m.start():]
    if re.search(r"[A-Za-z]{3,}", NUM.sub(" ", rest)):
        return None                                        # words among the numbers: commentary, not a row
    toks = [t.group(0) for t in NUM.finditer(rest)]
    # a note reference before the figures ("Dividend paid 11 (1,771,489) (881,555)")
    if len(toks) >= 3 and re.fullmatch(r"\d{1,2}", toks[0]) and any(("," in t or len(t.strip("()")) > 3) for t in toks[1:]):
        toks = toks[1:]
    if not toks or len(label) > 140:
        return None
    return label, [to_number(t) for t in toks]


def _unit_of(win: list[str]) -> tuple[float, str] | None:
    if any(MILLIONS.search(x) for x in win):
        return 1e6, "Rs millions"
    if any(UNIT.search(x) or THOUSANDS.search(x) for x in win):
        return 1e3, "Rs '000"
    return None


DECLARE = re.compile(r"\b(all\s+(amounts|figures|values)|amounts\s+(are\s+)?(in|stated)|figures\s+(are\s+)?in|expressed\s+in|values\s+are\s+in|"
                     r"unless\s+otherwise)\b", re.I)


def _declares(x: str) -> bool:
    """A line that states the units (a column header such as "Rs.'000 Rs.'000", a short unit line, or "All figures are in
    ..."), not commentary that mentions a figure in millions ("revenue grew to Rs. 5 Mn")."""
    tokens = len(MILLIONS.findall(x)) + len(UNIT.findall(x)) + len(THOUSANDS.findall(x))
    if not tokens:
        return False
    return tokens >= 2 or len(x.split()) <= 6 or bool(DECLARE.search(x))


def _scale(lines: list[str], at: int) -> tuple[float, str]:
    """Units of the statement: its own page first (the note can sit at the foot of the page), then the document's."""
    lo = next((j for j in range(at, -1, -1) if lines[j].startswith("=== PAGE")), max(0, at - 70))
    hi = next((j for j in range(at + 1, len(lines)) if lines[j].startswith("=== PAGE")), min(len(lines), at + 70))
    got = _unit_of([x for x in lines[lo:hi] if _declares(x)])
    if got is None and lo == 0 and hi == len(lines):
        got = _unit_of([x for x in lines[max(0, at - 70):at + 70] if _declares(x)])
    if got is None:
        decl = [x for x in lines if _declares(x)]
        k = sum(1 for x in decl if MILLIONS.search(x)), sum(1 for x in decl if UNIT.search(x) or THOUSANDS.search(x))
        got = (1e6, "Rs millions") if k[0] > k[1] and k[0] else (1e3, "Rs '000") if k[1] else None
    return got or (1.0, "rupees")


def _entities(lines: list[str], at: int) -> list[str]:
    """Entity order of the columns, from the nearest short header line above the statement: ['G','S'], ['S','G'], ['G'],
    ['S'] or [] (unknown)."""
    for j in range(at, max(-1, at - 30), -1):
        x = lines[j]
        if x.startswith("=== PAGE"):
            break
        words = x.split()
        if not words or len(words) > 8:
            if HEADING.search(x) and re.search(r"[-–]\s*(company|bank)\b", x, re.I):
                return ["S"]
            if HEADING.search(x) and re.search(r"[-–]\s*(group|consolidated)\b", x, re.I):
                return ["G"]
            continue
        seq = [("G" if GROUP_W.fullmatch(m.group(0)) else "S") for m in re.finditer(r"\b(group|consolidated|company|bank)\b", x, re.I)]
        if seq and not NUM.search(x.replace("Rs", "")):
            # "Group Company" / "Group Bank" / "Consolidated Company" / "CompanyGroup" (pypdf joins)
            if len(seq) >= 2:
                out = []
                for e in seq:
                    if e not in out:
                        out.append(e)
                return out
            if HEADING.search(x) or len(words) <= 3:
                return seq
        if HEADING.search(x):
            if re.search(r"\b(company|bank)\b", x, re.I) and not GROUP_W.search(x):
                return ["S"]
            if GROUP_W.search(x):
                return ["G"]
    return []


def _months(lines: list[str], at: int) -> int | None:
    """Months covered, from the header words above the statement (the fiscal-year rule in the caller wins when known)."""
    for j in range(at, max(-1, at - 25), -1):
        x = lines[j]
        if x.startswith("=== PAGE"):
            break
        hits = [(m, n) for rx, n in MONTH_WORDS for m in rx.finditer(x)]
        if hits:
            # HAYL "Year ended Year ended 6 months to 6 months to ...": the figures after the label are the shorter period
            shorter = [n for _, n in hits if n < 12]
            return min(shorter) if shorter else 12
    return None


def _block(lines: list[str], i: int) -> dict[str, Any] | None:
    """One cash flow statement starting at its operating total, line i."""
    r = _row(lines[i])
    if r is None:
        return None
    rows: dict[str, tuple[int, list[float | None], str]] = {"cfo": (i, r[1], lines[i].strip())}
    capex: list[tuple[int, list[float | None], str]] = []
    divs: list[tuple[int, list[float | None], str]] = []
    borrow: list[tuple[int, list[float | None], str]] = []
    cash_end: tuple[int, list[float | None], str] | None = None
    in_inv = False
    for j in range(i + 1, min(len(lines), i + 90)):
        x = _clean(lines[j])
        if x.startswith("=== PAGE") and "cff" in rows:
            break
        low = x.lower()
        if ACT["cfi"].search(low) and not NET_CASH.match(low) and not _row(lines[j]):
            in_inv = True                                   # "Cash flows from investing activities" heading
            continue
        if ACT["cff"].search(low) and not NET_CASH.match(low) and not _row(lines[j]):
            in_inv = False
            continue
        rr = _row(lines[j])
        if rr is None:
            continue
        label = rr[0]
        if NET_CASH.match(label) and not BEFORE.search(label):
            for k in ("cfi", "cff"):
                if k not in rows and ACT[k].search(label):
                    rows[k] = (j, rr[1], lines[j].strip())
                    if k == "cfi":
                        in_inv = False
            if ACT["cfo"].search(label) and "cfi" not in rows:
                return None                                 # a second operating total before investing: not one statement
            continue
        if NET_CHANGE.match(label) and "cfi" in rows:
            rows["net_change"] = (j, rr[1], lines[j].strip())
            if "cff" not in rows and len(rr[1]) == len(rows["cfo"][1]):
                vals = [None if None in (n, o, v) else n - o - v for n, o, v in zip(rr[1], rows["cfo"][1], rows["cfi"][1])]
                rows["cff"] = (j, vals, "financing total worked out as the change in cash less operating and investing")
                rows["_cff_derived"] = (j, [], "")
            for k in range(j + 1, min(len(lines), j + 10)):           # "Cash and cash equivalents at the end of the period"
                ce = _row(lines[k])
                if ce is not None and CASH_END.search(ce[0]):
                    cash_end = (k, ce[1], lines[k].strip())
                    break
            break
        if in_inv and "cfi" not in rows and CAPEX.match(label):
            capex.append((j, rr[1], lines[j].strip()))
        if "cfi" in rows and DIV_PAID.match(label) and not DIV_NOT_OURS.search(label):
            divs.append((j, rr[1], lines[j].strip()))
        if "cfi" in rows and "cff" not in rows and BORROW_IN.match(label):
            borrow.append((j, rr[1], lines[j].strip()))
    if "cfi" not in rows or "cff" not in rows:
        return None
    return {"rows": rows, "capex": capex, "divs": divs, "borrow": borrow, "cash_end": cash_end}


def _find_blocks(lines: list[str]) -> list[dict[str, Any]]:
    out = []
    for i, ln in enumerate(lines):
        lab = _clean(ln)
        if not lab or not ACT["cfo"].search(lab):
            continue
        if not (NET_CASH.match(lab) or CASH_GEN.match(lab)) or BEFORE.search(lab):
            continue
        r = _row(ln)
        if r is None or len(r[1]) < 2:
            continue
        if CASH_GEN.match(lab) and not NET_CASH.match(lab):
            # AEL prints "Cash generated from operating activities" (before tax and interest) then "Net cash flows ...":
            # use the "net" line when one follows closely
            if any(NET_CASH.match(_clean(lines[k])) and ACT["cfo"].search(lines[k]) for k in range(i + 1, min(len(lines), i + 12))):
                continue
        b = _block(lines, i)
        if b is not None:
            b["at"] = i
            out.append(b)
    return out


def _columns(n: int, ents: list[str]) -> list[tuple[str, int, int]]:
    """(entity, current index, prior index) for a row with n numbers."""
    if n >= 4 and n % 2 == 0:
        k = n // 2
        es = ents if len(ents) == k else (ents + ["S"] * k)[:k] if ents else ["G"] + ["S"] * (k - 1)
        return [(es[b], 2 * b, 2 * b + 1) for b in range(k)]
    if n == 3:                                              # current, prior, change %
        return [((ents or ["G"])[0], 0, 1)]
    if n == 2:
        return [((ents or ["G"])[0], 0, 1)]
    if n == 1:
        return [((ents or ["G"])[0], 0, -1)]
    return []


def _pick(vals: list[float | None], cur: int, prior: int) -> tuple[float | None, float | None]:
    c = vals[cur] if 0 <= cur < len(vals) else None
    p = vals[prior] if 0 <= prior < len(vals) else None
    return c, p


def _sum_ok(cfo: float | None, cfi: float | None, cff: float | None, net: float | None) -> bool | None:
    if None in (cfo, cfi, cff) or net is None:
        return None
    gross = max(abs(cfo), abs(cfi), abs(cff), 1.0)
    return abs((cfo + cfi + cff) - net) <= max(0.03 * gross, 0.02 * abs(net), 2.0)


def extract_cashflow(text: str, title: str = "") -> dict[str, Any]:
    """The Group's (else the Company's) cash flows for the period of the statement, and the same period a year earlier.

    Returns {found, period_end, months, entity, scale, unit, current{cfo,cfi,cff,capex,dividends_paid,net_change,
    borrowing_raised, cash_end},
    prior{...}, sum_ok, prior_sum_ok, evidence{...}, note}. Amounts in rupees (units applied); outflows negative."""
    lines = [ln.rstrip() for ln in (text or "").splitlines()]
    period_end, _ = period_from_title(title)
    out: dict[str, Any] = {"found": False, "period_end": period_end, "months": None, "entity": None, "current": {}, "prior": {},
                           "evidence": {}, "sum_ok": None, "prior_sum_ok": None, "note": None}
    blocks = _find_blocks(lines)
    if not blocks:
        out["note"] = "no cash flow statement found (operating, investing and financing totals)"
        return out
    cands = []
    bs_order: list[str] | None | bool = False                  # the balance sheet's entity order, looked up once when needed
    for b in blocks:
        at = b["at"]
        ents = _entities(lines, at)
        n = len(b["rows"]["cfo"][1])
        if not ents and n >= 4 and n % 2 == 0:
            # the cash flow page doesn't name its columns (HNB: Bank 2026, Bank 2025, Group 2026, Group 2025): take the
            # order from the same statement's balance sheet, where the larger total assets is the Group's (2 Dec 2026)
            if bs_order is False:
                from .bank_parser import balance_sheet_entities
                bs_order = balance_sheet_entities(text)
            if bs_order and len(bs_order) == n // 2:
                ents = list(bs_order)
        scale, unit = _scale(lines, at)
        biggest = max((abs(v) for k in ("cfo", "cfi", "cff") if k in b["rows"] for v in b["rows"][k][1] if v is not None), default=0)
        while biggest * scale > 2e12 and scale > 1:         # LOFC prints full rupees on a page that says Rs '000 elsewhere
            scale /= 1000
            unit = "rupees" if scale == 1 else "Rs '000"
        for ent, ci, pi in _columns(n, ents):
            vals = {}
            pvals = {}
            for k in ("cfo", "cfi", "cff", "net_change"):
                if k not in b["rows"]:
                    continue
                row = b["rows"][k][1]
                if not row:
                    continue
                if len(row) != n and k != "net_change":
                    break
                c, p = _pick(row if len(row) == n else row[-n:] if len(row) > n else row, ci, pi)
                vals[k] = c * scale if c is not None else None
                pvals[k] = p * scale if p is not None else None
            else:
                cap = [_pick(x[1], ci, pi) for x in b["capex"] if len(x[1]) == n]
                dv = [_pick(x[1], ci, pi) for x in b["divs"] if len(x[1]) == n]
                vals["capex"] = sum((c or 0) for c, _ in cap) * scale if cap else None
                pvals["capex"] = sum((p or 0) for _, p in cap) * scale if cap else None
                vals["dividends_paid"] = sum((c or 0) for c, _ in dv) * scale if dv else None
                pvals["dividends_paid"] = sum((p or 0) for _, p in dv) * scale if dv else None
                bw = [_pick(x[1], ci, pi) for x in b.get("borrow", []) if len(x[1]) == n]
                vals["borrowing_raised"] = sum(max(c or 0, 0) for c, _ in bw) * scale if bw else None
                pvals["borrowing_raised"] = sum(max(p or 0, 0) for _, p in bw) * scale if bw else None
                ce = b.get("cash_end")
                if ce is not None and len(ce[1]) == n:
                    c_, p_ = _pick(ce[1], ci, pi)
                    vals["cash_end"] = c_ * scale if c_ is not None else None
                    pvals["cash_end"] = p_ * scale if p_ is not None else None
                derived = "_cff_derived" in b["rows"]
                ok = None if derived else _sum_ok(vals.get("cfo"), vals.get("cfi"), vals.get("cff"), vals.get("net_change"))
                pok = None if derived else _sum_ok(pvals.get("cfo"), pvals.get("cfi"), pvals.get("cff"), pvals.get("net_change"))
                cands.append({"ent": ent, "vals": vals, "pvals": pvals, "ok": ok, "pok": pok, "block": b, "scale": scale, "unit": unit,
                              "months": _months(lines, at), "n": n})
    if not cands:
        out["note"] = "a cash flow statement was found but its columns could not be matched"
        return out
    # the Group's first; a self-checked column before one that does not add up; the earlier statement (Group pages come first)
    cands.sort(key=lambda c: (c["ent"] != "G", c["ok"] is False, c["ok"] is None, c["block"]["at"]))
    best = cands[0]
    b = best["block"]
    out.update(found=True, months=best["months"], entity="Group" if best["ent"] == "G" else "Company", scale=best["scale"], unit=best["unit"],
               current={k: (round(v, 2) if isinstance(v, float) else v) for k, v in best["vals"].items()},
               prior={k: (round(v, 2) if isinstance(v, float) else v) for k, v in best["pvals"].items()},
               sum_ok=best["ok"], prior_sum_ok=best["pok"])
    ev = {k: b["rows"][k][2][:200] for k in b["rows"] if not k.startswith("_")}
    if b["capex"]:
        ev["capex"] = " | ".join(x[2][:120] for x in b["capex"])[:300]
    if b["divs"]:
        ev["dividends_paid"] = " | ".join(x[2][:120] for x in b["divs"])[:300]
    if b.get("borrow"):
        ev["borrowing_raised"] = " | ".join(x[2][:120] for x in b["borrow"])[:300]
    if b.get("cash_end"):
        ev["cash_end"] = b["cash_end"][2][:200]
    out["evidence"] = ev
    notes = []
    if best["ok"] is False:
        notes.append("operating + investing + financing does not add up to the printed change in cash")
    if "_cff_derived" in b["rows"]:
        notes.append("the financing total is printed without its label: worked out from the change in cash")
    elif best["ok"] is None:
        notes.append("no printed change in cash to check the three against")
    if best["ent"] != "G" and any(c["ent"] == "G" for c in cands):
        notes.append("the Group column did not add up; the Company's was used")
    out["note"] = "; ".join(notes) or None
    return out
