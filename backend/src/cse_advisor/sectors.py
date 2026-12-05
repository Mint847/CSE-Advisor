"""Which CSE sector each listed stock is in (the Sectors tab on the home page, All stocks, EQS). Display only.

The CSE publishes 20 S&P/CSE sector indices (BNK Banks, DF Diversified Financials, CG Capital Goods, ...) but not which
company is in which: its company info has no sector field, and its company directory has no sector view (checked 29 Nov
2026). TradingView files every listed company under one of about 70 industries, so the sector here is that industry
mapped to the CSE's group, with a short fix list for companies TradingView files under one of their businesses
(JKH as "Food Retail"), and an administrator's move on top.

Order: the administrator's move (Preference `sector_moves`) > `Security.sector` when set by hand (the S&P/CSE code the
engines use) > SYMBOL_FIXES > the industry mapping > "OTH" (unclassified). Nothing here changes an engine's verdict: the
engines read only `Security.sector`, which this module never writes.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import ListedMeta, Preference, Security, SectorDaily

# the 20 S&P/CSE sector indices (the codes allSectors and sector_daily use)
CSE_SECTORS: dict[str, str] = {
    "BNK": "Banks", "DF": "Diversified Financials", "INS": "Insurance", "RE": "Real Estate",
    "CG": "Capital Goods", "FBT": "Food, Beverage & Tobacco", "FSR": "Food & Staples Retailing", "CS": "Consumer Services",
    "MAT": "Materials", "UTI": "Utilities", "TEL": "Telecommunication", "S&S": "Software & Services",
    "HES": "Health Care", "HPP": "Household & Personal Products", "A&C": "Automobiles & Components",
    "CDA": "Consumer Durables & Apparel", "RET": "Retailing", "EGY": "Energy", "TRP": "Transportation",
    "CPS": "Commercial & Professional Services",
}
OTHER = "OTH"
OTHER_NAME = "Unclassified"

INDUSTRY_TO_SECTOR: dict[str, str] = {
    "Major Banks": "BNK", "Regional Banks": "BNK",
    "Finance/Rental/Leasing": "DF", "Investment Banks/Brokers": "DF", "Investment Trusts/Mutual Funds": "DF",
    "Investment Managers": "DF", "Financial Conglomerates": "DF", "Miscellaneous": "DF",
    "Multi-Line Insurance": "INS", "Life/Health Insurance": "INS", "Property/Casualty Insurance": "INS", "Insurance Brokers/Services": "INS",
    "Real Estate Development": "RE", "Homebuilding": "RE", "Real Estate Investment Trusts": "RE",
    "Hotels/Resorts/Cruise lines": "CS", "Movies/Entertainment": "CS", "Other Consumer Services": "CS", "Restaurants": "CS",
    "Food: Specialty/Candy": "FBT", "Food: Major Diversified": "FBT", "Food: Meat/Fish/Dairy": "FBT", "Beverages: Alcoholic": "FBT",
    "Beverages: Non-Alcoholic": "FBT", "Tobacco": "FBT", "Agricultural Commodities/Milling": "FBT",
    "Food Retail": "FSR", "Food Distributors": "FSR",
    "Industrial Conglomerates": "CG", "Miscellaneous Manufacturing": "CG", "Electrical Products": "CG", "Building Products": "CG",
    "Engineering & Construction": "CG", "Metal Fabrication": "CG", "Trucks/Construction/Farm Machinery": "CG",
    "Office Equipment/Supplies": "CG", "Industrial Machinery": "CG",
    "Construction Materials": "MAT", "Chemicals: Specialty": "MAT", "Chemicals: Agricultural": "MAT", "Chemicals: Major Diversified": "MAT",
    "Containers/Packaging": "MAT", "Forest Products": "MAT", "Aluminum": "MAT", "Steel": "MAT", "Industrial Specialties": "MAT",
    "Pulp & Paper": "MAT", "Other Metals/Minerals": "MAT",
    "Electric Utilities": "UTI", "Alternative Power Generation": "UTI", "Gas Distributors": "UTI", "Water Utilities": "UTI",
    "Wireless Telecommunications": "TEL", "Major Telecommunications": "TEL", "Telecommunications Equipment": "TEL",
    "Packaged Software": "S&S", "Internet Software/Services": "S&S", "Information Technology Services": "S&S",
    "Hospital/Nursing Management": "HES", "Medical/Nursing Services": "HES", "Pharmaceuticals: Major": "HES",
    "Pharmaceuticals: Other": "HES", "Medical Specialties": "HES", "Medical Distributors": "HES",
    "Household/Personal Care": "HPP",
    "Motor Vehicles": "A&C", "Automotive Aftermarket": "A&C", "Auto Parts: OEM": "A&C",
    "Apparel/Footwear": "CDA", "Textiles": "CDA", "Home Furnishings": "CDA", "Electronics/Appliances": "CDA",
    "Other Consumer Specialties": "CDA", "Recreational Products": "CDA",
    "Wholesale Distributors": "RET", "Electronics Distributors": "RET", "Specialty Stores": "RET", "Apparel/Footwear Retail": "RET",
    "Electronics/Appliance Stores": "RET", "Drugstore Chains": "RET", "Department Stores": "RET",
    "Oil Refining/Marketing": "EGY", "Integrated Oil": "EGY", "Oil & Gas Production": "EGY",
    "Marine Shipping": "TRP", "Other Transportation": "TRP", "Air Freight/Couriers": "TRP", "Airlines": "TRP", "Trucking": "TRP",
    "Commercial Printing/Forms": "CPS", "Miscellaneous Commercial Services": "CPS", "Advertising/Marketing Services": "CPS",
}

# companies TradingView files under one of their businesses: their S&P/CSE group (reviewed on the data, 29 Nov 2026)
SYMBOL_FIXES: dict[str, str] = {
    "JKH.N0000": "CG",            # John Keells Holdings: "Food Retail" on TradingView, a diversified holding (Capital Goods)
    "HAYL.N0000": "CG", "SPEN.N0000": "CG", "BUKI.N0000": "CG", "CIC.N0000": "CG", "CIC.X0000": "CG",
    "RICH.N0000": "CG", "VONE.N0000": "CG", "SHL.N0000": "CG", "SUN.N0000": "CG", "HHL.N0000": "CG",
    "MELS.N0000": "CG",            # Melstacorp: holding (spirits, plantations, telecom, insurance)
    "CARS.N0000": "CG",            # Carson Cumberbatch: holding (plantations, beverages, investment)
    "CTHR.N0000": "CG",            # C T Holdings: holding of Cargills
    "CARG.N0000": "FSR",           # Cargills (Ceylon): supermarkets
    "BREW.N0000": "FBT",           # Ceylon Beverage Holdings
    "GREG.N0000": "CG",            # Ambeon Holdings
    "EMER.N0000": "CG",            # Eastern Merchants ("Miscellaneous")
    # plantations TradingView files as "Forest Products", and food makers filed elsewhere
    "ELPL.N0000": "FBT", "BOPL.N0000": "FBT", "KOTA.N0000": "FBT", "COCO.N0000": "FBT", "COCO.X0000": "FBT",
    "KFP.N0000": "FBT", "TESS.N0000": "FBT", "TESS.X0000": "FBT",
    "REEF.N0000": "CS",            # Citrus Leisure: hotels
    "ASCO.N0000": "RE",            # Lanka Realty Investments: property
    "HAYC.N0000": "MAT", "BOGA.N0000": "MAT",      # activated carbon, graphite
    "LIOC.N0000": "EGY", "LGL.N0000": "EGY", "LGL.X0000": "EGY",   # fuel and gas distribution
    "MBSL.P0000": "BNK",           # Merchant Bank of Sri Lanka, preference share
    "CALI.U0000": "DF", "CALU.U0000": "DF", "CALC.U0000": "DF",   # CAL closed-end funds
}


def _moves(s: Session) -> dict[str, str]:
    p = s.get(Preference, "sector_moves")
    v = p.value if p is not None else None
    return v if isinstance(v, dict) else {}


def lookup(s: Session) -> dict[str, str]:
    """symbol -> sector code for every listed company (ListedMeta) and every tracked one."""
    moves = _moves(s)
    hand = {x.symbol: (x.sector or "").upper() for x in s.scalars(select(Security).where(Security.sector.is_not(None)))}
    out: dict[str, str] = {}
    syms = {m.symbol: m.industry for m in s.scalars(select(ListedMeta))}
    for sym in set(syms) | set(hand) | set(moves):
        out[sym] = resolve(sym, syms.get(sym), hand.get(sym), moves.get(sym))
    return out


def resolve(symbol: str, industry: str | None, hand: str | None = None, move: str | None = None) -> str:
    for code in (move, hand, SYMBOL_FIXES.get(symbol), INDUSTRY_TO_SECTOR.get(industry or "")):
        if code and (code in CSE_SECTORS or code == OTHER):
            return code
    return OTHER


def sector_of(s: Session, symbol: str) -> str:
    m = s.get(ListedMeta, symbol)
    sec = s.get(Security, symbol)
    return resolve(symbol, m.industry if m else None, (sec.sector or "").upper() if sec and sec.sector else None, _moves(s).get(symbol))


def name_of(code: str) -> str:
    return CSE_SECTORS.get(code) or OTHER_NAME


def move(s: Session, symbol: str, code: str | None) -> dict[str, str]:
    """The administrator puts a stock in another sector (`code`), or undoes that (None)."""
    if code is not None and code not in CSE_SECTORS and code != OTHER:
        raise ValueError(f"unknown sector code {code}")
    moves = dict(_moves(s))
    if code is None:
        moves.pop(symbol, None)
    else:
        moves[symbol] = code
    p = s.get(Preference, "sector_moves") or Preference(key="sector_moves", value={})
    p.value = moves
    s.add(p)
    return moves


_idx_cache: dict[str, Any] = {"at": 0.0, "v": None}


def indices(s: Session) -> dict[str, dict[str, Any]]:
    """Each S&P/CSE sector index: today's live value when the CSE gives it, else the latest stored day (60 s cache)."""
    import time
    if _idx_cache["v"] is not None and time.time() - _idx_cache["at"] < 60:
        return _idx_cache["v"]
    out = _indices(s)
    _idx_cache.update(at=time.time(), v=out)
    return out


def _indices(s: Session) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for r in s.scalars(select(SectorDaily).order_by(SectorDaily.date)):
        out[r.code] = {"value": r.value, "change_pct": r.change_pct, "date": r.date.isoformat(), "turnover": r.turnover, "live": False}
    try:
        from .cse_client import client, ms_to_date
        for r in client().all_sectors():
            code = r.get("symbol")
            if code in CSE_SECTORS and r.get("indexValue") is not None:
                out[code] = {"value": r.get("indexValue"), "change_pct": r.get("percentage"), "turnover": r.get("sectorTurnoverToday"),
                             "date": ms_to_date(r["transactionTime"]).isoformat() if r.get("transactionTime") else None, "live": True}
    except Exception:                    # the CSE is unreachable: the stored values
        pass
    return out
