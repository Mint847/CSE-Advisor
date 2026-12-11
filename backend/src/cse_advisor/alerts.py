"""Your own alerts, and the inbox every alert lands in.

A rule (UserAlert) watches one stock. Price rules are checked on every live quote while the market is open; pattern,
announcement, verdict and RSI rules are checked once each evening, after the analysis. Every hit becomes an AlertEvent
(the inbox) and, for the Telegram owner, a Telegram message. An event is made once per day per rule: the `key` column
is the memory, so a restart does not resend it.

The engines' own alerts (stop and target hit, entry trigger, buy zone, the evening's signal changes) are written to the
same inbox through `engine_event` / `record_engine_alerts`, so the inbox is the one place that shows everything."""
from __future__ import annotations

import hashlib
import html
import logging
import re
import time
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from .db import AlertEvent, PriceDaily, SessionLocal, UserAlert, UserPref

log = logging.getLogger(__name__)

# kind -> label, the fields it needs, and where it is checked ("live" on each quote, "eod" after the evening analysis)
KINDS: dict[str, dict[str, Any]] = {
    "price_above": {"label": "Price rises to", "when": "live", "fields": {"level": "number"}},
    "price_below": {"label": "Price falls to", "when": "live", "fields": {"level": "number"}},
    "day_up": {"label": "Up on the day by", "when": "live", "fields": {"pct": "percent"}},
    "day_down": {"label": "Down on the day by", "when": "live", "fields": {"pct": "percent"}},
    "near_high": {"label": "Within % of the 52-week high", "when": "live", "fields": {"pct": "percent"}},
    "volume_spike": {"label": "Volume reaches × the 20-day average", "when": "live", "fields": {"mult": "multiple"}},
    "pattern": {"label": "A new high-priority pattern", "when": "eod", "fields": {"direction": "any|bullish|bearish"}},
    "announcement": {"label": "A new announcement", "when": "eod", "fields": {"min_materiality": "1-5"}},
    "verdict_change": {"label": "An engine changes its verdict", "when": "eod", "fields": {"engine": "any|original|analyst|smc"}},
    "rsi_cross": {"label": "RSI(14) crosses", "when": "eod", "fields": {"level": "number", "dir": "above|below"}},
    # checked by the results watcher every few minutes; symbol "*" = every listed company, "@lists" = your lists and portfolio
    "results": {"label": "New quarterly results", "when": "instant", "fields": {"min_grade": "any|beat|strong"}},
    # world stocks (GLB) and IPOs: symbol "*" = every GLB stock / every IPO the app follows; `telegram` = also to Telegram
    "world_results": {"label": "World stock results (and the day before)", "when": "world", "fields": {"telegram": "yes|no"}},
    "world_move": {"label": "World stock big move (live: every 5% on the day)", "when": "world", "fields": {"telegram": "yes|no"}},
    "world_news": {"label": "World stock major news (CEO change, takeover, probe...)", "when": "world", "fields": {"telegram": "yes|no"}},
    "ipo": {"label": "IPO news (filed, priced, first trade)", "when": "world", "fields": {"telegram": "yes|no"}},
    # Sri Lanka rates (lk_rates.py): symbol "*"; `telegram` = big (decisions + big moves) | all | decisions | none
    "rates": {"label": "Sri Lanka rates and economy (policy rate, T-bills, bonds, inflation, GDP and other releases, fuel and power prices, IMF reviews, dollar bonds)", "when": "world", "fields": {"telegram": "big|all|decisions|none"}},
    # the event layer (impact_alerts.py): a law / budget measure / world shock routed to your stocks; symbol "*"
    "impact": {"label": "A law, budget measure or world shock that hits your stocks", "when": "world", "fields": {"telegram": "big|all|none"}},
    # dividends.py, each morning: symbol "@lists" (your lists and portfolio), "*" (every company) or one stock
    "dividend": {"label": "Dividend: XD in 3 trading days, and payment day", "when": "daily", "fields": {"telegram": "yes|no"}},
    # insiders.py / flows.py, each evening: symbol "@lists", "*" or one stock
    "insider": {"label": "Directors buy (or sell) shares", "when": "daily", "fields": {"side": "buy|sell|any", "telegram": "yes|no"}},
    "crossing": {"label": "An unusually large crossing (block trade)", "when": "daily", "fields": {"telegram": "yes|no"}},
    # breakouts/: live every minute (CSE) / 5 minutes (GLB) and at the close; symbol "@lists" (your stocks), "*" (adds the
    # liquid market) or one stock. stages: setup, break, break_novol, confirmed, fakeout, failed; telegram: high | all | none
    "breakout": {"label": "Breakout / break of structure (live, with volume)", "when": "breakout",
                 "fields": {"stages": "setup,break,break_novol,confirmed,fakeout,failed", "telegram": "high|all|none"}},
    # one of your chart drawings (drawing_levels.py): made from the drawing's ⚙ settings on the chart, not the alert form.
    # on = "close" (checked after the evening analysis) or "live" (on each quote while the market is open)
    "drawing": {"label": "Your drawing on the chart (line, channel, box, Fib, position)", "when": "drawing",
                "fields": {"drawing": "id", "cond": "cross|cross_up|cross_down|exit|break_up|break_down|either|target|stop", "on": "close|live"}},
}
SCOPED = ("results", "dividend", "insider", "crossing", "breakout")   # kinds that can cover the whole market or your lists
WORLD = {k for k, v in KINDS.items() if v["when"] == "world"}
MARKET, MY_LISTS = "*", "@lists"
GRADE_MIN = {"any": None, "beat": ("STRONG BEAT", "TURNAROUND", "BEAT"), "strong": ("STRONG BEAT",)}
LIVE = {k for k, v in KINDS.items() if v["when"] == "live"}
# the inbox's headings, in display order, and which alert kinds sit under each (engine kinds included)
CATEGORIES = ("breakouts", "positions", "signals", "price", "results", "rates", "world", "news", "other")
_CATEGORY = {"stop": "positions", "target": "positions", "position": "positions",
             "signal_change": "signals", "verdict_change": "signals", "new_pattern": "signals", "pattern": "signals", "rsi_cross": "signals",
             "price_above": "price", "price_below": "price", "day_up": "price", "day_down": "price", "near_high": "price", "volume_spike": "price",
             "results": "results", "results_due": "results", "announcement": "news",
             "world_results": "world", "world_move": "world", "world_news": "world", "ipo": "world", "rates": "rates", "impact": "news",
             "dividend": "positions", "insider": "news", "crossing": "news", "breakout": "breakouts", "drawing": "price"}


# ------------------------------------------------------------------ Sri Lanka or world, and high priority (4 Dec 2026)
# The inbox can show Sri Lankan stocks only (the default), world (GLB) stocks only, or both; and only what needs
# attention. These rules are mirrored as SQL in alerts_api (market_clause / high_clause): keep the two in step.
WORLD_KINDS = ("world_results", "world_move", "world_news", "ipo")
HIGH_KINDS = ("stop", "target", "position", "signal_change", "verdict_change", "price_above", "price_below", "drawing")


WORLD_INSTRUMENTS = ("^NDX", "^SPX", "^NIFTY")      # instruments.py: world indices; the rest are about Sri Lanka


def market_of(kind: str | None, symbol: str | None, data: dict[str, Any] | None = None) -> str:
    """'world' for a world (GLB) stock or IPO (symbols look like NASDAQ:NVDA), 'lk' for everything else: CSE stocks
    and Sri Lankan rates and news."""
    if (kind or "") in WORLD_KINDS or (symbol and ":" in symbol) or (data or {}).get("market") == "glb" or symbol in WORLD_INSTRUMENTS:
        return "world"
    return "lk"


def is_high(kind: str | None, data: dict[str, Any] | None = None) -> bool:
    """Needs attention: a breakout marked high priority, a stop or target hit, a position review, a verdict change, or
    one of your own price rules."""
    k = kind or ""
    return k in HIGH_KINDS or (k == "breakout" and (data or {}).get("priority") == "high")


def category(kind: str | None) -> str:
    """Which inbox heading an alert sits under; unknown kinds go to 'other' so nothing is ever lost."""
    k = kind or ""
    if k.startswith(("trigger_", "zone_")):
        return "signals"
    return _CATEGORY.get(k, "other")
EOD = {k for k, v in KINDS.items() if v["when"] == "eod"}
ENGINES = {"original": "CLS", "analyst": "LVL", "smc": "SMC"}
KEEP_DAYS = 90                      # inbox history


# ------------------------------------------------------------------ rules
def _num(params: dict[str, Any], key: str, lo: float, hi: float) -> float:
    try:
        v = float(params[key])
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"'{key}' must be a number") from None
    if not lo < v <= hi:
        raise ValueError(f"'{key}' must be between {lo:g} and {hi:g}")
    return v


def clean_params(kind: str, params: dict[str, Any] | None) -> dict[str, Any]:
    """Check a rule's settings and return only the fields that belong to its kind."""
    if kind not in KINDS:
        raise ValueError("unknown alert kind")
    p = params or {}
    if kind in ("price_above", "price_below"):
        return {"level": round(_num(p, "level", 0, 1e7), 4)}
    if kind == "drawing":
        from .drawing_levels import CONDS
        did = str(p.get("drawing") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", did):
            raise ValueError("drawing must be the id of one of your drawings")
        cond = p.get("cond", "cross")
        if cond not in {c for cs in CONDS.values() for c in cs}:
            raise ValueError("unknown condition for a drawing")
        on = p.get("on", "close")
        if on not in ("close", "live"):
            raise ValueError("on must be close or live")
        out = {"drawing": did, "cond": cond, "on": on}
        if p.get("label"):
            out["label"] = str(p["label"])[:60]
        return out
    if kind in ("day_up", "day_down"):
        return {"pct": round(_num(p, "pct", 0, 100), 2)}
    if kind == "near_high":
        return {"pct": round(_num(p, "pct", 0, 50), 2)}
    if kind == "volume_spike":
        return {"mult": round(_num(p, "mult", 1, 1000), 2)}
    if kind == "pattern":
        d = p.get("direction", "any")
        if d not in ("any", "bullish", "bearish"):
            raise ValueError("direction must be any, bullish or bearish")
        return {"direction": d}
    if kind == "announcement":
        return {"min_materiality": int(_num(p, "min_materiality", 0, 5))}
    if kind == "verdict_change":
        e = p.get("engine", "any")
        if e != "any" and e not in ENGINES:
            raise ValueError("engine must be any, original, analyst or smc")
        return {"engine": e}
    if kind == "breakout":
        allowed = ("setup", "break", "break_novol", "confirmed", "fakeout", "failed")
        st = p.get("stages") or list(allowed)
        if isinstance(st, str):
            st = [x.strip() for x in st.split(",") if x.strip()]
        if not st or any(x not in allowed for x in st):
            raise ValueError("stages must be some of " + ", ".join(allowed))
        tg = p.get("telegram", "high")
        if tg not in ("high", "all", "none"):
            raise ValueError("telegram must be high, all or none")
        return {"stages": [x for x in allowed if x in st], "telegram": tg}
    if kind in ("rates", "impact"):
        tg = p.get("telegram", "big")
        if tg is True or tg == "yes":
            tg = "big"
        if tg is False or tg == "no":
            tg = "none"
        if tg not in ("big", "all", "decisions", "none"):
            raise ValueError("telegram must be big, all, decisions or none")
        return {"telegram": tg}
    if kind in WORLD or kind in ("dividend", "crossing", "insider"):
        tg = p.get("telegram", True)
        out: dict[str, Any] = {"telegram": tg if isinstance(tg, bool) else str(tg).lower() in ("yes", "true", "1")}
        if kind == "insider":
            side = p.get("side", "buy")
            if side not in ("buy", "sell", "any"):
                raise ValueError("side must be buy, sell or any")
            out["side"] = side
        return out
    if kind == "results":
        g = p.get("min_grade", "any")
        if g not in GRADE_MIN:
            raise ValueError("min_grade must be any, beat or strong")
        return {"min_grade": g}
    d = p.get("dir", "below")                                   # rsi_cross
    if d not in ("above", "below"):
        raise ValueError("dir must be above or below")
    return {"level": round(_num(p, "level", 0, 100), 1), "dir": d}


def describe(kind: str, params: dict[str, Any]) -> str:
    """A rule in words, for the list and the inbox."""
    p = params or {}
    if kind == "price_above":
        return f"price rises to {p['level']:,.2f} or more"
    if kind == "price_below":
        return f"price falls to {p['level']:,.2f} or less"
    if kind == "day_up":
        return f"up {p['pct']:g}% or more on the day"
    if kind == "day_down":
        return f"down {p['pct']:g}% or more on the day"
    if kind == "near_high":
        return f"within {p['pct']:g}% of the 52-week high"
    if kind == "volume_spike":
        return f"volume reaches {p['mult']:g}× the 20-day average"
    if kind == "pattern":
        return "a new high-priority pattern" + ("" if p.get("direction", "any") == "any" else f" ({p['direction']})")
    if kind == "announcement":
        m = p.get("min_materiality", 0)
        return "a new announcement" + (f" (importance {m}+)" if m else "")
    if kind == "verdict_change":
        e = p.get("engine", "any")
        return "any engine changes its verdict" if e == "any" else f"{ENGINES[e]} changes its verdict"
    if kind == "impact":
        return "a law, budget measure or world shock hits your stocks" + {"big": ": Telegram for big ones", "all": ": everything to Telegram",
                                                                          "none": " (inbox only)"}.get(p.get("telegram", "big"), "")
    if kind == "rates":
        return "Sri Lanka rates and economy (policy rate, T-bill auctions, bond yields, inflation, GDP and other releases, fuel and power prices, IMF reviews, dollar bonds)" + {
            "big": ": Telegram for decisions, inflation, big moves and big surprises", "all": ": everything to Telegram",
            "decisions": ": Telegram for decisions and inflation only", "none": " (inbox only)"}.get(p.get("telegram", "big"), "")
    if kind in WORLD:
        what = {"world_results": "a world stock reports results (and the day before)", "world_move": "a world stock moves 5% or more on the day (then each further 5%)",
                "world_news": "major news about a world stock (leadership, takeover, guidance, probe, ban, distress)",
                "ipo": "an IPO the app follows is filed, priced or starts trading"}[kind]
        return what + ("" if p.get("telegram", True) else " (inbox only)")
    if kind == "dividend":
        return "a dividend goes ex (XD) within 3 trading days, and its payment day" + ("" if p.get("telegram", True) else " (inbox only)")
    if kind == "insider":
        side = {"buy": "buy", "sell": "sell", "any": "buy or sell"}[p.get("side", "buy")]
        return f"directors {side} shares (LKR 1 mn or more net)" + ("" if p.get("telegram", True) else " (inbox only)")
    if kind == "crossing":
        return "a crossing at least 3× the stock's usual size and LKR 10 mn" + ("" if p.get("telegram", True) else " (inbox only)")
    if kind == "results":
        g = p.get("min_grade", "any")
        return "new quarterly results" + {"any": "", "beat": " graded BEAT or better", "strong": " graded STRONG BEAT"}[g]
    if kind == "breakout":
        st = p.get("stages") or []
        words = {"setup": "heads-ups", "break": "breaks with a volume spike", "break_novol": "breaks without volume", "confirmed": "the close's confirmation",
                 "fakeout": "fake-outs", "failed": "failed breakouts"}
        return ("a breakout or break of structure (live): " + ", ".join(words[x] for x in st if x in words)
                + {"high": "; Telegram for high priority", "all": "; everything to Telegram", "none": " (inbox only)"}.get(p.get("telegram", "high"), ""))
    if kind == "rsi_cross":
        return f"RSI(14) crosses {p['dir']} {p['level']:g}"
    if kind == "drawing":
        what = p.get("label") or "drawing"
        words = {"cross": "price crosses", "cross_up": "price crosses up through", "cross_down": "price crosses down through",
                 "exit": "price leaves", "break_up": "price breaks above", "break_down": "price breaks below",
                 "either": "price reaches the target or stop of", "target": "price reaches the target of", "stop": "price reaches the stop of"}
        return (f"{words.get(p.get('cond', 'cross'), 'price crosses')} your {what}"
                + (" (live)" if p.get("on") == "live" else " (on the daily close)"))
    return KINDS.get(kind, {}).get("label", kind)


_live_cache: dict[str, float] = {"at": 0.0, "n": 0}


def has_live_rules() -> bool:
    """Is any live price rule switched on? (cached for 20 s: the live loop asks every few seconds)"""
    if time.monotonic() - _live_cache["at"] > 20:
        with SessionLocal() as s:
            _live_cache["n"] = s.scalar(select(func.count()).select_from(UserAlert).where(UserAlert.active.is_(True),
                                                                                         UserAlert.kind.in_(LIVE | {"drawing"}),
                                                                                         ~UserAlert.symbol.startswith("^"))) or 0   # instruments: evening only
        _live_cache["at"] = time.monotonic()
    return bool(_live_cache["n"])


def forget_cache() -> None:
    _live_cache["at"] = 0.0


# ------------------------------------------------------------------ the inbox
def _emit(s, uid: str, symbol: str | None, kind: str, text: str, key: str, alert_id: int | None = None,
          data: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Write one inbox entry unless this key already exists (the same thing today). Returns it, or None."""
    if s.scalar(select(AlertEvent.id).where(AlertEvent.user_id == uid, AlertEvent.key == key)) is not None:
        return None
    ev = AlertEvent(user_id=uid, alert_id=alert_id, symbol=symbol, kind=kind, text=text, key=key, data=data)
    s.add(ev)
    s.flush()
    return {"id": ev.id, "user_id": uid, "symbol": symbol, "kind": kind, "text": text}


def _fire(s, rule: UserAlert, text: str, key: str) -> dict[str, Any] | None:
    ev = _emit(s, rule.user_id, rule.symbol, rule.kind, text, key, rule.id)
    if ev is None:
        return None
    rule.last_fired = datetime.utcnow()
    rule.fired_count = (rule.fired_count or 0) + 1
    if rule.once:
        rule.active = False
    return ev


def deliver(events: list[dict[str, Any]]) -> None:
    """Telegram has one chat: the owner's. Everyone else gets the inbox only."""
    if not events:
        return
    from . import accounts, telegram_bot
    if not telegram_bot.enabled():
        return
    with SessionLocal() as s:
        owner = accounts.telegram_owner(s)
    from .breakouts.deliver import world_tag
    for ev in events:
        if ev["user_id"] == owner:
            sym = ev["symbol"] or ""
            world = market_of(ev.get("kind"), sym, ev.get("data")) == "world"
            tag = f"{world_tag(sym)}\n" if world else ""      # a world stock's price rule says so first
            name = sym.split(':')[-1] if world else sym.lstrip("^")          # ^USDLKR (an instrument) reads as USDLKR
            telegram_bot.send_text(tag + f"🔔 <b>{html.escape(name)}</b> {html.escape(ev['text'])}".replace("  ", " ").strip())


def engine_event(uid: str, symbol: str, kind: str, text: str, day: str) -> bool:
    """An engine alert (stop hit, trigger, buy zone...) for the inbox, once a day. True when it is new."""
    with SessionLocal.begin() as s:
        return _emit(s, uid, symbol, kind, text, f"eng:{symbol}:{kind}:{day}") is not None


def record_engine_alerts(uid: str, alerts: list[dict[str, Any]], day: str) -> int:
    """The evening's alerts (signal changes, new patterns, results, position warnings) into the inbox. Telegram already
    gets them in the digest, so nothing is sent from here."""
    n = 0
    with SessionLocal.begin() as s:
        for a in alerts:
            h = hashlib.md5(a["text"].encode("utf-8")).hexdigest()[:10]
            if _emit(s, uid, a.get("symbol"), a["kind"], a["text"], f"eve:{a.get('symbol')}:{a['kind']}:{h}:{day}"):
                n += 1
    return n


def prune(keep_days: int = KEEP_DAYS) -> int:
    with SessionLocal.begin() as s:
        rows = s.scalars(select(AlertEvent).where(AlertEvent.at < datetime.utcnow() - timedelta(days=keep_days))).all()
        for r in rows:
            s.delete(r)
        return len(rows)


# ------------------------------------------------------------------ live rules (each quote while the market is open)
_stats_cache: dict[str, tuple[date, float | None, float | None]] = {}


def _stats(s, symbol: str, today: date) -> tuple[float | None, float | None]:
    """(52-week high, average volume of the last 20 sessions) from stored daily bars before today; cached for the day."""
    hit = _stats_cache.get(symbol)
    if hit and hit[0] == today:
        return hit[1], hit[2]
    rows = s.execute(select(PriceDaily.date, PriceDaily.high, PriceDaily.volume).where(
        PriceDaily.symbol == symbol, PriceDaily.date < today, PriceDaily.date >= today - timedelta(days=365)
    ).order_by(PriceDaily.date.desc())).all()
    hi = max((r.high for r in rows if r.high), default=None)
    vols = [r.volume for r in rows[:20] if r.volume]
    avg = sum(vols) / len(vols) if vols else None
    _stats_cache[symbol] = (today, hi, avg)
    return hi, avg


def _live_text(s, rule: UserAlert, q: dict[str, Any], today: date) -> str | None:
    price = q.get("close")
    if not price:
        return None
    p = rule.params or {}
    if rule.kind == "price_above" and price >= p["level"]:
        return f"is {price:,.2f}, at or above your {p['level']:,.2f}"
    if rule.kind == "price_below" and price <= p["level"]:
        return f"is {price:,.2f}, at or below your {p['level']:,.2f}"
    chg = q.get("change_pct")
    if rule.kind == "day_up" and chg is not None and chg >= p["pct"]:
        return f"is up {chg:+.1f}% on the day at {price:,.2f}"
    if rule.kind == "day_down" and chg is not None and chg <= -p["pct"]:
        return f"is down {chg:+.1f}% on the day at {price:,.2f}"
    if rule.kind == "near_high":
        hi, _ = _stats(s, rule.symbol, today)
        hi = max(hi or 0, q.get("high") or 0) or None
        if hi and price >= hi * (1 - p["pct"] / 100):
            return (f"is at a new 52-week high, {price:,.2f}" if price >= hi else
                    f"is {price:,.2f}, {100 * (1 - price / hi):.1f}% below its 52-week high {hi:,.2f}")
    if rule.kind == "volume_spike":
        _, avg = _stats(s, rule.symbol, today)
        vol = q.get("volume")
        if avg and vol and vol >= p["mult"] * avg:
            return f"has traded {vol:,.0f} shares today, {vol / avg:.1f}× its 20-day average ({avg:,.0f})"
    return None


def evaluate_quotes(quotes: dict[str, dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """Check every live price rule against the latest quotes; returns (and delivers) the events that fired."""
    fired: list[dict[str, Any]] = []
    iso = str(today)
    with SessionLocal.begin() as s:
        rules = s.scalars(select(UserAlert).where(UserAlert.active.is_(True), UserAlert.kind.in_(LIVE | {"drawing"}))).all()
        for r in rules:
            if r.kind == "drawing" and (r.params or {}).get("on") != "live":
                continue
            q = quotes.get(r.symbol)
            if not q or q.get("time") != iso:
                continue
            try:
                text = _drawing_live(s, r, q, today) if r.kind == "drawing" else _live_text(s, r, q, today)
            except Exception as exc:  # noqa: BLE001
                log.warning("alert %s: %s", r.id, exc)
                continue
            if text:
                ev = _fire(s, r, text, f"a{r.id}:{iso}")
                if ev:
                    fired.append(ev)
    deliver(fired)
    return fired


# ------------------------------------------------------------------ alerts on your chart drawings (7 Dec 2026)
_bars_cache: dict[str, tuple[date, list[str], list[float]]] = {}


def _daily(s, symbol: str, today: date | None = None) -> tuple[list[str], list[float]]:
    """The adjusted daily closes the chart draws on (labels YYYY-MM-DD); cached for the day when `today` is given."""
    if today is not None:
        hit = _bars_cache.get(symbol)
        if hit and hit[0] == today:
            return hit[1], hit[2]
    if symbol.startswith("^"):                            # an index, currency or commodity (instruments.py)
        from . import instruments
        code = instruments.code_of(symbol)
        pairs = instruments.closes(s, code) if code else []
        times, closes = [t for t, _ in pairs], [c for _, c in pairs]
    else:
        from .engine import load_adjusted
        adj, _ = load_adjusted(s, symbol)
        times = [str(ix.date()) for ix in adj.index] if adj is not None and len(adj) else []
        closes = [float(v) for v in adj["close"]] if times else []
    if today is not None:
        _bars_cache[symbol] = (today, times, closes)
    return times, closes


def _drawing_of(s, rule: UserAlert) -> dict[str, Any] | None:
    """The rule's drawing, read now (it may have been moved). Deleted or hidden: the rule is switched off, with a note."""
    from .drawing_levels import find_drawing
    pref = s.get(UserPref, (rule.user_id, f"draw:{rule.symbol}"))
    d = find_drawing(pref.value if pref else None, str((rule.params or {}).get("drawing")))
    if d is None or d.get("hidden"):
        rule.active = False
        what = (rule.params or {}).get("label") or "drawing"
        _emit(s, rule.user_id, rule.symbol, rule.kind, f"your {what} was {'hidden' if d else 'deleted'}, so its alert is now off",
              f"a{rule.id}:gone", rule.id)
        return None
    return d


def _drawing_live(s, rule: UserAlert, q: dict[str, Any], today: date) -> str | None:
    """Live: the last close before today on one side of the drawing, the live price on the other (once a day)."""
    from .drawing_levels import check, index_of, levels
    price = q.get("close")
    if not price:
        return None
    times, closes = _daily(s, rule.symbol, today)
    past = [i for i, t in enumerate(times) if t < str(today)]
    if not past:
        return None
    ip = past[-1]
    d = _drawing_of(s, rule)
    if d is None:
        return None
    i_now = index_of(times, str(today))
    if i_now is None:
        return None
    return check(d, rule.params.get("cond", "cross"), closes[ip], float(price), levels(d, times, ip), levels(d, times, i_now))


def _drawing_close(s, rule: UserAlert) -> str | None:
    """The evening: yesterday's close and today's close, against the drawing on each of those days."""
    from .drawing_levels import check, levels
    times, closes = _daily(s, rule.symbol)
    if len(times) < 2:
        return None
    d = _drawing_of(s, rule)
    if d is None:
        return None
    n = len(times)
    text = check(d, rule.params.get("cond", "cross"), closes[n - 2], closes[n - 1], levels(d, times, n - 2), levels(d, times, n - 1))
    return f"closed: {text}" if text else None


# ------------------------------------------------------------------ indices, currencies, commodities (instruments.py)
def _instrument_text(s, rule: UserAlert, times: list[str], closes: list[float]) -> str | None:
    """A rule on an instrument, checked on its daily closes after the evening top-up (no live prices for these)."""
    if len(closes) < 2:
        return None
    p = rule.params or {}
    prev, last = closes[-2], closes[-1]
    if rule.kind == "price_above" and last >= p["level"] > prev:
        return f"closed at {last:,.2f}, above your {p['level']:,.2f}"
    if rule.kind == "price_below" and last <= p["level"] < prev:
        return f"closed at {last:,.2f}, below your {p['level']:,.2f}"
    chg = (last / prev - 1) * 100 if prev else None
    if rule.kind == "day_up" and chg is not None and chg >= p["pct"]:
        return f"closed up {chg:+.1f}% on the day at {last:,.2f}"
    if rule.kind == "day_down" and chg is not None and chg <= -p["pct"]:
        return f"closed down {chg:+.1f}% on the day at {last:,.2f}"
    if rule.kind == "drawing":
        return _drawing_close(s, rule)
    return None


def evaluate_instruments() -> list[dict[str, Any]]:
    """Every active rule on an index, currency or commodity (symbols ^ASPI, ^USDLKR...), once per new daily close."""
    from . import instruments
    fired: list[dict[str, Any]] = []
    with SessionLocal.begin() as s:
        rules = s.scalars(select(UserAlert).where(UserAlert.active.is_(True), UserAlert.symbol.startswith("^"),
                                                  UserAlert.kind.in_(instruments.ALERT_KINDS))).all()
        for r in rules:
            try:
                times, closes = _daily(s, r.symbol)
                text = _instrument_text(s, r, times, closes) if times else None
            except Exception as exc:  # noqa: BLE001
                log.warning("instrument alert %s: %s", r.id, exc)
                continue
            if text:
                ev = _fire(s, r, text, f"a{r.id}:{times[-1]}")
                if ev:
                    fired.append(ev)
    deliver(fired)
    return fired


# ------------------------------------------------------------------ evening rules (after the analysis)
def _rsi_pair(s, symbol: str) -> tuple[float, float] | None:
    from .analysis.indicators import rsi
    from .engine import load_adjusted
    adj, _ = load_adjusted(s, symbol)
    if adj is None or len(adj) < 20:
        return None
    r = rsi(adj["close"]).dropna()
    return (float(r.iloc[-2]), float(r.iloc[-1])) if len(r) >= 2 else None


def evaluate_eod(symbols: list[str], prev: dict[str, dict[str, Any]], new_anns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Check the pattern / announcement / verdict / RSI rules after tonight's analysis. `prev` is each stock's analysis
    from before the run (jobs._previous_snapshot); `new_anns` the announcements the run just fetched."""
    from .db import Analysis
    fired: list[dict[str, Any]] = []
    wanted = set(symbols)
    with SessionLocal.begin() as s:
        rules = s.scalars(select(UserAlert).where(UserAlert.active.is_(True), UserAlert.kind.in_(EOD | {"drawing"}),
                                                  UserAlert.symbol.in_(wanted))).all()
        rules = [r for r in rules if r.kind != "drawing" or (r.params or {}).get("on", "close") == "close"]
        by_sym: dict[str, list[UserAlert]] = {}
        for r in rules:
            by_sym.setdefault(r.symbol, []).append(r)
        for sym, rs in by_sym.items():
            a = s.scalar(select(Analysis).where(Analysis.symbol == sym).order_by(Analysis.date.desc()))
            if not a:
                continue
            day = str(a.date)
            p = prev.get(sym) or {}
            for r in rs:
                par = r.params or {}
                text = None
                if r.kind == "pattern":
                    known = p.get("pattern_ids", set())
                    new = [x for x in a.patterns if x.get("category") not in ("level", "smc", "candlestick")
                           and x.get("priority_tier") == "high" and x["id"] not in known
                           and (x.get("context") or {}).get("age_bars", 99) <= 2
                           and (par.get("direction", "any") == "any" or x.get("direction") == par["direction"])]
                    if new:
                        text = "new pattern: " + ", ".join(f"{x['name']} ({x['direction']})" for x in new[:3])
                elif r.kind == "announcement":
                    hits = [x for x in new_anns if x["symbol"] == sym and (x.get("materiality") or 0) >= par.get("min_materiality", 0)]
                    if hits:
                        text = "announcement: " + "; ".join(f"{x['title']} ({x['category']})" for x in hits[:3])
                elif r.kind == "verdict_change" and p:
                    pairs = {"original": (p.get("verdict"), a.verdict), "analyst": (p.get("verdict_analyst"), a.verdict_analyst),
                             "smc": (p.get("verdict_smc"), a.verdict_smc)}
                    eng = par.get("engine", "any")
                    ch = [f"{ENGINES[e]} {o} → {n}" for e, (o, n) in pairs.items() if (eng in ("any", e)) and o and n and o != n]
                    if ch:
                        text = "verdict change: " + ", ".join(ch)
                elif r.kind == "drawing":
                    try:
                        text = _drawing_close(s, r)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("drawing alert %s: %s", r.id, exc)
                elif r.kind == "rsi_cross":
                    try:
                        pr = _rsi_pair(s, sym)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("rsi alert %s: %s", r.id, exc)
                        pr = None
                    if pr:
                        before, now = pr
                        lv = par["level"]
                        if (par["dir"] == "above" and before < lv <= now) or (par["dir"] == "below" and before > lv >= now):
                            text = f"RSI(14) crossed {par['dir']} {lv:g} (now {now:.0f})"
                if text:
                    ev = _fire(s, r, text, f"a{r.id}:{day}")
                    if ev:
                        fired.append(ev)
    deliver(fired)
    return fired
