"""World stocks live: the 23 Nov 2026 NVDA day replayed (saved TradingView rows, Finnhub and Google News). Move levels in
5% steps (pre-market and session share one ladder), today's bar and big move the same day, major-news alerts once per
type per day, Telegram for level alerts but not the nightly recap, and no network in tests."""
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import alerts, globalstocks as gx, telegram_bot, world_alerts, world_live as WL
from cse_advisor import world_sources as ws
from cse_advisor.db import AlertEvent, Base, GlobalHeadline, GlobalMove, GlobalPrice, GlobalStock, UserAlert

FIX = Path(__file__).parent / "fixtures" / "world"
ROWS = json.loads((FIX / "live_rows.json").read_text())
FH = json.loads((FIX / "finnhub_news_nvda.json").read_text())
GOOGLE = (FIX / "google_nvda.xml").read_text(encoding="utf-8")
OPEN = datetime(2026, 11, 23, 15, 30, tzinfo=timezone.utc)        # 10:30 New York: the session
PRE = datetime(2026, 11, 23, 13, 0, tzinfo=timezone.utc)          # 08:00 New York: pre-market


@pytest.fixture()
def W(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    for mod in (WL, world_alerts, alerts, gx):
        monkeypatch.setattr(mod, "SessionLocal", S)
    from cse_advisor import accounts
    monkeypatch.setattr(accounts, "telegram_owner", lambda s: "local")
    sent: list[str] = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    monkeypatch.setattr(ws, "tv_scan", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network in a test")))
    monkeypatch.setattr(gx, "_get", lambda url: (_ for _ in ()).throw(AssertionError("network in a test")))
    monkeypatch.setattr(gx, "_quotes", {"at": 0.0, "rows": {}})
    monkeypatch.setattr(WL, "_last_news", {})
    with S.begin() as s:
        for p in gx.PRESETS:
            if p["symbol"] in ROWS:
                s.add(GlobalStock(symbol=p["symbol"], name=p["name"], group=p["group"], aliases=p["aliases"], currency="USD"))
        s.add(GlobalPrice(symbol="NASDAQ:NVDA", date=date(2026, 11, 20), open=124, high=126, low=123, close=125.5, volume=1))
    return S, sent


def fh_get(t):
    return FH if t == "NVDA" else []


def g_get(url):
    return GOOGLE if "NVIDIA" in url or "Nvidia" in url else "<rss><channel></channel></rss>"


def run(when=OPEN, rows=ROWS):
    return WL.poll(now=when, rows=rows, fh_get=fh_get, g_get=g_get)


# ---------------------------------------------------------------- pure parts
def test_levels_and_phases():
    assert [WL.level(x, 5) for x in (4.9, 5.0, 32.69, -12.0, None)] == [0, 5, 30, 10, 0]
    nv = ROWS["NASDAQ:NVDA"]
    assert set(WL.phase_moves("pre", nv)) == {"pre"} and WL.phase_moves("pre", nv)["pre"] == pytest.approx(33.07, abs=0.01)
    assert set(WL.phase_moves("open", nv)) == {"day"}
    assert WL.phase_moves("closed", nv) == {}


def test_classifier():
    assert WL.classify("Nvidia reinstates Jensen Huang as CEO amid pressure") == "leadership"
    assert WL.classify("NVIDIA Board Reinstates Jensen Huang as President, CEO and Board Director") == "leadership"
    assert WL.classify("Nvidia to acquire chip designer in $5 billion deal") == "deal"
    assert WL.classify("Micron raises guidance on AI memory demand") == "guidance"
    assert WL.classify("US opens antitrust probe into Nvidia") == "legal"
    assert WL.classify("Nvidia stock: 3 things to watch this week") is None
    # the misfires seen live on 23 Nov 2026
    assert WL.classify("Meta Ray-Ban Gen 2 glasses fall to a record low in early Black Friday deal") is None
    assert WL.classify("Microsoft CEO Satya Nadella Just Revealed 50 Million AI Agents") is None
    assert WL.classify("How Did Google Cloud Grow 103% in Q3? CEO Thomas Kurian Explains") is None
    assert WL.classify("Arm CEO Rene Haas extends contract through 2033") is None


def test_an_event_belongs_to_the_company_it_is_about():
    pats = {p["symbol"]: gx._patterns(GlobalStock(symbol=p["symbol"], name=p["name"], aliases=p["aliases"])) for p in gx.PRESETS}
    def who(t):
        e = WL.event_in(t)
        return WL.subject_of(t, e[1], pats) if e else None
    assert who("AMD, Intel, Micron, SanDisk, Broadcom Surge as Nvidia Reinstates Jensen Huang") == "NASDAQ:NVDA"
    assert who("NVIDIA Jumps 28% as Jensen Huang Reportedly Reinstated as CEO; Intel Rallies 13%, AMD Gains 7%") == "NASDAQ:NVDA"
    assert who("Nvidia CEO reinstatement lifts TSMC shares in morning trade") == "NASDAQ:NVDA"
    assert who("Amazon to acquire Decart's AI business") == "NASDAQ:AMZN"


# ---------------------------------------------------------------- the day replayed
def test_the_nvda_day_alerts_at_once(W):
    S, sent = W
    out = run()
    assert out["active"] == 3 and out["bars"] == 3
    with S() as s:
        evs = {e.key: e for e in s.scalars(select(AlertEvent))}
        bar = s.scalar(select(GlobalPrice).where(GlobalPrice.symbol == "NASDAQ:NVDA", GlobalPrice.date == date(2026, 11, 23)))
        mv = s.get(GlobalMove, ("NASDAQ:NVDA", date(2026, 11, 23)))
        heads = s.scalars(select(GlobalHeadline).where(GlobalHeadline.symbol == "NASDAQ:NVDA")).all()
    nv = evs["wlive:NASDAQ:NVDA:2026-11-23:day:up:30"]
    assert "+32.7% today at $166.57 (15 min delayed)" in nv.text and "pre-market +33.1%" in nv.text and "“" in nv.text
    assert "wlive:NASDAQ:MU:2026-11-23:day:up:15" in evs and "wlive:NASDAQ:AMD:2026-11-23:day:up:5" in evs
    assert any(k.startswith("wnews:NASDAQ:NVDA:2026-11-23:leadership") for k in evs)          # the CEO story on its own
    assert bar.close == 166.57 and mv is not None and mv.pct > 30                              # today's candle and big move
    assert len(heads) > 5
    assert len(sent) == 1 and "<b>NVDA</b>" in sent[0] and "world alerts" in sent[0]          # one grouped Telegram
    assert gx._quotes["rows"]["NASDAQ:NVDA"]["close"] == 166.57                               # the page's quotes too


def test_levels_never_repeat_and_climb(W):
    S, sent = W
    run()
    assert run()["events"] == 0                                                                 # same figures: nothing new
    rows = json.loads(json.dumps(ROWS))
    rows["NASDAQ:NVDA"]["change"] = 36.2
    run(rows=rows)
    with S() as s:
        keys = {e.key for e in s.scalars(select(AlertEvent).where(AlertEvent.symbol == "NASDAQ:NVDA"))}
    assert "wlive:NASDAQ:NVDA:2026-11-23:day:up:35" in keys


def test_pre_market_then_open_share_one_ladder(W):
    S, _ = W
    run(when=PRE)
    with S() as s:
        keys = {e.key for e in s.scalars(select(AlertEvent))}
        bar = s.scalar(select(GlobalPrice).where(GlobalPrice.date == date(2026, 11, 23)))
    assert "wlive:NASDAQ:NVDA:2026-11-23:pre:up:30" in keys and bar is None                  # no candle before the open
    run(when=OPEN)
    with S() as s:
        keys = {e.key for e in s.scalars(select(AlertEvent))}
    assert "wlive:NASDAQ:NVDA:2026-11-23:day:up:30" not in keys                              # +30% was already said


def test_major_news_once_per_type_per_day(W):
    S, _ = W
    run()
    run()
    with S() as s:
        lead = [e for e in s.scalars(select(AlertEvent).where(AlertEvent.kind == "world_news"))]
    assert len([e for e in lead if e.data["type"] == "leadership" and e.symbol == "NASDAQ:NVDA"]) == 1
    assert alerts.category("world_news") == "world"


def test_closed_markets_do_nothing(W):
    assert WL.poll(now=datetime(2026, 11, 22, 15, 0, tzinfo=timezone.utc), rows=ROWS, fh_get=fh_get, g_get=g_get) == {"active": 0}


def test_without_a_finnhub_key_google_only(W, monkeypatch):
    S, _ = W
    monkeypatch.setattr(ws, "finnhub_key", lambda: None)
    out = WL.poll(now=OPEN, rows=ROWS, fh_get=None, g_get=g_get)
    assert out["active"] == 3 and "error" not in out


def test_telegram_rules_v2_and_quiet_nightly_recap(W):
    S, sent = W
    run()
    with S() as s:
        rules = {(r.kind, r.params.get("telegram")) for r in s.scalars(select(UserAlert))}
    assert ("world_move", True) in rules and ("world_news", True) in rules
    n = len(sent)
    assert gx.alert_moves("NASDAQ:NVDA", today=date(2026, 11, 23)) == 0                     # already said live: no recap
    with S.begin() as s:
        s.add(GlobalMove(symbol="NASDAQ:AMD", date=date(2026, 11, 20), pct=-6.0))
    assert gx.alert_moves("NASDAQ:AMD", today=date(2026, 11, 23)) == 1 and len(sent) == n   # the recap: inbox only
