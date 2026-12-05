"""Sri Lanka / world split and the high-priority filter in the inbox, and the WORLD label on Telegram (4 Dec 2026)."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import accounts, alerts, alerts_api, telegram_bot
from cse_advisor.auth import User
from cse_advisor.breakouts import deliver
from cse_advisor.db import AlertEvent, Base

ME = User(uid="uid-a", admin=False)


@pytest.fixture()
def S(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    Sess = sessionmaker(bind=eng, expire_on_commit=False)
    for mod in (alerts, alerts_api):
        monkeypatch.setattr(mod, "SessionLocal", Sess)
    monkeypatch.setattr(accounts, "user_symbols", lambda s, uid: {"JKH.N0000", "NASDAQ:NVDA"})
    rows = [
        ("JKH.N0000", "breakout", {"market": "cse", "priority": "high", "stage": "break"}),       # Sri Lanka, high
        ("COMB.N0000", "breakout", {"market": "cse", "priority": "normal", "stage": "setup"}),    # Sri Lanka, not high
        ("NASDAQ:NVDA", "breakout", {"market": "glb", "priority": "high", "stage": "break"}),     # world, high
        ("NASDAQ:NVDA", "world_move", None),                                                     # world
        (None, "ipo", {"glb": "NASDAQ:XYZ"}),                                                     # world, no symbol
        ("JKH.N0000", "stop", None),                                                              # Sri Lanka, high
        (None, "rates", None),                                                                    # Sri Lankan rates (no symbol)
        ("NASDAQ:NVDA", "price_above", None),                                                     # world, your price rule: high
    ]
    with Sess.begin() as s:
        for i, (sym, kind, data) in enumerate(rows):
            s.add(AlertEvent(user_id=ME.uid, symbol=sym, kind=kind, text=f"t{i}", key=f"k{i}", data=data))
    return Sess


def box(market="both", high=False, scope="all"):
    return alerts_api.inbox(limit=60, unread=False, u=ME, scope=scope, market=market, high=high)


def test_each_alert_knows_its_market_and_priority():
    assert alerts.market_of("breakout", "NASDAQ:NVDA", {"market": "glb"}) == "world"
    assert alerts.market_of("ipo", None) == "world" and alerts.market_of("rates", None) == "lk"
    assert alerts.market_of("price_above", "JKH.N0000") == "lk"
    assert alerts.is_high("breakout", {"priority": "high"}) and not alerts.is_high("breakout", {"priority": "normal"})
    assert alerts.is_high("stop") and not alerts.is_high("results")


def test_sri_lanka_only_world_only_and_both(S):
    lk, world, both = box("lk"), box("world"), box("both")
    assert {e["kind"] for e in lk["events"]} == {"breakout", "stop", "rates"} and all(e["market"] == "lk" for e in lk["events"])
    assert len(world["events"]) == 4 and all(e["market"] == "world" for e in world["events"])
    assert len(both["events"]) == 8
    assert lk["markets"] == {"lk": 4, "world": 4, "both": 8}            # the switch's own numbers ignore the switch
    assert lk["unread"] == 4 and world["unread"] == 4


def test_breakouts_tab_follows_the_market(S):
    b = box("lk", scope="breakouts")
    assert [e["symbol"] for e in b["events"]] == ["COMB.N0000", "JKH.N0000"] and b["unread_breakouts"] == 2
    assert box("world", scope="breakouts")["events"][0]["symbol"] == "NASDAQ:NVDA"


def test_high_priority_only(S):
    lk = box("lk", high=True)
    assert {(e["kind"], e["symbol"]) for e in lk["events"]} == {("breakout", "JKH.N0000"), ("stop", "JKH.N0000")}
    assert all(e["high"] for e in lk["events"])
    assert box("both", high=True)["unread"] == 4                         # + the world breakout and the world price rule
    assert box("lk")["unread_high"] == 2


def test_mark_these_read_marks_only_what_is_shown(S):
    alerts_api.mark_read(alerts_api.ReadIn(scope="all", market="lk"), u=ME)
    assert box("lk")["unread"] == 0 and box("world")["unread"] == 4


def test_world_alerts_say_so_first_on_telegram(S, monkeypatch):
    it = {"symbol": "NASDAQ:NVDA", "market": "glb", "stage": "break", "dir": "up", "kind": "bos", "inbox": "NVDA broke 190"}
    txt = deliver.tg_text(it)
    assert txt.startswith("🌍 <b>WORLD</b> · NASDAQ\n") and "NVDA" in txt
    assert not deliver.tg_text({**it, "symbol": "JKH.N0000", "market": "cse"}).startswith("🌍")
    sent: list[str] = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    monkeypatch.setattr(accounts, "telegram_owner", lambda s: ME.uid)
    alerts.deliver([{"user_id": ME.uid, "symbol": "NASDAQ:NVDA", "kind": "price_above", "text": "NVDA above 200"},
                    {"user_id": ME.uid, "symbol": "JKH.N0000", "kind": "price_above", "text": "JKH above 20"}])
    assert sent[0].startswith("🌍 <b>WORLD</b> · NASDAQ\n🔔 <b>NVDA</b>") and sent[1].startswith("🔔 <b>JKH.N0000</b>")
