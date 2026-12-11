"""Alerts for Sri Lanka rates (alert kind `rates`, inbox heading "Rates & macro").

Everything goes to the inbox. What also goes to Telegram depends on the rule's `telegram` setting:
  "big" (the default, the user's choice 23 Nov 2026): rate decisions, their heads-up and inflation releases always;
        T-bill auctions and bond yields only on big moves (settings rates.alert_*_bp);
  "all": everything; "decisions": decisions, heads-ups and inflation only; "none": inbox only.
Each item carries a level ("decision" | "big" | "routine") that the rule's setting is checked against.

signals(): alerts when the picture really changes (level "big", each change once; state in Preference
rates_signal_state): the bill market's pricing flips (none / hike / cut), the real policy rate changes sign, a T-bill
auction sells under 75% of the offer, or shares vs T-bills flips (the yield gap crosses zero by more than 0.5 pp)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import lk_rates as L
from .db import Preference, RateEvent, SessionLocal, UserAlert

DEFAULT_KEY = "rates_default_rule_made"


def ensure_default_rule() -> None:
    from . import accounts
    with SessionLocal.begin() as s:
        if s.get(Preference, DEFAULT_KEY) is not None:
            return
        owner = accounts.telegram_owner(s)
        if s.scalar(select(UserAlert.id).where(UserAlert.user_id == owner, UserAlert.kind == "rates")) is None:
            s.add(UserAlert(user_id=owner, symbol="*", kind="rates", params={"telegram": "big"}))
        s.add(Preference(key=DEFAULT_KEY, value=True))


def send(items: list[dict[str, Any]]) -> dict[str, Any]:
    from . import world_alerts
    if not items:
        return {"events": 0, "telegram": 0}
    ensure_default_rule()
    return world_alerts.emit_many(items, head="🏦 <b>{n} rate updates</b>")


def _bp(v: float | None) -> str:
    return "–" if v is None else f"{v:+.0f} bp"


def _study_line(kind: str) -> str | None:
    from .rates_study import saved
    st = saved()
    row = ((st or {}).get("by_kind") or {}).get(kind) or {}
    a = (row.get("^ASPI") or {}).get("20")
    b = (row.get("sector:BNK") or {}).get("20")
    if not a or not a.get("n"):
        return None
    txt = f"after past {kind}s ({a['n']}), the ASPI was {a['median'] * 100:+.1f}% (median) 20 sessions later"
    if b and b.get("n"):
        txt += f", banks {b['median'] * 100:+.1f}%"
    return txt + (" (few cases)" if a["n"] < 5 else "")


def _before_open(now: datetime | None = None) -> str | None:
    """'The CSE opens at 09:30, in 1 h 36 min.' on a weekday morning before the open."""
    now = now or L._colombo_now()
    if now.weekday() >= 5:
        return None
    opens = now.replace(hour=9, minute=30, second=0, microsecond=0)
    if not (now.replace(hour=5, minute=0) <= now < opens):
        return None
    mins = int((opens - now).total_seconds() // 60)
    return f"The CSE opens at 09:30, in {mins // 60} h {mins % 60:02d} min" if mins >= 60 else f"The CSE opens at 09:30, in {mins} min"


def _mine_sensitive(s: Session, kind: str, n: int = 4) -> str | None:
    """The owner's stocks (watch lists and holdings) with a clear link to T-bill yields, most sensitive first."""
    from . import accounts
    from .rates_sensitivity import saved
    rows = [r for r in ((saved() or {}).get("rows") or []) if r.get("clear") and r.get("beta") is not None]
    if not rows:
        return None
    try:
        owner = accounts.telegram_owner(s)
        mine = set(accounts.watchlist_symbols(s, owner))
        from .db import Position
        mine |= set(s.scalars(select(Position.symbol).where(Position.user_id == owner, Position.closed.is_(False))))
    except Exception:  # noqa: BLE001
        return None
    hit = sorted((r for r in rows if r["symbol"] in mine), key=lambda r: r["beta"])[:n]
    if not hit:
        return None
    side = "rising" if kind == "hike" else "falling"
    parts = [f"{r['symbol'].split('.')[0]} {r['beta'] * 100:+.1f}%" for r in hit]
    return f"Your most rate-sensitive stocks (weekly move per 1 pp of {side} T-bill yields, past years): " + ", ".join(parts)


def decision_item(s: Session, e: dict[str, Any]) -> dict[str, Any]:
    w = L.decision_words(float(e["actual"]), e.get("previous"), e.get("forecast"))
    kind = "hike" if (w["change_bp"] or 0) > 0 else "cut" if (w["change_bp"] or 0) < 0 else "hold"
    extra = []
    tb = L.last(s, L.BILLS[12])
    if tb:
        extra.append(f"12-month T-bill {tb[1]:.2f}% ({tb[0]:%d %b})")
    line = _study_line(kind) if kind != "hold" else None
    text = w["text"] + "." + (f" {'; '.join(extra)}." if extra else "") + (f" History: {line}." if line else "")
    if kind != "hold" and (mine := _mine_sensitive(s, kind)):
        text += f" {mine}."
    if (bo := _before_open()):
        text += f" {bo}."
    src = ""
    if e.get("source") == "headline":
        src = f" (First word: EconomyNext, \u201c{e.get('title', '')[:120]}\u201d; the calendar confirms later.)"
    text += src
    icon = "🔺" if kind == "hike" else "🔻" if kind == "cut" else "⏸️"
    key = f"rates:decision:{e['date']}" + (":correction" if e.get("correction") else "")
    head = "Policy rate CORRECTION" if e.get("correction") else "Policy rate"
    return {"kind": "rates", "symbol": None, "inbox": ("Correction: " if e.get("correction") else "") + text, "key": key, "tg_level": "decision",
            "rank": 100, "data": {"type": "decision", "rate": e["actual"], "previous": e.get("previous"), "forecast": e.get("forecast"),
                                  "change_bp": w["change_bp"], "surprise_bp": w["surprise_bp"], "date": str(e["date"]), "url": e.get("url"),
                                  "source": e.get("source") or "calendar"},
            "telegram": f"{icon} <b>{head}</b> {text}"}


def inflation_item(s: Session, e: dict[str, Any]) -> dict[str, Any]:
    name = "CCPI (Colombo)" if e["kind"] == "cpi" else "NCPI (national)"
    opr = L.value_on_or_before(s, L.OPR, e["date"])
    real = f"; real policy rate {opr[1] - float(e['actual']):+.2f}%" if opr else ""
    fc = f", forecast {e['forecast']}%" if e.get("forecast") is not None else ""
    text = f"{name} inflation {e['actual']}% a year (previous {e.get('previous')}%{fc}){real}."
    if e.get("previous") is not None and (gap := float(e["actual"]) - float(e["previous"])):
        text += f" {'Up' if gap > 0 else 'Down'} {abs(gap):.1f} pp on the month before."
    if e.get("source") == "headline":
        text += " (First word: EconomyNext headline; the calendar confirms later.)"
    if e.get("correction"):
        text = "Correction: " + text
    return {"kind": "rates", "symbol": None, "inbox": text, "key": f"rates:{e['kind']}:{e['date']}" + (":correction" if e.get("correction") else ""),
            "tg_level": "decision", "rank": 80,
            "data": {"type": e["kind"], "actual": e["actual"], "previous": e.get("previous"), "date": str(e["date"])},
            "telegram": f"📈 <b>Inflation</b> {text}"}


def due_item(s: Session, r: RateEvent, today: date) -> dict[str, Any] | None:
    when = "today" if r.date == today else "tomorrow"
    if r.kind == "decision":
        cur = L.last(s, L.OPR)
        fc = f"consensus {'hold' if cur and r.forecast is not None and abs(r.forecast - cur[1]) < 1e-9 else 'a move'} at {r.forecast:.2f}%" \
            if r.forecast is not None else "no consensus published yet"
        tb = L.last(s, L.BILLS[12])
        text = f"CBSL announces its policy rate decision {when} ({r.date:%a %d %b}; usually early morning Colombo time). "
        text += (f"Now {cur[1]:.2f}%; " if cur else "") + fc + (f"; 12-month T-bill {tb[1]:.2f}%." if tb else ".")
        try:
            from .rates_outlook import preview
            pv = preview(s, today)
            if pv:
                text += f" Going in: {pv['text']}"
        except Exception:  # noqa: BLE001
            pass
        return {"kind": "rates", "symbol": None, "inbox": text, "key": f"rates:due:{r.id}", "tg_level": "decision", "rank": 90,
                "data": {"type": "due", "date": str(r.date)}, "telegram": f"⏰ <b>Policy rate</b> {text}"}
    text = f"CCPI inflation for last month is published {when} ({r.date:%a %d %b}); previous {r.previous}%."
    return {"kind": "rates", "symbol": None, "inbox": text, "key": f"rates:due:{r.id}", "tg_level": "routine", "rank": 10,
            "data": {"type": "due", "date": str(r.date)}, "telegram": f"⏰ {text}"}


def releases(events: list[dict[str, Any]]) -> dict[str, Any]:
    if not events:
        return {"events": 0, "telegram": 0}
    recent = date.today() - timedelta(days=3)                   # an old release found late is stored, not announced
    with SessionLocal() as s:
        items = []
        for e in events:
            if e["actual"] is None or e["date"] < recent:
                continue
            if not e.get("correction") and _sent(s, f"rates:{e['kind']}:{e['date']}"):
                continue                                              # the headline had it first
            if e["kind"] == "decision":
                items.append(decision_item(s, e))
            elif e["kind"] in ("cpi", "ncpi"):
                items.append(inflation_item(s, e))
            elif e["kind"] in ("gdp", "crr"):                         # GDP growth and the reserve ratio: with their surprise
                from . import releases
                row = next((r for r in releases.scored(releases._released(s, [e["kind"]])) if r["id"] == e["id"]), None)
                if row:
                    it = releases.item(row)
                    it["key"] = f"rates:{e['kind']}:{e['date']}"
                    it["tg_level"] = "decision" if e["kind"] == "crr" else it["tg_level"]
                    items.append(it)
    return send(items)


def _sent(s: Session, key: str) -> bool:
    from .db import AlertEvent
    return s.scalar(select(AlertEvent.id).where(AlertEvent.key == key).limit(1)) is not None


def flashes(hs: list[dict[str, Any]]) -> dict[str, Any]:
    """A headline announcing a CBSL action (or an inflation figure) the app could not turn into a confirmed number: say
    so at once, with the link; the figures follow from the calendar. One per kind a day."""
    items = []
    with SessionLocal() as s:
        for h in hs:
            if h["kind"] == "decision":
                if _sent(s, f"rates:decision:{h['date']}"):
                    continue
                what = {"up": "raised", "down": "cut", "hold": "kept"}[h["move"]]
                text = (f"EconomyNext reports CBSL {what} {'the policy rate' if h['policy'] else 'a policy setting'}: \u201c{h['title']}\u201d. "
                        "The app has no confirmed figure yet; it follows from the calendar.")
                if (bo := _before_open()):
                    text += f" {bo}."
                items.append({"kind": "rates", "symbol": None, "inbox": text, "key": f"rates:flash:decision:{h['date']}", "tg_level": "decision",
                              "rank": 110, "data": {"type": "flash", "url": h.get("url"), "date": str(h["date"])},
                              "telegram": f"⚡ <b>CBSL</b> {text}" + (f"\n{h['url']}" if h.get("url") else "")})
            else:
                if _sent(s, f"rates:{h['kind']}:{h['date']}"):
                    continue
                name = "National (NCPI)" if h["kind"] == "ncpi" else "Colombo (CCPI)"
                text = f"{name} inflation {h['value']}% in {h['month']}, per EconomyNext: \u201c{h['title']}\u201d."
                items.append({"kind": "rates", "symbol": None, "inbox": text, "key": f"rates:flash:{h['kind']}:{h['month']}", "tg_level": "decision",
                              "rank": 85, "data": {"type": "flash", "url": h.get("url"), "date": str(h["date"])},
                              "telegram": f"⚡ <b>Inflation</b> {text}" + (f"\n{h['url']}" if h.get("url") else "")})
    return send(items)


def missing(late: list[dict[str, Any]]) -> dict[str, Any]:
    """A decision / inflation figure past the time it is normally out, with nothing from any source: one alert each."""
    items = []
    with SessionLocal() as s:
        for x in late:
            if _sent(s, f"rates:flash:decision:{x['date']}") and x["kind"] == "decision":
                continue
            what = L.KIND_LABEL.get(x["kind"], x["kind"])
            text = (f"{what} was due today, but by {x['by']:%H:%M} none of the app's sources (EconomyNext, TradingView's calendar) has "
                    "reported it. It may be late or postponed; the app keeps checking every few minutes. CBSL's own site: cbsl.gov.lk.")
            items.append({"kind": "rates", "symbol": None, "inbox": text, "key": f"rates:missing:{x['id']}", "tg_level": "decision", "rank": 60,
                          "data": {"type": "missing", "date": str(x["date"])}, "telegram": f"❓ <b>Rates</b> {text}"})
    return send(items)


def outage(src: str, since: datetime, error: str) -> dict[str, Any]:
    """A source the rates watcher depends on has failed for a while: once a day per source (level decision: Telegram)."""
    name = {"feed": "EconomyNext (bond and T-bill reports, decision headlines)", "calendar": "TradingView's calendar (decisions, inflation)"}.get(src, src)
    local = since.replace(tzinfo=None) + timedelta(hours=5, minutes=30)
    text = (f"The rates watcher cannot read {name} since {local:%H:%M} ({error}). Rate news may reach you late until it recovers; "
            "the app keeps trying.")
    return send([{"kind": "rates", "symbol": None, "inbox": text, "key": f"rates:outage:{src}:{date.today()}", "tg_level": "decision", "rank": 40,
                  "data": {"type": "outage", "source": src}, "telegram": f"⚠️ <b>Rates watcher</b> {text}"}])


def bills_item(s: Session, b: dict[str, Any]) -> dict[str, Any]:
    c = L.cfg()
    parts, big = [], False
    for t in (3, 6, 12):
        if t not in b["yields"]:
            continue
        ch = b["changes_bp"].get(t)
        four = L.value_on_or_before(s, L.BILLS[t], b["date"] - timedelta(days=27))
        ch4 = (b["yields"][t] - four[1]) * 100 if four else None
        big |= (ch is not None and abs(ch) >= c["alert_bill_bp"]) or (ch4 is not None and abs(ch4) >= c["alert_bill_4w_bp"])
        parts.append(f"{t}M {b['yields'][t]:.2f}% ({_bp(ch)}" + (f", 4 wk {_bp(ch4)}" if ch4 is not None else "") + ")")
    text = "T-bill auction: " + " · ".join(parts) + "."
    return {"kind": "rates", "symbol": None, "inbox": text, "key": f"rates:bills:{b['date']}", "tg_level": "big" if big else "routine",
            "rank": 50 if big else 20, "data": {"type": "bills", "yields": b["yields"], "changes_bp": b["changes_bp"], "date": str(b["date"]), "big": big},
            "telegram": f"🧾 <b>T-bills</b> {text}"}


def bonds_item(s: Session, b: dict[str, Any]) -> dict[str, Any] | None:
    c = L.cfg()
    moves = [(q["mid"] - q["prev_mid"]) * 100 for q in b["quotes"] if q.get("prev_mid") is not None]
    avg = sum(moves) / len(moves) if moves else None
    bench = []
    big = avg is not None and abs(avg) >= c["alert_bond_bp"]
    for yrs in (5, 7):
        now = L.value_on_or_before(s, L.DEALER[yrs], b["date"])
        then = L.value_on_or_before(s, L.DEALER[yrs], b["date"] - timedelta(days=7))
        if now and now[0] == b["date"]:
            ch5 = (now[1] - then[1]) * 100 if then and then[0] < b["date"] else None
            big |= ch5 is not None and abs(ch5) >= c["alert_bond_5d_bp"]
            bench.append(f"{yrs}-yr {now[1]:.2f}%" + (f" (week {_bp(ch5)})" if ch5 is not None else ""))
    if avg is None and not bench:
        return None
    text = ("Bond yields " + (f"{'up' if avg > 0 else 'down' if avg < 0 else 'flat'} {abs(avg):.0f} bp on average " if avg is not None else "")
            + f"({len(b['quotes'])} bonds quoted)" + (": " + ", ".join(bench) if bench else "") + ".")
    return {"kind": "rates", "symbol": None, "inbox": text, "key": f"rates:bonds:{b['date']}:{b['session']}", "tg_level": "big" if big else "routine",
            "rank": 45 if big else 15, "data": {"type": "bonds", "avg_bp": avg, "date": str(b["date"]), "session": b["session"], "big": big, "url": b.get("url")},
            "telegram": f"📊 <b>Bonds</b> {text}"}


def _big_dealer_alert(s: Session, d: date) -> bool:
    from .db import AlertEvent
    for ev in s.scalars(select(AlertEvent).where(AlertEvent.key.like(f"rates:bonds:{d}:%"))):
        if (ev.data or {}).get("big"):
            return True
    return False


def curve_item(s: Session, today: date | None = None) -> dict[str, Any] | None:
    """The fitted market curve's daily move (5 and 10 years): an alert only when it is big (settings alert_bond_bp in a
    day, alert_bond_5d_bp over a week) and the dealer quotes have not already said so that day."""
    from . import lk_curve as C
    today = today or date.today()
    c = L.cfg()
    parts, big, day = [], False, None
    for k in ("5y", "10y"):
        code = C.CODE[k]
        now = L.last(s, code)
        if not now or now[0] < today - timedelta(days=4):
            continue
        day = now[0]
        prev = L.value_on_or_before(s, code, now[0] - timedelta(days=1))
        week = L.value_on_or_before(s, code, now[0] - timedelta(days=7))
        d1 = (now[1] - prev[1]) * 100 if prev else None
        w1 = (now[1] - week[1]) * 100 if week else None
        big |= (d1 is not None and abs(d1) >= c["alert_bond_bp"]) or (w1 is not None and abs(w1) >= c["alert_bond_5d_bp"])
        parts.append(f"{C.LABEL[k]} {now[1]:.2f}% (day {_bp(d1)}, week {_bp(w1)})")
    if not big or day is None or _big_dealer_alert(s, day):
        return None
    text = "Government bond curve (all listed bonds, ICE prices): " + " · ".join(parts) + "."
    return {"kind": "rates", "symbol": None, "inbox": text, "key": f"rates:curve:{day}", "tg_level": "big", "rank": 45,
            "data": {"type": "curve", "date": str(day), "big": True}, "telegram": f"📊 <b>Bond curve</b> {text}"}


def curve_moves(today: date | None = None) -> dict[str, Any]:
    with SessionLocal() as s:
        it = curve_item(s, today)
        if it and _sent(s, it["key"]):
            it = None
    return send([it] if it else [])


def rating_items(actions: list[dict[str, Any]], today: date | None = None) -> dict[str, Any]:
    """New sovereign rating actions (lk_ratings): level decision (Telegram), each once; old ones found late are only stored."""
    today = today or date.today()
    items = []
    with SessionLocal() as s:
        for a in actions:
            if a["date"] < today - timedelta(days=3):
                continue
            key = f"rates:rating:{a['agency']}:{a['date']}:{a.get('scale', 'fc')}"
            if _sent(s, key):
                continue
            verb = {"upgrade": "upgraded", "downgrade": "downgraded", "affirm": "affirmed", "new": "rated",
                    "outlook": "changed the outlook on"}.get(a.get("action") or "", "rated")
            text = (f"{a['agency']} {verb} Sri Lanka{' (local currency)' if a.get('scale') == 'lc' else ''} at {a['rating']}"
                    + (f", outlook {a['outlook']}" if a.get("outlook") else "") + f": “{a.get('title', '')[:140]}”")
            icon = "⬆️" if a.get("action") == "upgrade" else "⬇️" if a.get("action") == "downgrade" else "🏷️"
            items.append({"kind": "rates", "symbol": None, "inbox": text, "key": key, "tg_level": "decision", "rank": 75,
                          "data": {"type": "rating", "agency": a["agency"], "rating": a["rating"], "action": a.get("action"), "url": a.get("url"),
                                   "date": str(a["date"])},
                          "telegram": f"{icon} <b>Credit rating</b> {text}" + (f"\n{a['url']}" if a.get("url") else "")})
    return send(items)


def markets(new: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    recent = date.today() - timedelta(days=2)
    with SessionLocal() as s:
        items = [bills_item(s, b) for b in new.get("bills", []) if b["date"] >= recent]
        items += [x for b in new.get("bonds", []) if b["date"] >= recent and b["session"] == "close" and (x := bonds_item(s, b))]
    return send(items)


# ---------------------------------------------------------------- the signals: alerts on real changes only
def _item(key: str, text: str, icon: str, data: dict[str, Any], rank: int = 70) -> dict[str, Any]:
    return {"kind": "rates", "symbol": None, "inbox": text, "key": f"rates:signal:{key}", "tg_level": "big", "rank": rank,
            "data": {"type": "signal", **data}, "telegram": f"{icon} <b>Rates</b> {text}"}


def signal_items(state: dict[str, Any], pr: dict[str, Any], infl: dict[str, Any] | None, gap: dict[str, Any] | None,
                 auctions: list[dict[str, Any]], c: dict[str, Any], today: date) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """(alerts, new state). A signal seen for the first time is only recorded, so nothing fires on the first run."""
    from .rates_outlook import VERDICT_WORDS
    new, items = dict(state), []
    v = pr.get("verdict")
    if v and v != "unknown":
        new["pricing"] = v
        if state.get("pricing") not in (None, v):
            m = pr.get("m12") or {}
            items.append(_item(f"pricing:{v}:{m.get('date')}",
                               f"The bill market is now {VERDICT_WORDS[v]} (was: {VERDICT_WORDS.get(state['pricing'], state['pricing'])}). "
                               f"The 12-month T-bill is {m.get('spread_bp') or 0:+.0f} bp from the policy rate against a usual {m.get('usual_bp') or 0:+.0f} bp.",
                               "🔺" if v == "hike" else "🔻" if v == "cut" else "⏸️", {"signal": "pricing", "verdict": v, "was": state["pricing"]}))
    if infl and infl.get("real_rate") is not None:
        sign = "+" if infl["real_rate"] >= 0 else "-"
        new["real"] = sign
        if state.get("real") not in (None, sign):
            text = (f"The real policy rate turned negative: CCPI inflation {infl['value']:.1f}% is now above the {infl['opr']:.2f}% policy rate "
                    f"({infl['real_rate']:+.2f}%). Negative real rates add pressure on CBSL to raise rates." if sign == "-" else
                    f"The real policy rate is positive again: policy rate {infl['opr']:.2f}% against CCPI inflation {infl['value']:.1f}% ({infl['real_rate']:+.2f}%).")
            items.append(_item(f"real:{sign}:{infl['date']}", text, "🌡️", {"signal": "real_rate", "value": infl["real_rate"]}))
    if gap:
        g, th, side = gap["gap_pp"], float(c["gap_flip_pp"]), state.get("gap")
        now_side = "+" if g > th else "-" if g < -th else (side or ("+" if g >= 0 else "-"))
        new["gap"] = now_side
        if side not in (None, now_side):
            text = (f"Shares now earn more than T-bills: the CSE's earnings yield {gap['earnings_yield']:.1f}% (P/E {gap['pe']:.1f}) against "
                    f"{gap['bill_net']:.2f}% on the T-bill, a {g:+.1f} pp gap." if now_side == "+" else
                    f"T-bills now pay more than shares earn: {gap['bill_net']:.2f}% on the T-bill against the CSE's earnings yield "
                    f"{gap['earnings_yield']:.1f}% (P/E {gap['pe']:.1f}), a {g:+.1f} pp gap. Risk-free bills beating the market's earnings is usually a headwind for shares.")
            items.append(_item(f"gap:{now_side}:{today}", text, "⚖️", {"signal": "yield_gap", "gap_pp": g}))
    weak = float(c["auction_weak_pct"]) / 100
    seen = set(state.get("weak_seen") or [])
    for a in auctions:
        if a.get("ratio") is None or a["date"] in seen:
            continue
        if a["ratio"] < weak and "weak_seen" in state:
            items.append(_item(f"weak:{a['date']}", f"Weak T-bill auction on {a['date']}: {a['sold']:.1f} bn sold of {a['offered']:.0f} bn offered "
                               f"({a['ratio'] * 100:.0f}%, under {c['auction_weak_pct']}%). Weak demand usually pushes yields up.",
                               "🧾", {"signal": "weak_auction", "ratio": a["ratio"], "date": a["date"]}, rank=60))
        seen.add(a["date"])
    new["weak_seen"] = sorted(seen)[-20:]
    return items, new


def signals(new_bills: list[dict[str, Any]] | None = None, today: date | None = None) -> dict[str, Any]:
    """Check the rate signals and alert what changed. Called after each feed read with new auctions, after the
    calendar / policy read, and after the evening run (the market P/E)."""
    import logging
    from . import rates_outlook as O
    today = today or date.today()
    c = O.cfg()
    try:
        with SessionLocal() as s:
            state = O.signal_state(s)
            pr = O.pricing(s, today, prev=state.get("pricing"))
            infl = O.inflation(s, today)
            gap = O.gap_now(s)
            auctions = O.auction_rows(s, today - timedelta(days=10))
        items, new = signal_items(state, pr, infl, gap, auctions, c, today)
        with SessionLocal.begin() as s:
            s.merge(Preference(key=O.STATE_KEY, value={**new, "at": datetime.utcnow().isoformat(timespec="seconds")}))
        return send(items)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).warning("rates signals: %s", exc)
        return {"error": str(exc)[:200]}
