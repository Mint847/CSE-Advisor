"""Loans and deposits from a bank's or finance company's statement of financial position (interim statement PDF text), by
rules: no LLM (2 Dec 2026). TradingView has no loan or deposit figures for CSE banks (probed: all empty).

Layouts checked on Sep 2026 statements (PABC, SAMP, HNB, NDB, COMB, LOFC, CDB, PLC, CFIN):
- columns per entity: (this quarter-end, last financial year-end[, an older date], change %): Bank then Group (SAMP, HNB,
  NDB), Group then Company (CFIN), one entity only (PABC, LOFC, CDB);
- NDB's third column is the restated opening balance (1 Jan 2025), not a year ago: only the first two columns are used,
  and the second only when the header names the last financial year-end;
- labels split over two lines (HNB "... amortised cost - loans and" / "advances to customers 1,741,966,090 ..."), or a
  heading line then "- loans & advances 1,394,189,139 ..." (SAMP, PABC);
- finance companies lend as leases and hire purchase too (CFIN): every customer-lending line on the asset side is added;
- deposits: "due to depositors", "deposits from customers", "due to customers", "-Deposits".
Which columns belong together is read from the "Total assets" row: big figures are balances, small ones change %.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from .cashflow_parser import GROUP_W, _row, _scale
from .report_parser import NUM

HEADING = re.compile(r"statements?\s+of\s+financial\s+position|balance\s+sheet", re.I)
TOTAL_ASSETS = re.compile(r"^total\s+assets\b", re.I)
TOTAL_LIAB = re.compile(r"^total\s+liabilities\b(?!\s+and)", re.I)
LOAN = re.compile(r"loans?\s*(and|&)\s*(advances|receivables)|advances\s+to\s+customers|\blease|hire\s*purchase|leasing|"
                  r"receivables?\s+(to|from)\s+(other\s+)?customers", re.I)
NOT_LOAN = re.compile(r"debt\s+(and|&)\s+other|due\s+from\s+banks|(to|from)\s+banks|placements|repurchase|subsidiar|associate|"
                      r"investees|equity\s+accounted|securities|right[\s-]+of[\s-]+use|lease\s+liabilit|trade\s+receivable|"
                      r"other\s+receivable|investment\s+propert|\bheld\s+for\s+sale", re.I)
DEPOSIT = re.compile(r"due\s+to\s+(the\s+)?(depositors|customers)|deposits?\s+(from|due\s+to)\s+customers|customer\s+deposits|"
                     r"(^|[-–\s])deposits\b|^depositors\b", re.I)
NOT_DEPOSIT = re.compile(r"from\s+banks|due\s+to\s+banks|other\s+borrowers|debt\s+securit|dividend|security\s+deposit|"
                         r"refundable|insurance|margin\s+deposit", re.I)
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]


def _label_rows(lines: list[str], lo: int, hi: int) -> list[tuple[int, str, list[float | None]]]:
    """(line, full label, numbers) for the statement lines in [lo, hi); a label split over two lines is joined."""
    out = []
    for j in range(lo, hi):
        r = _row(lines[j])
        if r is None:
            continue
        label = r[0]
        prev = lines[j - 1].strip() if j > lo else ""
        if prev and not NUM.search(prev) and not prev.startswith("===") and len(prev) < 120 and prev.lower() not in ("assets", "liabilities", "equity"):
            label = f"{prev} {label}"
        out.append((j, re.sub(r"\s+", " ", label), r[1]))
    return out


def _layout(vals: list[float | None]) -> list[list[int]]:
    """Column groups from the Total assets row: runs of balances, each closed by a change % (or not)."""
    big = max((abs(v) for v in vals if v is not None), default=0)
    if not big:
        return []
    groups: list[list[int]] = []
    cur: list[int] = []
    for i, v in enumerate(vals):
        if v is not None and abs(v) >= big * 1e-3:
            cur.append(i)
        else:
            if cur:
                groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    if len(groups) == 1 and len(groups[0]) == 4:       # Group cur, prior, Company cur, prior (no change % printed)
        g = groups[0]
        groups = [g[:2], g[2:]]
    return groups


def _entities(lines: list[str], page_lo: int, first: int, n: int, totals: list[float] | None = None) -> list[str]:
    """Entity order for n column groups from the header words on this page. When the page doesn't say, the group with
    the largest total assets is the Group's (a group consolidates the bank and its subsidiaries: SAMP, HNB, NDB, CFIN)."""
    if n < 2:
        return ["?"]
    for x in lines[page_lo:first]:
        words = re.findall(r"\b(bank|company|group|consolidated)\b", x, re.I)
        if len(words) >= 2 and len(x.split()) <= 12 and not NUM.search(re.sub(r"\b20\d\d\b", "", x)):
            seq: list[str] = []
            for w in words:
                e = "G" if GROUP_W.fullmatch(w) else "S"
                if e not in seq:
                    seq.append(e)
            if len(seq) == n:
                return seq
    if totals and len(totals) == n:
        g = max(range(n), key=lambda i: totals[i])
        return ["G" if i == g else "S" for i in range(n)]
    return ["G"] + ["S"] * (n - 1)


def _names_date(header: str, d: date) -> bool:
    """Does the header mention date d (30.09.2026, 30/09/2026, 30th September 2026, 31st December\\n2025 ...)?"""
    h = header.lower()
    if re.search(rf"\b{d.day:02d}[./-]{d.month:02d}[./-]{d.year}(?!\d)", h):
        return True
    mon = MONTHS[d.month - 1]
    if re.search(rf"{d.day}(st|nd|rd|th)?\s+{mon}[\s,]*{d.year}", h) or re.search(rf"{mon}\s+{d.day}(st|nd|rd|th)?[\s,]*{d.year}", h):
        return True
    # SAMP: "30th September 31st December 30th September 31st December" on one line, "2026 2025 2026 2025" on the next
    return bool(re.search(rf"\b{d.day}(st|nd|rd|th)?\s+{mon}\b", h) and re.search(rf"\b{d.year}\b", h))


def balance_sheet_entities(text: str) -> list[str] | None:
    """The entity order of a statement's columns (['S', 'G'], ['G', 'S'], ...), from its statement of financial position:
    the header words when it names them, else the column with the larger total assets is the Group's. None when the
    balance sheet has one entity or can't be found. Used by the cash flow reader when its own page doesn't say (HNB
    prints Bank then Group with no header on the cash flow page)."""
    lines = [ln.rstrip() for ln in (text or "").splitlines()]
    for at, ln in enumerate(lines):
        r = _row(ln)
        if r is None or not TOTAL_ASSETS.match(r[0]) or len(r[1]) < 2:
            continue
        groups = _layout(r[1])                       # the first balance sheet decides; a later segment table doesn't
        if len(groups) < 2:
            return None
        page_lo = next((j for j in range(at, -1, -1) if lines[j].startswith("=== PAGE")), max(0, at - 60))
        first_row = next((j for j in range(page_lo, at) if not lines[j].startswith("===") and _row(lines[j]) is not None), at)
        return _entities(lines, page_lo, first_row, len(groups), [r[1][g[0]] or 0.0 for g in groups])
    return None


def extract_bank_position(text: str, period_end: date | None = None, prior_end: date | None = None) -> dict[str, Any]:
    """Customer loans and deposits as at the statement date (and the last financial year-end when the header names it).

    Returns {found, entity, unit, current{loans, deposits}, prior{loans, deposits}, prior_named, evidence{...}, note}.
    Amounts in rupees."""
    lines = [ln.rstrip() for ln in (text or "").splitlines()]
    out: dict[str, Any] = {"found": False, "entity": None, "unit": None, "current": {}, "prior": {}, "prior_named": False,
                           "evidence": {}, "note": None}
    tas = [i for i, ln in enumerate(lines) if (r := _row(ln)) is not None and TOTAL_ASSETS.match(r[0]) and len(r[1]) >= 2]
    for at in tas:
        r = _row(lines[at])
        groups = _layout(r[1])
        if not groups:
            continue
        page_lo = next((j for j in range(at, -1, -1) if lines[j].startswith("=== PAGE")), max(0, at - 60))
        first_row = next((j for j in range(page_lo, at) if not lines[j].startswith("===") and _row(lines[j]) is not None), at)
        hi = next((j for j in range(at + 1, min(len(lines), at + 70)) if (rr := _row(lines[j])) is not None and TOTAL_LIAB.match(rr[0])),
                  min(len(lines), at + 45))
        assets = _label_rows(lines, max(page_lo, at - 60), at)
        liabs = _label_rows(lines, at + 1, hi)
        loans = [x for x in assets if LOAN.search(x[1]) and not NOT_LOAN.search(x[1])]
        deps = [x for x in liabs if DEPOSIT.search(x[1]) and not NOT_DEPOSIT.search(x[1])]
        if not loans or not deps:
            continue
        n_tot = len(r[1])
        n_big = sum(len(g) for g in groups)
        ents = _entities(lines, page_lo, first_row, len(groups), [r[1][g[0]] or 0.0 for g in groups])

        def col(vals: list[float | None], gi: int, k: int) -> float | None:
            if k >= len(groups[gi]):
                return None
            if len(vals) == n_tot:
                idx = groups[gi][k]
            elif len(vals) == n_big:                     # this row has no change % columns
                idx = sum(len(g) for g in groups[:gi]) + k
            else:
                return None
            v = vals[idx] if idx < len(vals) else None
            return v

        scale, unit = _scale(lines, at)
        biggest = max(abs(v) for v in r[1] if v is not None)
        while biggest * scale > 2e13 and scale > 1:         # LOFC prints full rupees on a page that says Rs '000 elsewhere
            scale /= 1000
            unit = "rupees" if scale == 1 else "Rs '000"
        cands = []
        for gi, ent in enumerate(ents):
            lc = [col(x[2], gi, 0) for x in loans]
            dc = [col(x[2], gi, 0) for x in deps]
            if any(v is None for v in lc + dc):
                continue
            lp = [col(x[2], gi, 1) for x in loans]
            dp = [col(x[2], gi, 1) for x in deps]
            cands.append({"ent": ent, "cur": (sum(lc) * scale, sum(dc) * scale),
                          "prior": (sum(lp) * scale, sum(dp) * scale) if all(v is not None for v in lp + dp) else None})
        if not cands:
            continue
        cands.sort(key=lambda c: c["ent"] != "G")       # the Group's, as the cash flow reader uses
        best = cands[0]
        header = "\n".join(lines[max(0, page_lo - 15):first_row])
        named = prior_end is not None and _names_date(header, prior_end)
        # the prior column is used only when it is the last financial year-end (NDB prints an older third column)
        prior_ok = best["prior"] is not None and (named or (prior_end is not None and not re.search(r"\b20\d\d\b", header)))
        out.update(found=True, entity={"G": "Group", "S": "Bank / Company", "?": None}[best["ent"]], unit=unit,
                   current={"loans": round(best["cur"][0], 2), "deposits": round(best["cur"][1], 2)},
                   prior={"loans": round(best["prior"][0], 2), "deposits": round(best["prior"][1], 2)} if prior_ok else {},
                   prior_named=named,
                   evidence={"loans": " | ".join(x[1][:90] for x in loans)[:300], "deposits": " | ".join(x[1][:90] for x in deps)[:300],
                             "total_assets": lines[at].strip()[:200]})
        if len(loans) > 1:
            out["note"] = f"customer lending is the sum of {len(loans)} lines (loans, leases, hire purchase)"
        return out
    out["note"] = "no statement of financial position with customer loans and deposits found"
    return out
