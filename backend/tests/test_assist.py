"""Phase 4: phone notifications (routing, the one-week trial, fallback to Telegram, dead subscriptions), the AI spending
cap, the morning brief (rules part, AI summary, stored and sent), and Ask AI's tool loop (stub client: no API calls)."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import select

from cse_advisor import ask, brief, llm, notify, telegram_bot
from cse_advisor.db import (Announcement, Brief, ListedMeta, LlmUsage, MacroDaily, MarketClose, MarketDaily, Position, PushSub,
                            WatchlistItem)


@pytest.fixture()
def S(monkeypatch):
    from cse_advisor import accounts
    monkeypatch.setattr(accounts, "telegram_owner", lambda s: "u")
    return notify.SessionLocal


def _sub(s, uid="u", n=1):
    for i in range(n):
        s.add(PushSub(user_id=uid, endpoint=f"https://push.example/{uid}/{i}", p256dh="k", auth="a", origin="https://app.example"))


# ---------------------------------------------------------------- notifications
def test_plain_text_from_telegram_html():
    assert notify.plain("💰 <b>Dividends</b>\n• MELS goes ex-dividend on Wed 02 Dec &amp; more") == ("💰 Dividends", "• MELS goes ex-dividend on Wed 02 Dec & more")
    assert notify.plain("🔔 <b>JKH</b> price rises to 20.00") == ("JKH", "🔔  price rises to 20.00")
    assert notify.plain("plain words only") == ("CSE Advisor", "plain words only")


def test_signing_key_made_once(tmp_path):
    k1 = notify.public_key(tmp_path / "v.pem")
    assert len(k1) == 87 and k1.startswith("B") and notify.public_key(tmp_path / "v.pem") == k1


def test_route_trial_then_push_only_with_fallback(S):
    t0 = datetime(2026, 11, 24, 3, 0)
    assert notify.route("<b>x</b>", now=t0) is True                         # no device: Telegram as before
    with S.begin() as s:
        _sub(s)
    ok = lambda sub, payload: "ok"                                           # noqa: E731
    assert notify.route("<b>Day 1</b>\nhello", send=ok, now=t0) is True     # the trial: both
    with S() as s:
        st = notify.state(s)
    assert st["mode"] == "both" and st["trial_from"] == t0.isoformat(timespec="seconds")
    assert notify.route("<b>a</b>", send=ok, now=t0 + timedelta(days=6)) is True
    assert notify.route("<b>a</b>", send=ok, now=t0 + timedelta(days=7)) is False   # a clean week: push only
    fail = lambda sub, payload: "fail"                                       # noqa: E731
    assert notify.route("<b>a</b>", send=fail, now=t0 + timedelta(days=8)) is True  # no device took it: Telegram fallback
    with S() as s:
        assert s.scalar(select(PushSub.fails)) == 1


def test_a_failure_restarts_the_trial_and_gone_subscriptions_are_removed(S):
    t0 = datetime(2026, 11, 24, 3, 0)
    with S.begin() as s:
        _sub(s, n=2)
    res = iter(["ok", "fail"])
    notify.route("<b>a</b>", send=lambda sub, p: next(res), now=t0)
    assert notify.route("<b>a</b>", send=lambda sub, p: "ok", now=t0 + timedelta(days=3)) is True     # the restarted trial: both
    assert notify.route("<b>a</b>", send=lambda sub, p: "ok", now=t0 + timedelta(days=8)) is False    # a clean week since the failure
    with S() as s:
        assert notify.state(s)["mode"] == "push"
    notify.route("<b>a</b>", send=lambda sub, p: "gone", now=t0 + timedelta(days=9))
    with S() as s:
        assert s.scalar(select(PushSub.id)) is None


def test_forced_telegram_skips_push(S):
    with S.begin() as s:
        _sub(s)
    notify.set_mode("telegram")
    called = []
    assert notify.route("<b>a</b>", send=lambda sub, p: called.append(1) or "ok") is True and called == []


def test_send_text_goes_through_push_first(S, monkeypatch):
    sent = []
    monkeypatch.setattr(telegram_bot, "_token", lambda: "t")
    monkeypatch.setattr(telegram_bot, "_chat", lambda: "c")
    monkeypatch.setattr(telegram_bot, "_api", lambda method, data=None, **k: sent.append(data["text"]))
    monkeypatch.setattr(notify, "route", lambda text, **k: False)
    telegram_bot.send_text("<b>alert</b>")
    assert sent == []
    monkeypatch.setattr(notify, "route", lambda text, **k: True)
    telegram_bot.send_text("<b>alert</b>")
    telegram_bot.send_text("reply", chat="c")                                # a reply to a command never goes to push
    assert len(sent) == 2


# ---------------------------------------------------------------- spending cap
def test_cost_and_the_monthly_cap(S, monkeypatch):
    u = NS(input_tokens=1_000_000, output_tokens=100_000, cache_read_input_tokens=1_000_000, cache_creation_input_tokens=0)
    assert llm.cost("claude-sonnet-5-5", u) == pytest.approx(2 + 1 + 0.10)
    monkeypatch.setattr(llm, "has_key", lambda: False)
    with pytest.raises(llm.Off):
        llm.check()
    monkeypatch.setattr(llm, "has_key", lambda: True)
    llm.check()
    llm.record("ask", "claude-sonnet-5-5", {"input_tokens": 2_000_000, "output_tokens": 100_000})   # USD 5.00
    assert llm.month_spend() == pytest.approx(5.0)
    with pytest.raises(llm.CapReached):
        llm.check()
    assert llm.status()["on"] is False and "cap" in llm.status()["why_off"]


# ---------------------------------------------------------------- the brief
def _seed_market(s):
    for code, a, b in (("spx", 6000.0, 6060.0), ("ndx", 21000.0, 20790.0), ("brent", 80.0, 78.4), ("usdlkr", 332.0, 332.5)):
        s.add(MacroDaily(code=code, date=date(2026, 11, 23), close=a))
        s.add(MacroDaily(code=code, date=date(2026, 11, 24), close=b))
    s.add(MarketDaily(date=date(2026, 11, 21), aspi=21000.0))
    s.add(MarketDaily(date=date(2026, 11, 24), aspi=21210.0, advancers=120, decliners=80, foreign_buy=60e6, foreign_sell=30e6))
    s.add(WatchlistItem(user_id="u", symbol="MELS.N0000"))
    s.add(Announcement(id=1, symbol="MELS.N0000", date=datetime(2026, 11, 24, 16, 0), title="Interim financial statements", category="results"))
    from cse_advisor.db import GlobalMove, GlobalStock
    s.add(GlobalStock(symbol="NASDAQ:NVDA", name="NVIDIA"))
    s.add(GlobalMove(symbol="NASDAQ:NVDA", date=date(2026, 11, 24), pct=31.84))                         # stored in percent


class FakeClient:
    def __init__(self, replies):
        self.replies, self.sent = list(replies), []
        self.messages = NS(create=self._create)
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kw):
        self.sent.append(kw)
        return self.replies.pop(0)


def _resp(content, stop="end_turn"):
    return NS(stop_reason=stop, content=content, usage=NS(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0))


def test_brief_rules_part_and_short_text(S):
    with S.begin() as s:
        _seed_market(s)
    d = brief.build("u", date(2026, 11, 25), datetime(2026, 11, 25, 2, 30))
    w = {r["code"]: r for r in d["world"]["rows"]}
    assert w["spx"]["chg"] == pytest.approx(0.01) and d["cse"]["foreign_net"] == 30e6
    assert d["mine"]["announcements"][0]["symbol"] == "MELS.N0000" and [o["market"] for o in d["opens"]] == ["CSE", "US", "LSE", "TSE"]
    assert d["world"]["moves"][0]["pct"] == pytest.approx(0.3184)
    t = brief.short_text(d)
    assert t.startswith("☀️ <b>Morning brief Wed 25 Nov</b>") and "S&P 500 +1.0%" in t and "Nasdaq-100 -1.0%" in t
    assert "ASPI 21,210 (+1.00%), foreign net +30 mn" in t and "Your stocks: 1 announcement" in t and "• NVIDIA +31.8% (11-24)" in t


def test_brief_run_with_ai_summary_stored_and_sent(S, monkeypatch):
    with S.begin() as s:
        _seed_market(s)
    monkeypatch.setattr(llm, "has_key", lambda: True)
    sent = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    fake = FakeClient([_resp([NS(type="thinking", thinking=""), NS(type="text", text="• US shares rose 1% overnight.\n• MELS posted results.")])])
    out = brief.run(date(2026, 11, 25), client=fake)
    assert out == {"day": "2026-11-25", "ai": True, "note": None, "sent": True}
    assert "• US shares rose 1% overnight." in sent[0] and sent[0].startswith("☀️")
    assert "<data>" in fake.sent[0]["messages"][0]["content"] and fake.sent[0]["model"] == "claude-haiku-5-5"
    with S() as s:
        assert s.get(Brief, date(2026, 11, 25)).ai_text.startswith("• US shares") and s.scalar(select(LlmUsage.purpose)) == "brief"
    assert brief.saved()["day"] == "2026-11-25"


def test_brief_without_a_key_still_goes_out(S, monkeypatch):
    monkeypatch.setattr(llm, "has_key", lambda: False)
    monkeypatch.setattr(telegram_bot, "enabled", lambda: False)
    out = brief.run(date(2026, 11, 25), client=FakeClient([]))
    assert out["ai"] is False and "No Claude API key" in out["note"] and out["sent"] is False


# ---------------------------------------------------------------- Ask
def test_ask_runs_tools_and_answers(S, monkeypatch):
    monkeypatch.setattr(llm, "has_key", lambda: True)
    with S.begin() as s:
        s.add(ListedMeta(symbol="MELS.N0000", name="MELSTACORP PLC", sector="Finance", industry="Beverages: Alcoholic"))
        s.add(MarketClose(symbol="MELS.N0000", date=date(2026, 11, 23), close=110.0))
        s.add(MarketClose(symbol="MELS.N0000", date=date(2026, 11, 24), close=112.0))
        s.add(Position(user_id="u", symbol="MELS.N0000", entry_date=date(2026, 1, 5), entry_price=100.0, quantity=50))
        s.add(Position(user_id="other", symbol="MELS.N0000", entry_date=date(2026, 1, 5), entry_price=90.0, quantity=999))
    fake = FakeClient([
        _resp([NS(type="tool_use", id="t1", name="find_stock", input={"query": "melsta"})], stop="tool_use"),
        _resp([NS(type="tool_use", id="t2", name="my_positions", input={})], stop="tool_use"),
        _resp([NS(type="text", text="You hold 50 MELS.N0000 bought at 100.00; it closed at 112.00 on 24 Nov (+12%).")]),
    ])
    out = ask.answer("How is my Melstacorp holding doing?", "u", client=fake)
    assert out["tools_used"] == ["find_stock", "my_positions"] and out["rounds"] == 3 and out["answer"].startswith("You hold 50")
    first = fake.sent[0]
    assert first["model"] == "claude-sonnet-5-5" and first["fallbacks"] == "default" and all(t["strict"] for t in first["tools"])
    results = fake.sent[2]["messages"][-1]["content"]
    assert results[0]["tool_use_id"] == "t2" and '"shares":50' in results[0]["content"] and "999" not in results[0]["content"]
    assert '"MELS.N0000"' in fake.sent[1]["messages"][-1]["content"][0]["content"]
    with S() as s:
        assert s.scalar(select(LlmUsage.purpose)) == "ask"


def test_ask_stops_at_the_cap_and_on_refusal(S, monkeypatch):
    monkeypatch.setattr(llm, "has_key", lambda: True)
    out = ask.answer("anything", "u", client=FakeClient([_resp([], stop="refusal")]))
    assert out["answer"] == "Claude declined to answer this question."
    llm.record("ask", "claude-sonnet-5-5", {"input_tokens": 3_000_000})
    with pytest.raises(llm.CapReached):
        ask.answer("anything", "u", client=FakeClient([]))


def test_tool_overview_and_unknown_symbol(S):
    with S.begin() as s:
        s.add(MarketClose(symbol="JKH.N0000", date=date(2025, 11, 20), close=20.0))
        s.add(MarketClose(symbol="JKH.N0000", date=date(2026, 11, 24), close=18.4))
    out = ask.run_tool("stock_overview", {"symbol": "jkh.n0000"}, "u", date(2026, 11, 24))
    assert '"close":18.4' in out and '"change_1y":-0.08' in out and "not tracked" in out
    assert "no prices" in ask.run_tool("stock_overview", {"symbol": "XXX.N0000"}, "u")
