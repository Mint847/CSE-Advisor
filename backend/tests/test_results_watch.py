"""The results watcher (stage R3): a new statement in cse.lk's market-wide list -> read -> inbox + one grouped Telegram
message; never twice; scanned statements still alert; rule scopes and grades; results-due dates."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import alerts, earnings_data, results_watch, telegram_bot
from cse_advisor.analysis import earnings
from cse_advisor.analysis.eps_reader import q_back
from cse_advisor.db import AlertEvent, Base, EarningsQuarter, FinancialReport, ListedMeta, MarketClose, UserAlert

SEP26, JUN26 = date(2026, 9, 30), date(2026, 6, 30)
NOW = datetime(2026, 11, 10, 15, 40)
ASHO = [27.0806, 90.9072, 134.2764, 170.573, 134.5627, 188.7897, 197.1883, 325.2386, 257.9286]            # Jun-24 .. Jun-26
EPS_LINE = "845.78 Basic and Diluted Earnings per Share 538.95 323.35 281.02 188.79"
FILL = "\n".join(f"Note {i}: prepared under SLFRS, subject to audit." for i in range(60))


def fa(rid, short, mins_ago, title="Interim Financial Statements for the Quarter ended 30th September 2026"):
    t = NOW - timedelta(minutes=mins_ago)
    return {"id": rid, "path": f"cmt/{rid}.pdf", "fileText": title, "symbol": short, "uploadedDate": t.strftime("%d %b %Y %I:%M:%S %p"),
            "authorizedDate": t.strftime("%d %b %Y %I:%M:%S %p")}


@pytest.fixture()
def W(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, expire_on_commit=False)
    for mod in (earnings_data, results_watch, alerts):
        monkeypatch.setattr(mod, "SessionLocal", S)
    from cse_advisor import accounts
    monkeypatch.setattr(accounts, "telegram_owner", lambda s: "local")
    monkeypatch.setattr(accounts, "user_symbols", lambda s, uid: ["ASHO.N0000"] if uid == "local" else [])
    sent: list[str] = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    texts = {}
    monkeypatch.setattr(earnings_data, "client", lambda: type("C", (), {"document_text": staticmethod(lambda path, **k: texts.get(path, ""))})())
    monkeypatch.setattr(results_watch, "in_window", lambda now: True)
    earnings._peers.update(at=0.0, key=None, data=None)
    with S.begin() as s:
        for sym in ("ASHO.N0000", "SMOT.N0000", "LPL.N0000"):
            s.add(ListedMeta(symbol=sym, name=sym, sector="Consumer Durables"))
        for i, v in enumerate(ASHO):
            s.add(EarningsQuarter(symbol="ASHO.N0000", period_end=q_back(JUN26, len(ASHO) - 1 - i), eps=v, source="tv", status="verified"))
        for sym in ("SMOT.N0000", "LPL.N0000"):
            for i in range(8):
                s.add(EarningsQuarter(symbol=sym, period_end=q_back(JUN26, i), eps=1.0 + i * 0.01, source="tv", status="verified"))
        s.add(MarketClose(symbol="ASHO.N0000", date=date(2026, 11, 10), close=2991.5, volume=3051, source="cse"))
    texts.update({"cmt/53486.pdf": FILL + "\n" + EPS_LINE + "\n" + FILL, "cmt/53463.pdf": FILL + "\nBasic earnings per share 1.30 1.04 2.5 2.0\n" + FILL})
    return {"S": S, "sent": sent, "texts": texts}


def run(feed, now=NOW):
    return results_watch.notify(earnings_data.read_new(feed), now)


def test_a_new_statement_alerts_once_with_the_card(W):
    out = run([fa(53486, "ASHO", 16)])
    assert out == {"events": 1, "telegram": 1}
    msg = W["sent"][0]
    assert "<b>ASHO</b> JUL-SEP 26 results" in msg and "EPS (LKR) 281.0200" in msg and "TTM 1,061.3755 → fwd 1,145.2072" in msg and "STRONG BEAT" in msg
    assert "cmt/53486.pdf" in msg and "caught up late" not in msg
    with W["S"]() as s:
        ev = s.scalars(select(AlertEvent)).all()
        assert len(ev) == 1 and ev[0].kind == "results" and ev[0].key == "res:53486" and "STRONG BEAT" in ev[0].text
        d = ev[0].data                                                     # the figures the inbox sorts, chips and folds on
        assert d["grade"] == "STRONG BEAT" and d["needs_check"] is False and d["eps"] == 281.02 and d["rank"] > 0 and d["label"] == "JUL-SEP 26"
        rule = s.scalars(select(UserAlert)).one()                     # the owner's default rule, made once
        assert rule.symbol == "*" and rule.params == {"min_grade": "any"} and rule.fired_count == 1
    # a restart / the evening pass: the same statement again -> nothing new
    with W["S"].begin() as s:
        s.get(FinancialReport, 53486).eps_status = None
    assert run([fa(53486, "ASHO", 16)]) == {"events": 0, "telegram": 0} and len(W["sent"]) == 1


def test_several_at_once_make_one_grouped_message_best_first(W):
    out = run([fa(53463, "SMOT", 5), fa(53486, "ASHO", 16), fa(53561, "LPL", 2)])       # LPL: no text = scanned
    assert out["events"] == 3 and out["telegram"] == 3 and len(W["sent"]) == 1
    msg = W["sent"][0]
    assert msg.startswith("📊 <b>3 new results</b>")
    assert msg.index("ASHO") < msg.index("SMOT") < msg.index("LPL")                    # ranked; the unreadable one last
    assert "Figures need a check: the statement is a scanned image" in msg
    with W["S"]() as s:
        lpl = s.scalars(select(AlertEvent).where(AlertEvent.symbol == "LPL.N0000")).one()
        assert lpl.data["needs_check"] is True and "scanned" in lpl.data["why"]


def test_late_statements_say_so_and_old_ones_are_not_alerted(W):
    run([fa(53486, "ASHO", 16 + 6 * 60)])                                               # posted 6 hours ago (the PC was off)
    assert "caught up late" in W["sent"][0]
    with W["S"].begin() as s:
        s.add(FinancialReport(id=1, symbol="SMOT.N0000", kind="quarterly", title="Interim Financial Statements for the Quarter ended 30th September 2026",
                              path="cmt/53463.pdf", uploaded=NOW - timedelta(days=5)))
    assert run([]) == {"events": 0, "telegram": 0}                                       # read, but 5 days old: no alert


def test_rule_scopes_and_minimum_grade(W):
    with W["S"].begin() as s:
        s.add(UserAlert(user_id="local", symbol="*", kind="results", params={"min_grade": "strong"}))
        s.add(UserAlert(user_id="bob", symbol="SMOT.N0000", kind="results", params={"min_grade": "any"}))
        s.add(UserAlert(user_id="amy", symbol="@lists", kind="results", params={"min_grade": "any"}))
        s.add(UserAlert(user_id="cat", symbol="ASHO.N0000", kind="results", params={"min_grade": "strong"}, active=False))
        from cse_advisor.db import Preference
        s.add(Preference(key=results_watch.DEFAULT_KEY, value=True))                     # the owner already chose "strong only"
    run([fa(53463, "SMOT", 5), fa(53486, "ASHO", 16)])
    with W["S"]() as s:
        got = sorted((e.user_id, e.symbol) for e in s.scalars(select(AlertEvent)))
    assert got == [("bob", "SMOT.N0000"), ("local", "ASHO.N0000")]                     # amy's lists hold nothing; cat's rule is off
    assert "SMOT" not in W["sent"][0]


def test_rule_validation():
    assert alerts.clean_params("results", {"min_grade": "beat"}) == {"min_grade": "beat"}
    with pytest.raises(ValueError):
        alerts.clean_params("results", {"min_grade": "huge"})
    assert alerts.describe("results", {"min_grade": "strong"}) == "new quarterly results graded STRONG BEAT"


def test_results_due_from_last_years_release(W):
    with W["S"].begin() as s:
        q = s.scalar(select(EarningsQuarter).where(EarningsQuarter.symbol == "ASHO.N0000", EarningsQuarter.period_end == date(2025, 9, 30)))
        q.released_at = datetime(2025, 10, 15, 14, 48)
    with W["S"]() as s:
        d = results_watch.next_due(s, "ASHO.N0000", date(2026, 10, 10))
        assert d["period"] == "2026-09-30" and d["expected"] == "2026-10-15" and d["basis"] == "same quarter last year" and d["days"] == 5
        assert results_watch.next_due(s, "SMOT.N0000", date(2026, 10, 10))["basis"] == "CSE deadline"
    out = results_watch.due_heads_up(date(2026, 10, 10))
    assert out == {"local": 1} and "ASHO JUL-SEP 26: ~2026-10-15" in W["sent"][0]
    assert results_watch.due_heads_up(date(2026, 10, 10)) == {"local": 1} and len(W["sent"]) == 1      # once a day


def test_poll_records_its_time_and_respects_the_hours(W, monkeypatch):
    monkeypatch.setattr(earnings_data, "client", lambda: type("C", (), {"financial_announcements": staticmethod(lambda: []),
                                                                         "document_text": staticmethod(lambda p, **k: "")})())
    assert results_watch.poll(force=True)["read"] == 0
    with W["S"]() as s:
        assert results_watch.last_poll(s) is not None
    monkeypatch.setattr(results_watch, "in_window", lambda now: False)
    assert results_watch.poll() == {"skipped": "outside the watch hours"}


# ---------------------------------------------------------------- inbox entries written before they carried their details
@pytest.mark.parametrize("text,want", [
    ("JUL-SEP 26 results: EPS -1.92 (YoY -4%, QoQ +34%), P/E 11.73 · LOSS · RICH",
     {"label": "JUL-SEP 26", "eps": -1.92, "yoy_q": -0.04, "qoq": 0.34, "pe": 11.73, "grade": "LOSS", "valuation": "RICH", "reaction": None,
      "rank": 10, "needs_check": False, "late": False}),
    ("JUL-SEP 26 results: EPS 0.94 (YoY -4%, QoQ -74%), P/E 7.69 · IN LINE · CHEAP",
     {"eps": 0.94, "grade": "IN LINE", "valuation": "CHEAP", "rank": 60}),
    ("JUL-SEP 26 results (caught up late: posted Thu 12 Nov 08:04): EPS -0.62 (YoY -110%, QoQ -16%) · LOSS",
     {"eps": -0.62, "yoy_q": -1.10, "pe": None, "grade": "LOSS", "late": True}),
    ("JUL-SEP 26 results: EPS 0.29 (YoY up from a very small base, QoQ up from a very small base), P/E 19.36 · STRONG BEAT · RICH · MOVING",
     {"yoy_q": None, "grade": "STRONG BEAT", "reaction": "MOVING", "rank": 60}),
    ("JUL-SEP 26 results out: figures need a check (EPS read as 1.38 but not confirmed).",
     {"needs_check": True, "eps_read": 1.38, "why": "EPS read as 1.38 but not confirmed"}),
    ("results, quarter to 2026-06-30: profit LKR 706M (+69% YoY), EPS 1.31", None),             # the evening digest's own wording: left alone
])
def test_older_results_entries_are_read_back_from_their_text(text, want):
    got = results_watch.parse_inbox_text(text)
    if want is None:
        assert got is None
    else:
        assert {k: got.get(k) for k in want} == pytest.approx(want) if all(isinstance(v, (int, float)) for v in want.values() if v is not None) else {k: got.get(k) for k in want} == want


def test_backfill_fills_recent_results_entries_once(W):
    with W["S"].begin() as s:
        s.add(FinancialReport(id=777, symbol="SPEN.N0000", kind="quarterly", title="Interim Financial Statements for the Quarter ended 30th September 2026", path="cmt/777.pdf"))
        s.add(AlertEvent(user_id="local", symbol="SPEN.N0000", kind="results", key="res:777", text="JUL-SEP 26 results: EPS 0.94 (YoY -4%, QoQ -74%), P/E 7.69 · IN LINE · CHEAP"))
        s.add(AlertEvent(user_id="local", symbol="X.N0000", kind="results", key="eve:x", text="results, quarter to 2026-06-30: profit LKR 706M (+69% YoY), EPS 1.31"))
    assert results_watch.backfill_event_data() == 1 and results_watch.backfill_event_data() == 0
    with W["S"]() as s:
        e = s.scalars(select(AlertEvent).where(AlertEvent.key == "res:777")).one()
        assert e.data["grade"] == "IN LINE" and e.data["url"].endswith("cmt/777.pdf")
