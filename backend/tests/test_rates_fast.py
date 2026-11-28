"""The fast rates watcher (26 Nov 2026): a decision / inflation headline is alerted at once (before the calendar has the
figure), the calendar confirms or corrects it, nothing is sent twice, a release nobody reports by its usual time raises an
alarm, a failing source raises one alert, and the feed is read with a conditional GET. Real EconomyNext headlines."""
from datetime import date, datetime, timedelta
from email.utils import format_datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from cse_advisor import lk_rates as L
from cse_advisor import alerts, rates_alerts, rates_sensitivity, rates_study, telegram_bot, world_alerts
from cse_advisor.db import AlertEvent, Base, MacroDaily, Preference, RateEvent


@pytest.fixture()
def S(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    Ses = sessionmaker(bind=eng, expire_on_commit=False)
    for mod in (L, rates_alerts, world_alerts, alerts):
        monkeypatch.setattr(mod, "SessionLocal", Ses)
    from cse_advisor import accounts
    monkeypatch.setattr(accounts, "telegram_owner", lambda s: "local")
    sent: list[str] = []
    monkeypatch.setattr(telegram_bot, "enabled", lambda: True)
    monkeypatch.setattr(telegram_bot, "send_text", lambda text, chat=None: sent.append(text))
    monkeypatch.setattr(rates_study, "saved", lambda: None)
    monkeypatch.setattr(rates_sensitivity, "saved", lambda: None)
    monkeypatch.setattr(rates_alerts, "signals", lambda **k: {})
    with Ses.begin() as s:
        s.add(MacroDaily(code=L.OPR, date=date(2026, 9, 30), close=8.75))
    return Ses, sent


def rss(*items: tuple[str, str, datetime]) -> str:
    out = []
    for i, (title, body, pub) in enumerate(items):
        out.append(f"<item><title>{title}</title><link>https://economynext.com/a-{i}-{abs(hash(title)) % 10**6}/</link>"
                   f"<pubDate>{format_datetime(pub.replace(tzinfo=__import__('datetime').timezone.utc))}</pubDate>"
                   f"<content:encoded><![CDATA[{body}]]></content:encoded></item>")
    return "<rss><channel>" + "".join(out) + "</channel></rss>"


def keys(Ses) -> list[str]:
    with Ses() as s:
        return [k for (k,) in s.execute(select(AlertEvent.key).order_by(AlertEvent.id))]


# ---------------------------------------------------------------- the headline rules, on real headlines since 2019
@pytest.mark.parametrize("title,opr,want", [
    ("Sri Lanka Central Bank raises key policy rate, SRR citing high inflation, credit growth", 8.75, ("decision", "up", None)),
    ("Sri Lanka Central Bank keeps policy rate steady; expects inflation high until Q1-2027", 8.75, ("decision", "hold", 8.75)),
    ("Sri Lanka CB keeps key policy rate steady amid depreciation pressure, lower inflation", 7.75, ("decision", "hold", 7.75)),
    ("Sri Lanka’s Central Bank keeps its OPR unchanged at 7.75, as expected", 7.75, ("decision", "hold", 7.75)),
    ("Sri Lanka policy rate unchanged, watching global trade turnout", 8.0, ("decision", "hold", 8.0)),
    ("Sri Lanka central bank cuts rates with new 8.00-pct policy rate from November", 8.25, ("decision", "down", 8.0)),
    ("Sri Lanka central bank cuts policy rate 100bp to 10-pct", 11.0, ("decision", "down", 10.0)),
    ("Sri Lanka cuts policy rates 250 basis points amid BOP surplus", 15.5, ("decision", "down", 13.0)),
    ("Sri Lanka central bank keeps policy rate at 7.75-pct, expects decision to push up inflation", 8.0, ("decision", "hold", None)),
    ("Sri Lanka’s national inflation rises to 41-month high of 8.5-pct in October; transport leads", 8.75, ("ncpi", 8.5, "October")),
    ("Sri Lanka inflation 5.4-pct in April 2026 after sharp fuel price hike", 8.75, ("cpi", 5.4, "April")),
    ("Sri Lanka inflation down to 25.2-pct in May 2023", 8.75, ("cpi", 25.2, "May")),
    ("Sri Lanka inflation hits 15.1-pct in Feb 2022, a 13-year high", 8.75, ("cpi", 15.1, "February")),
])
def test_headlines_that_announce(title, opr, want):
    h = L.headline_release({"title": title, "url": "u", "body": ""}, opr)
    assert h is not None
    got = (h["kind"], h["move"], h["rate"]) if h["kind"] == "decision" else (h["kind"], h["value"], h["month"])
    assert got == want


@pytest.mark.parametrize("title", [
    "Fed keeps policy rate unchanged as Trump slams Powell as stupid",
    "Sri Lanka stocks fall as US Fed keeps rates unchanged",
    "Sri Lanka central bank likely to keep rates steady: analysts",
    "Sri Lanka lawmaker questions central bank rate, SRR hike over debt costs, SME hit",
    "Sri Lanka rate hike aimed at curbing oil spillovers, anchoring inflation expectations",
    "Sri Lanka stocks open 0.69-pct down after surprise central bank rate hike",
    "Sri Lanka market rates rose after May hike: Central bank",
    "Sri Lanka inflation projected to reach 9-pct by month-end: Central Bank Governor",
    "Sri Lanka food inflation 10.2-pct in October",
    "Sri Lanka inflation 2.1-pct over 38-months, prices drop in October",
    "Sri Lanka 2025 growth kept at 3.9-pct, inflation slashed to 0.5-pct in ADB forecast",
    "Sri Lanka rupee closes at 332.60/65 to US dollar spot, bond yields rise",
])
def test_headlines_that_do_not(title):
    assert L.headline_release({"title": title, "url": "u", "body": ""}, 8.75) is None


def test_the_rate_is_read_from_the_article():
    body = ("ECONOMYNEXT – Sri Lanka’s Central Bank raised its key monetary policy rate by 25 basis points on Friday (20) ... "
            "raised the Overnight Policy Rate (OPR) by 25 basis points to 9.00 percent.")
    h = L.headline_release({"title": "Sri Lanka Central Bank raises key policy rate, SRR citing high inflation, credit growth", "url": "u", "body": body}, 8.75)
    assert h["rate"] == 9.0


# ---------------------------------------------------------------- first word -> confirmed -> correction
HIKE = "Sri Lanka Central Bank raises key policy rate, SRR citing high inflation, credit growth"
HIKE_BODY = "The Monetary Policy Board raised the Overnight Policy Rate (OPR) by 25 basis points to 9.00 percent."


def cal(actual, d):
    return {"result": [{"title": "Interest Rate Decision", "date": f"{d}T02:00:00.000Z", "actual": actual, "previous": 8.75, "forecast": 8.75}]}


def test_a_decision_headline_is_alerted_at_once_then_confirmed_without_a_repeat(S):
    Ses, sent = S
    now = datetime.utcnow()
    d = L.colombo_date(now - timedelta(minutes=10))
    L.poll_policy(js=cal(None, d), bars=[], monthly={})               # scheduled, consensus hold at 8.75
    out = L.poll_feed(xml=rss((HIKE, HIKE_BODY, now - timedelta(minutes=10))))
    assert out["releases"] == 1
    assert keys(Ses) == [f"rates:decision:{d}"]
    assert "raised the policy rate (OPR) 25 bp to 9.00%" in sent[-1] and "a surprise" in sent[-1] and "First word: EconomyNext" in sent[-1]
    with Ses() as s:
        row = s.get(RateEvent, f"decision:{d}")
        assert (row.actual, row.source, row.forecast) == (9.0, "headline", 8.75)
        assert L.last(s, L.OPR)[1] == 9.0
    n = len(sent)
    L.poll_feed(xml=rss((HIKE, HIKE_BODY, now - timedelta(minutes=10))))  # the same feed again
    L.poll_policy(js=cal(None, d), bars=[], monthly={})               # the calendar still empty: the figure stays
    L.poll_policy(js=cal(9.0, d), bars=[], monthly={})                # the calendar confirms: nothing new
    assert len(sent) == n and keys(Ses) == [f"rates:decision:{d}"]
    with Ses() as s:
        assert s.get(RateEvent, f"decision:{d}").source == "calendar"


def test_a_different_confirmed_figure_goes_out_as_a_correction(S):
    Ses, sent = S
    now = datetime.utcnow()
    d = L.colombo_date(now - timedelta(minutes=5))
    L.poll_policy(js=cal(None, d), bars=[], monthly={})
    L.poll_feed(xml=rss((HIKE, HIKE_BODY, now - timedelta(minutes=5))))
    L.poll_policy(js=cal(9.25, d), bars=[], monthly={})
    assert keys(Ses)[-1] == f"rates:decision:{d}:correction"
    assert "CORRECTION" in sent[-1] and "9.25%" in sent[-1]


def test_a_headline_without_a_figure_is_a_flash_and_the_calendar_follows(S):
    Ses, sent = S
    now = datetime.utcnow()
    d = L.colombo_date(now - timedelta(minutes=5))
    L.poll_feed(xml=rss(("Sri Lanka central bank raises reserve ratio to 3-pct to absorb Rs150bn liquidity", "the SRR to 3 percent", now - timedelta(minutes=5))))
    assert keys(Ses) == [f"rates:flash:decision:{d}"]
    assert "EconomyNext reports CBSL raised a policy setting" in sent[-1] and "https://economynext.com/" in sent[-1]
    L.poll_policy(js=cal(9.0, d), bars=[], monthly={})
    assert keys(Ses)[-1] == f"rates:decision:{d}"


def test_old_headlines_are_not_alerted(S):
    Ses, sent = S
    L.poll_feed(xml=rss((HIKE, HIKE_BODY, datetime.utcnow() - timedelta(days=2))))
    assert keys(Ses) == [] and sent == []


def test_an_inflation_headline_fills_the_due_release(S):
    Ses, sent = S
    now = datetime.utcnow()
    d = L.colombo_date(now)
    with Ses.begin() as s:
        s.add(RateEvent(id=f"ncpi:{d}", kind="ncpi", date=d, title="NCPI Inflation Rate YoY", previous=8.1))
    L.poll_feed(xml=rss(("Sri Lanka’s national inflation rises to 41-month high of 8.5-pct in October; transport leads", "", now - timedelta(minutes=3))))
    assert keys(Ses) == [f"rates:ncpi:{d}"]
    assert "NCPI (national) inflation 8.5% a year" in sent[-1] and "Up 0.4 pp" in sent[-1]
    L.poll_policy(js={"result": [{"title": "NCPI Inflation Rate YoY", "date": f"{d}T10:00:00.000Z", "actual": 8.5, "previous": 8.1}]}, bars=[], monthly={})
    assert keys(Ses) == [f"rates:ncpi:{d}"]


# ---------------------------------------------------------------- the watch, the alarm, the watchdog
def test_release_watch_only_on_a_release_day(S, monkeypatch):
    Ses, _ = S
    calls = []
    monkeypatch.setattr(L, "poll_policy", lambda **k: calls.append(("cal", k)) or {})
    monkeypatch.setattr(L, "poll_feed", lambda **k: calls.append(("feed", k)) or {})
    now = datetime(2026, 11, 20, 7, 32)
    assert L.release_watch(now) == {"due": False}
    with Ses.begin() as s:
        s.add(RateEvent(id="decision:2026-11-20", kind="decision", date=date(2026, 11, 20), title="Interest Rate Decision", previous=8.75))
    assert L.release_watch(now.replace(hour=5))["skipped"] == "night"
    out = L.release_watch(now)
    assert out["watching"] == ["decision:2026-11-20"] and [c[0] for c in calls] == ["cal", "feed"] and calls[0][1]["policy"] is True
    assert L.release_watch(datetime(2026, 11, 21, 10, 7))["skipped"].startswith("every 15")   # the day after: every 15 minutes
    calls.clear()
    L.release_watch(datetime(2026, 11, 21, 10, 15))
    assert len(calls) == 2


def test_a_release_nobody_reports_raises_one_alarm(S):
    Ses, sent = S
    with Ses.begin() as s:
        s.add(RateEvent(id="decision:2026-11-20", kind="decision", date=date(2026, 11, 20), title="Interest Rate Decision", previous=8.75))
    assert L.missing_check(datetime(2026, 11, 20, 8, 50)) == {"late": 0}
    L.missing_check(datetime(2026, 11, 20, 9, 2))
    L.missing_check(datetime(2026, 11, 20, 9, 30))
    assert keys(Ses) == ["rates:missing:decision:2026-11-20"]
    assert "none of the app's sources" in sent[-1]


def test_a_failing_source_raises_one_alert_and_clears(S, monkeypatch):
    Ses, sent = S
    monkeypatch.setattr(L, "_in_hours", lambda now: True)
    monkeypatch.setattr(L, "fetch_feed", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("403 Forbidden")))
    L.poll_feed(force=True)
    assert keys(Ses) == []                                         # one failure: nothing yet
    with Ses.begin() as s:                                         # ... failing for an hour
        p = s.get(Preference, "rates_err:feed")
        p.value = {**p.value, "since": (datetime.utcnow() - timedelta(minutes=60)).isoformat(timespec="seconds")}
    L.poll_feed(force=True)
    L.poll_feed(force=True)
    assert keys(Ses) == [f"rates:outage:feed:{date.today()}"] and "cannot read EconomyNext" in sent[-1]
    with Ses() as s:
        assert L.errors(s)["feed"]["error"].startswith("403")
    monkeypatch.setattr(L, "fetch_feed", lambda *a, **k: rss())
    L.poll_feed(force=True)
    with Ses() as s:
        assert L.errors(s) == {} and L.watch_status(s)["last"]["feed"]


def test_the_feed_is_read_with_a_conditional_get(monkeypatch):
    class R:
        def __init__(self, code, text="", headers=None):
            self.status_code, self.text, self.headers = code, text, headers or {}

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(self.status_code)
    seen = []
    replies = [R(200, "<rss>one</rss>", {"etag": "W/1", "last-modified": "Wed, 25 Nov 2026 10:00:00 GMT"}), R(304)]
    monkeypatch.setattr(L, "_feed_cache", {})
    monkeypatch.setattr(L.httpx, "get", lambda url, headers=None, **k: seen.append(headers) or replies.pop(0))
    assert L.fetch_feed() == "<rss>one</rss>"
    assert L.fetch_feed() == "<rss>one</rss>"
    assert seen[1]["If-None-Match"] == "W/1" and "If-Modified-Since" in seen[1]
