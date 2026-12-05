"""World stocks live (GLB): intraday moves, today's candle and breaking news within minutes, not the next morning.

Every few minutes, for the GLB stocks whose market is active (in session, lunch, or US pre-market / after-hours):
- one TradingView scanner request (15-20 min delayed) refreshes the page's quotes, writes today's daily bar (so the chart,
  sparkline and "big move" show today) and measures the move: the session change, the pre-market change before the open,
  the after-hours change after the close;
- a move of `alert_step_pct` (5%) alerts, and again at each further step (10, 15...), once per level per day, with the
  newest headline attached (world_move, Telegram);
- headlines: Finnhub company news for US stocks, Google News round-robin for all (and at once for a stock that just
  moved); a headline about a major event (leadership, a deal, guidance, legal, policy, distress) alerts on its own,
  once per stock per event type per day (world_news, Telegram).
The engines stay nightly. Quotes are TradingView's free delayed feed; alerts follow it within a poll.
"""
from __future__ import annotations

import hashlib
import html
import logging
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import globalstocks as gx
from . import world_markets as wm
from . import world_sources as ws
from .db import AlertEvent, GlobalHeadline, GlobalPrice, GlobalStock, Preference, SessionLocal

log = logging.getLogger(__name__)
COLOMBO = ZoneInfo("Asia/Colombo")
STATE_KEY = "world_live_state"
STATUS_KEY = "world_live"
LIVE_COLS = ["description", "close", "change", "change_abs", "open", "high", "low", "volume", "currency", "update_mode",
             "premarket_change", "premarket_close", "postmarket_change", "postmarket_close"]
ACTIVE = ("open", "lunch", "pre", "post")
US_EXCHANGES = {"NASDAQ", "NYSE", "AMEX", "NYSEARCA"}
# Each type needs an event word (a change happening), not just a topic word: "Microsoft CEO Satya Nadella revealed..." is
# not a leadership change. (?<![\w-]) keeps "Ray-Ban" from being a ban.
ROLE = re.compile(r"\b(ceo|chief executive|chairman|chairwoman|cfo|president|founder|board)\b", re.I)
STRONG_CHANGE = re.compile(r"(reinstat|steps? down|stepping down|resign|oust|fired|sacked)", re.I)   # clear without a role word
MAJOR: list[tuple[str, re.Pattern]] = [
    ("leadership", re.compile(r"(?<![\w-])(reinstat\w*|steps? down|stepping down|resign\w*|ousted|ousts|oust|fired|sacked|appoint\w*|"
                              r"names? (?:a )?new|new (?:ceo|chief executive)|interim (?:ceo|chief)|successor|succession|succeeds?|"
                              r"retir(?:e|es|ing|ement)|departs?|departure|returns? as|back as|replac(?:e|es|ed|ing))\b", re.I)),
    ("deal", re.compile(r"(?<![\w-])(to acquire|acquires|acquired|acquisition of|agrees? to buy|merger|merges? with|to merge|takeover|"
                        r"buyout|bid for|to be bought)\b", re.I)),
    ("guidance", re.compile(r"(?<![\w-])((?:raises|cuts|lowers|boosts|slashes|withdraws|hikes|trims)\b.{0,40}\b(?:guidance|outlook|forecast)|"
                            r"profit warning)\b", re.I)),
    ("legal", re.compile(r"(?<![\w-])(investigation|probe|subpoena\w*|antitrust|lawsuit|sued|sues|indict\w*|charged with|sec charges|doj)\b", re.I)),
    ("policy", re.compile(r"(?<![\w-])(ban(?:s|ned)?|export (?:curbs|controls|restrictions|ban)|sanction\w*|blacklist\w*)(?![\w-])", re.I)),
    ("distress", re.compile(r"(?<![\w-])(bankrupt\w*|chapter 11|defaults? on|defaulted|trading halt|halts trading|recall(?:s|ed)? )", re.I)),
]
MAJOR_LABEL = {"leadership": "leadership change", "deal": "deal / takeover", "guidance": "guidance change", "legal": "legal / probe",
               "policy": "ban / sanctions", "distress": "distress"}
PHASE_LABEL = {"pre": "pre-market", "day": "today", "post": "after hours"}
_lock = threading.Lock()
_last_news: dict[str, float] = {}               # symbol -> monotonic time of the last news fetch


def cfg() -> dict[str, Any]:
    return {"enabled": True, "every_minutes": 5, "alert_step_pct": 5.0, "news_every_minutes": 10, "google_per_run": 4,
            "major_news_hours": 3, **((gx.cfg().get("live")) or {})}


def event_in(title: str) -> tuple[str, int] | None:
    """(type, where the event word starts) for a major event in a headline, or None."""
    t = title or ""
    for k, p in MAJOR:
        m = p.search(t)
        if m and (k != "leadership" or ROLE.search(t) or STRONG_CHANGE.match(m.group(0))):
            return k, m.start()
    return None


def classify(title: str) -> str | None:
    """The major-event type a headline is about, or None."""
    e = event_in(title)
    return e[0] if e else None


def subject_of(title: str, pos: int, pats_by_symbol: dict[str, list[re.Pattern]]) -> str | None:
    """Which followed company the event belongs to: the one named nearest before the event word ("AMD, Intel, Broadcom surge as
    Nvidia reinstates Jensen Huang" -> Nvidia); if none is named before it, the only one named at all."""
    best: tuple[int, str] | None = None
    named = set()
    for sym, pats in pats_by_symbol.items():
        for p in pats:
            for m in p.finditer(title):
                named.add(sym)
                if m.start() < pos and (best is None or m.start() > best[0]):
                    best = (m.start(), sym)
    if best is not None:
        return best[1]
    return next(iter(named)) if len(named) == 1 else None


def level(pct: float | None, step: float) -> int:
    """5% steps: 4.9 -> 0, 5.0 -> 5, 33.9 -> 30, -12 -> 10."""
    return 0 if pct is None else int(abs(pct) // step * step)


def phase_moves(status: str, row: dict[str, Any]) -> dict[str, float]:
    """The moves to watch in this market state: pre-market before the open, the day's change in session (and after it),
    the after-hours change after the close."""
    out = {}
    if status == "pre" and row.get("premarket_change") is not None:
        out["pre"] = float(row["premarket_change"])
    if status in ("open", "lunch", "post") and row.get("change") is not None:
        out["day"] = float(row["change"])
    if status == "post" and row.get("postmarket_change") is not None:
        out["post"] = float(row["postmarket_change"])
    return out


def _state(s: Session, today: str) -> dict[str, Any]:
    p = s.get(Preference, STATE_KEY)
    st = dict(p.value) if p and isinstance(p.value, dict) else {}
    return {k: v for k, v in st.items() if k >= (date.fromisoformat(today) - timedelta(days=3)).isoformat()}


def _save_state(s: Session, st: dict[str, Any]) -> None:
    s.merge(Preference(key=STATE_KEY, value=st))


def _mark(s: Session, ok: bool, error: str | None = None, **extra: Any) -> None:
    p = s.get(Preference, STATUS_KEY)
    v = dict(p.value) if p and isinstance(p.value, dict) else {}
    now = datetime.utcnow().isoformat(timespec="seconds")
    v.update(extra)
    if ok:
        v.update(ok_at=now, error=None)
    else:
        v.update(error_at=now, error=(error or "")[:200])
    s.merge(Preference(key=STATUS_KEY, value=v))


def status(s: Session) -> dict[str, Any]:
    p = s.get(Preference, STATUS_KEY)
    return dict(p.value) if p and isinstance(p.value, dict) else {}


# ---------------------------------------------------------------- the live daily bar
def store_live_bar(s: Session, symbol: str, row: dict[str, Any], local_day: date) -> bool:
    """Today's bar from the scanner (the night's final bar replaces it)."""
    o, h, lo, c = row.get("open"), row.get("high"), row.get("low"), row.get("close")
    if None in (o, h, lo, c):
        return False
    bar = s.scalar(select(GlobalPrice).where(GlobalPrice.symbol == symbol, GlobalPrice.date == local_day))
    if bar is None:
        bar = GlobalPrice(symbol=symbol, date=local_day)
        s.add(bar)
    bar.open, bar.high, bar.low, bar.close, bar.volume = float(o), float(h), float(lo), float(c), float(row.get("volume") or 0)
    return True


# ---------------------------------------------------------------- news
def finnhub_items(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Finnhub company-news rows -> the headline items store_news takes (published in Colombo wall time)."""
    out = []
    for n in rows:
        url, title = n.get("url"), (n.get("headline") or "").strip()
        if not url or not title:
            continue
        ts = n.get("datetime")
        pub = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(COLOMBO).replace(tzinfo=None) if ts else None
        out.append({"id": hashlib.sha1(url.encode()).hexdigest()[:40], "title": title[:400], "link": url[:600],
                    "outlet": (n.get("source") or "Finnhub")[:80], "published": pub})
    return out


def fetch_news_for(gs: GlobalStock, use_google: bool, fh_get: Any = None, g_get: Any = None) -> int:
    """Read the headlines over the network first, then store them in one short write. A write held open across network
    calls would block the other writers (the sources' status) for their full lock timeout."""
    from .news_feeds import google_url, parse_rss
    ex, t = gx.split(gs.symbol)
    items: list[dict[str, Any]] = []
    if ex in US_EXCHANGES and (fh_get is not None or ws.finnhub_enabled()):
        try:
            today = date.today()
            rows = fh_get(t) if fh_get is not None else ws.fh_company_news(t, today - timedelta(days=1), today)
            items += finnhub_items(rows)
        except Exception as exc:  # noqa: BLE001
            log.info("finnhub news %s: %s", t, exc)
    if use_google:
        try:
            xml = (g_get or gx._get)(google_url(f"{gx._query(gs)} when:2d", "US"))
            items += parse_rss(xml, "Google News")[:40]
        except Exception as exc:  # noqa: BLE001
            log.info("google news %s: %s", t, exc)
    _last_news[gs.symbol] = time.monotonic()
    if not items:
        return 0
    with SessionLocal.begin() as s:
        return gx.store_news(s, gs, items)


def newest_headline(s: Session, symbol: str, since: datetime, up: bool | None = None) -> dict[str, Any] | None:
    rows = list(s.scalars(select(GlobalHeadline).where(GlobalHeadline.symbol == symbol, GlobalHeadline.published >= since)
                          .order_by(GlobalHeadline.published.desc()).limit(40)))
    if not rows:
        return None
    want = gx.UP_WORDS if up else gx.DOWN_WORDS if up is False else None

    def rank(h: GlobalHeadline) -> tuple[int, datetime]:
        r = 3 if classify(h.title) else 2 if want is not None and want.search(h.title) else 1 if gx.FINANCE_WORDS.search(h.title) else 0
        return (r, h.published or datetime.min)
    return gx.headline_row(max(rows, key=rank))


def major_items(s: Session, gs: GlobalStock, now_local: datetime, hours: float,
                pats_by_symbol: dict[str, list[re.Pattern]] | None = None) -> list[dict[str, Any]]:
    """Major-event headlines about this stock in the last `hours`: one item per event type (keyed per day). An event
    counts for this stock only when it is the company the event belongs to (`subject_of`)."""
    pats_by_symbol = pats_by_symbol or {gs.symbol: gx._patterns(gs)}
    since = now_local - timedelta(hours=hours)
    rows = list(s.scalars(select(GlobalHeadline).where(GlobalHeadline.symbol == gs.symbol, GlobalHeadline.published >= since)
                          .order_by(GlobalHeadline.published)))
    by: dict[str, list[GlobalHeadline]] = {}
    for h in rows:
        e = event_in(h.title)
        if e and subject_of(h.title, e[1], pats_by_symbol) == gs.symbol:
            by.setdefault(e[0], []).append(h)
    t = gx.split(gs.symbol)[1]
    out = []
    for k, hs in by.items():
        first = hs[0]
        others = len({(h.outlet or "") for h in hs}) - 1
        txt = (f"{MAJOR_LABEL[k]}: “{first.title}” ({first.outlet or 'news'}, {first.published:%H:%M} Colombo)"
               + (f" · also reported by {others} other outlet{'s' if others != 1 else ''}" if others > 0 else ""))
        out.append({"kind": "world_news", "symbol": gs.symbol, "inbox": txt, "key": f"wnews:{gs.symbol}:{now_local.date()}:{k}",
                    "tg_level": "big", "rank": 70, "data": {"type": k, "link": first.link, "count": len(hs)},
                    "telegram": f"📰 <b>{html.escape(t)}</b> {html.escape(gs.name)} · {html.escape(txt)} <a href=\"{html.escape(first.link)}\">read</a>"})
    return out


# ---------------------------------------------------------------- the poll
def _fmt_price(v: float | None, ccy: str | None) -> str:
    if v is None:
        return "?"
    s = f"{v:,.0f}" if abs(v) >= 1000 else f"{v:,.2f}"
    return f"${s}" if (ccy or "USD") == "USD" else f"{s} {ccy}"


def poll(now: datetime | None = None, rows: dict[str, dict[str, Any]] | None = None, fh_get: Any = None, g_get: Any = None) -> dict[str, Any]:
    """One look at every active GLB stock. `rows` / `fh_get` / `g_get` replace the network in tests."""
    c = cfg()
    if not c["enabled"] or not gx.cfg()["enabled"]:
        return {"skipped": "disabled"}
    if not _lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        now = now or datetime.now(timezone.utc)
        with SessionLocal() as s:
            stocks = list(s.scalars(select(GlobalStock)))
        states: dict[str, str] = {}
        for g in stocks:
            m = wm.market_of(gx.split(g.symbol)[0])
            if m and m not in states:
                states[m] = wm.status(m, now)["status"]
        active = [g for g in stocks if states.get(wm.market_of(gx.split(g.symbol)[0]) or "", "closed") in ACTIVE]
        if not active:
            return {"active": 0}
        try:
            rows = rows if rows is not None else ws.tv_scan([g.symbol for g in active], LIVE_COLS)
        except Exception as exc:
            with SessionLocal.begin() as s:
                _mark(s, False, str(exc))
            return {"error": str(exc)[:200]}
        with gx._quote_lock:                      # the page's quote cache gets the same figures
            for sym, r in rows.items():
                old = gx._quotes["rows"].get(sym) or {}
                gx._quotes["rows"][sym] = {**old, **{k: v for k, v in r.items() if v is not None},
                                            "live_at": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
                                            "delay_min": int(re.search(r"(\d+)$", str(r.get("update_mode") or "0")).group(1)) // 60
                                            if re.search(r"(\d+)$", str(r.get("update_mode") or "")) else old.get("delay_min")}
        step = float(c["alert_step_pct"])
        items: list[dict[str, Any]] = []
        out = {"active": len(active), "quotes": len(rows), "bars": 0, "news": 0}
        google_left = int(c["google_per_run"])
        news_due = [g for g in active if time.monotonic() - _last_news.get(g.symbol, -1e9) >= float(c["news_every_minutes"]) * 60]
        news_due.sort(key=lambda g: _last_news.get(g.symbol, -1e9))
        moved: list[tuple[GlobalStock, dict[str, Any], str, float, int, date]] = []
        with SessionLocal.begin() as s:                 # 1. today's bars and the move levels: one short write, no network
            st = _state(s, now.astimezone(COLOMBO).date().isoformat())
            for g in active:
                r = rows.get(g.symbol)
                if not r:
                    continue
                market = wm.market_of(gx.split(g.symbol)[0]) or ""
                mstatus = states.get(market, "closed")
                local_day = now.astimezone(gx.tz_of(g.symbol)).date()
                if mstatus in ("open", "lunch", "post") and store_live_bar(s, g.symbol, r, local_day):
                    out["bars"] += 1
                    s.flush()
                    gx.find_moves(s, g.symbol, days=5)
                for ph, pct in phase_moves(mstatus, r).items():
                    lv = level(pct, step)
                    if lv < step:
                        continue
                    d = "up" if pct > 0 else "down"
                    day_st = st.setdefault(str(local_day), {}).setdefault(g.symbol, {})
                    slot = f"{'post' if ph == 'post' else 'day'}:{d}"      # pre-market and the session share one ladder
                    if day_st.get(slot, 0) >= lv:
                        continue
                    day_st[slot] = lv
                    moved.append((g, r, ph, pct, lv, local_day))
        # 2. news over the network, with no write held open: the stocks that just moved, then the round-robin
        moved_syms = {m[0].symbol for m in moved}
        for g in active:
            forced = g.symbol in moved_syms
            if not forced and g not in news_due:
                continue
            use_google = forced or google_left > 0
            if not forced and use_google:
                google_left -= 1
            out["news"] += fetch_news_for(g, use_google, fh_get, g_get)
        with SessionLocal.begin() as s:                 # 3. the alerts, from what is stored now
            now_local = now.astimezone(COLOMBO).replace(tzinfo=None)
            for g, r, ph, pct, lv, local_day in moved:
                t = gx.split(g.symbol)[1]
                h = newest_headline(s, g.symbol, now_local - timedelta(hours=18), pct > 0)
                delay = gx._quotes["rows"].get(g.symbol, {}).get("delay_min")
                price = r.get("premarket_close") if ph == "pre" else r.get("postmarket_close") if ph == "post" else r.get("close")
                txt = (f"{pct:+.1f}% {PHASE_LABEL[ph]} at {_fmt_price(price, r.get('currency'))}" + (f" ({delay} min delayed)" if delay else "")
                       + (f" · pre-market {float(r['premarket_change']):+.1f}%" if ph == "day" and r.get("premarket_change") is not None and abs(float(r["premarket_change"])) >= step else "")
                       + (f": “{h['title']}” ({h.get('outlet') or 'news'})" if h else ""))
                items.append({"kind": "world_move", "symbol": g.symbol, "inbox": txt, "tg_level": "big", "rank": 60 + lv,
                              "key": f"wlive:{g.symbol}:{local_day}:{ph}:{'up' if pct > 0 else 'down'}:{lv}",
                              "data": {"pct": pct, "phase": ph, "level": lv, "date": str(local_day), "link": h["link"] if h else None, "live": True},
                              "telegram": f"{'🚀' if pct > 0 else '🔻'} <b>{html.escape(t)}</b> {html.escape(g.name)} {html.escape(txt)}"})
            pats = {g.symbol: gx._patterns(g) for g in stocks}
            for g in active:
                items += major_items(s, g, now_local, float(c["major_news_hours"]), pats)
            _save_state(s, st)
            _mark(s, True, active=len(active), at=now.isoformat(timespec="seconds"))
        from . import world_alerts
        sent = world_alerts.emit_many(items, head="🌍 <b>{n} world alerts</b>") if items else {"events": 0, "telegram": 0}
        try:                                       # breakouts / breaks of structure, regular session only (breakouts/live.py)
            from .breakouts.live import check_glb
            open_rows = {g.symbol: rows[g.symbol] for g in active if g.symbol in rows
                         and states.get(wm.market_of(gx.split(g.symbol)[0]) or "", "closed") == "open"}
            if open_rows:
                out["breakouts"] = len(check_glb(open_rows, now))
        except Exception as exc:  # noqa: BLE001
            log.warning("GLB breakout watch failed: %s", exc)
        return {**out, **sent}
    except Exception as exc:
        log.warning("world live: %s", exc)
        try:
            with SessionLocal.begin() as s:
                _mark(s, False, str(exc))
        except Exception:  # noqa: BLE001
            pass
        return {"error": str(exc)[:200]}
    finally:
        _lock.release()


def covered_by_live(s: Session, symbol: str, d: date) -> bool:
    """Did an intraday level alert already announce this stock's move that day? (the nightly recap then stays quiet)"""
    return s.scalar(select(AlertEvent.id).where(AlertEvent.key.like(f"wlive:{symbol}:{d}:%")).limit(1)) is not None
