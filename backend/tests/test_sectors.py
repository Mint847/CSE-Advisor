"""The S&P/CSE-style sector of every listed stock, and the Sectors tab's endpoints."""
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import main, sectors as S
from cse_advisor.auth import User
from cse_advisor.db import Base, ListedMeta, Security

ME = User(uid="local", admin=True)
# every TradingView industry of the CSE's listed companies (database copy, 29 Nov 2026)
SEEN = ["Miscellaneous Commercial Services", "Commercial Printing/Forms", "Wireless Telecommunications", "Major Telecommunications",
        "Home Furnishings", "Other Consumer Specialties", "Motor Vehicles", "Homebuilding", "Electronics/Appliances", "Automotive Aftermarket",
        "Food: Specialty/Candy", "Food: Major Diversified", "Beverages: Alcoholic", "Food: Meat/Fish/Dairy", "Tobacco", "Household/Personal Care",
        "Beverages: Non-Alcoholic", "Apparel/Footwear", "Hotels/Resorts/Cruise lines", "Other Consumer Services", "Movies/Entertainment",
        "Wholesale Distributors", "Food Distributors", "Electronics Distributors", "Telecommunications Equipment", "Oil Refining/Marketing",
        "Integrated Oil", "Finance/Rental/Leasing", "Real Estate Development", "Regional Banks", "Multi-Line Insurance", "Major Banks",
        "Life/Health Insurance", "Investment Banks/Brokers", "Financial Conglomerates", "Investment Managers", "Insurance Brokers/Services",
        "Hospital/Nursing Management", "Medical/Nursing Services", "Pharmaceuticals: Major", "Engineering & Construction",
        "Investment Trusts/Mutual Funds", "Miscellaneous", "Construction Materials", "Forest Products", "Aluminum",
        "Agricultural Commodities/Milling", "Industrial Specialties", "Containers/Packaging", "Textiles", "Chemicals: Specialty",
        "Chemicals: Agricultural", "Miscellaneous Manufacturing", "Electrical Products", "Industrial Conglomerates", "Building Products",
        "Trucks/Construction/Farm Machinery", "Office Equipment/Supplies", "Metal Fabrication", "Electronics/Appliance Stores", "Specialty Stores",
        "Food Retail", "Drugstore Chains", "Apparel/Footwear Retail", "Packaged Software", "Internet Software/Services", "Other Transportation",
        "Marine Shipping", "Electric Utilities", "Alternative Power Generation"]


def test_every_industry_seen_on_the_cse_maps_to_a_cse_sector():
    missing = [i for i in SEEN if S.INDUSTRY_TO_SECTOR.get(i) not in S.CSE_SECTORS]
    assert missing == []
    assert set(S.INDUSTRY_TO_SECTOR.values()) <= set(S.CSE_SECTORS)
    assert set(S.SYMBOL_FIXES.values()) <= set(S.CSE_SECTORS)


def test_banks_are_their_own_group_and_conglomerates_are_capital_goods():
    assert S.resolve("COMB.N0000", "Regional Banks") == "BNK" and S.resolve("HNB.N0000", "Major Banks") == "BNK"
    assert S.resolve("LOFC.N0000", "Finance/Rental/Leasing") == "DF"
    assert S.resolve("JKH.N0000", "Food Retail") == "CG"                   # TradingView files JKH under one business
    assert S.resolve("CARG.N0000", "Food Retail") == "FSR"
    assert S.resolve("ELPL.N0000", "Forest Products") == "FBT"             # a plantation
    assert S.resolve("NEW.N0000", None) == S.OTHER


def test_order_move_then_hand_set_then_fixes_then_industry():
    assert S.resolve("JKH.N0000", "Food Retail", hand="DF") == "DF"
    assert S.resolve("JKH.N0000", "Food Retail", hand="DF", move="BNK") == "BNK"
    assert S.resolve("X.N0000", "Tobacco", hand="NOPE") == "FBT"           # an unknown hand-set code is ignored


def db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, expire_on_commit=False)


def test_lookup_and_the_administrators_move():
    Sess = db()
    with Sess.begin() as s:
        s.add_all([ListedMeta(symbol="COMB.N0000", name="Commercial Bank", sector="Finance", industry="Regional Banks"),
                   ListedMeta(symbol="DIST.N0000", name="Distilleries", sector="Consumer Non-Durables", industry="Beverages: Alcoholic"),
                   Security(symbol="DIST.N0000", cse_id=2, name="Distilleries", sector="cg")])
    with Sess.begin() as s:
        lk = S.lookup(s)
        assert lk["COMB.N0000"] == "BNK" and lk["DIST.N0000"] == "CG"       # the hand-set code wins over the mapping
        S.move(s, "COMB.N0000", "DF")
    with Sess.begin() as s:
        assert S.sector_of(s, "COMB.N0000") == "DF"
        S.move(s, "COMB.N0000", None)
    with Sess() as s:
        assert S.sector_of(s, "COMB.N0000") == "BNK"
        with pytest.raises(ValueError):
            S.move(s, "COMB.N0000", "XYZ")


def row(sym, code, chg, turnover=1e6, pe=None, iv=None, price=100.0, **kw):
    return {"symbol": sym, "name": sym, "price": price, "change_pct": chg, "volume": 1, "turnover": turnover, "trades": 1, "market_cap": 1e9,
            "traded": "yes", "quant": None, "earn": {"pe": pe} if pe else None, "iv": {"base": iv, "price": price} if iv else None,
            "sector": "Finance", "industry": "Regional Banks", "cse_sector": code, "lists": [], "held": False, "mine": False, "scr": None,
            "candidate": None, **kw}


ROWS = [row("COMB.N0000", "BNK", 2.1, pe=5.0, iv=120.0), row("HNB.N0000", "BNK", -1.2, pe=7.0, iv=90.0), row("SAMP.N0000", "BNK", 0.0, pe=6.0),
        row("LOFC.N0000", "DF", 0.5)]


@pytest.fixture()
def API(monkeypatch):
    Sess = db()
    monkeypatch.setattr(main, "SessionLocal", Sess)
    monkeypatch.setattr(main, "_stock_rows", lambda u: (ROWS, []))
    monkeypatch.setattr(S, "indices", lambda s: {"BNK": {"value": 1000.0, "change_pct": 0.84, "date": "2026-11-28", "live": False}})
    monkeypatch.setattr(main.accounts, "watchlist_symbols", lambda s, uid: ["COMB.N0000"])
    monkeypatch.setattr(main, "_watch_row", lambda s, uid, sym: {"verdict": "HOLD", "score": 55, "agreement": None, "trend": "up"})
    return Sess


def test_overview_counts_breadth_and_index(API):
    out = main.sectors_overview(ME)
    bnk = next(x for x in out["sectors"] if x["code"] == "BNK")
    assert bnk["count"] == 3 and (bnk["up"], bnk["down"], bnk["flat"]) == (1, 1, 1) and bnk["index"]["change_pct"] == 0.84
    assert bnk["median_change"] == 0.0 and bnk["median_pe"] == 6.0 and bnk["tracked"] == 1
    assert bnk["best"]["symbol"] == "COMB.N0000" and bnk["worst"]["symbol"] == "HNB.N0000"
    assert [x["code"] for x in out["sectors"]] == ["BNK", "DF"]              # in the index order, only sectors with stocks


def test_one_sector_lists_its_stocks_with_engines_for_the_tracked_ones(API):
    out = main.sector_view("bnk", ME)
    assert out["sector"]["name"] == "Banks" and len(out["rows"]) == 3
    comb = next(r for r in out["rows"] if r["symbol"] == "COMB.N0000")
    hnb = next(r for r in out["rows"] if r["symbol"] == "HNB.N0000")
    assert comb["tracked"] and comb["watch"]["verdict"] == "HOLD" and comb["iv_mos"] == pytest.approx(20.0)
    assert not hnb["tracked"] and "watch" not in hnb and hnb["iv_mos"] == pytest.approx(-10.0)
    assert out["sector"]["median_iv_mos"] == pytest.approx(5.0)
    assert "scr" not in comb and "mine" not in comb
    with pytest.raises(HTTPException) as e:
        main.sector_view("NOPE", ME)
    assert e.value.status_code == 404


def test_rows_are_shared_by_the_two_calls_and_cleared_when_a_stock_is_added(API, monkeypatch):
    calls = []
    monkeypatch.setattr(main, "_stock_rows", lambda u: calls.append(1) or (ROWS, []))
    main.sectors_overview(ME)
    main.sector_view("BNK", ME)
    assert len(calls) == 1
    main._ROWS_MEMO.pop(ME.uid, None)                                          # what adding / removing a stock does
    main.sector_view("BNK", ME)
    assert len(calls) == 2


def test_assign_checks_the_code(API):
    assert main.sector_assign(main.SectorMoveIn(symbol="comb.n0000", code="df"), ME)["code"] == "DF"
    with pytest.raises(HTTPException) as e:
        main.sector_assign(main.SectorMoveIn(symbol="COMB.N0000", code="XYZ"), ME)
    assert e.value.status_code == 400
