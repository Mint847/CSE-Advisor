"""The close's verdict on each break, breaks nobody saw live, failed breakouts, and each alert's track record.

- After the CSE close (14:40, and again in the 15:30 evening run; both are idempotent): every level in the book that
  the day's close is beyond by 0.2 ATR is CONFIRMED (with the day's volume against its average). A level that broke live
  but closed back inside is a FAKE-OUT. A break confirmed in the last 3 sessions whose close is now back inside FAILED.
- GLB stocks: the same from their daily bars, each morning after the US close.
- The track record: each break's move after 1, 5 and 20 sessions in the direction of the break (CSE: against the ASPI),
  filled in as the sessions pass; each new alert quotes how the earlier ones on that stock went.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import BreakoutEvent, LevelBook, MarketClose, MarketDaily, SessionLocal
from . import cfg
from .deliver import send, tg_text

log = logging.getLogger(__name__)


def _closes(s: Session, symbol: str, market: str) -> pd.Series:
    if market == "glb":
        from ..globalstocks import frame
        df = frame(s, symbol)
        return df["close"].astype(float) if len(df) else pd.Series(dtype=float)
    rows = s.execute(select(MarketClose.date, MarketClose.close).where(MarketClose.symbol == symbol).order_by(MarketClose.date)).all()
    ser = pd.Series({pd.Timestamp(d): float(c) for d, c in rows}, dtype=float)
    if ser.empty:
        from ..db import PriceDaily
        rows = s.execute(select(PriceDaily.date, PriceDaily.close).where(PriceDaily.symbol == symbol).order_by(PriceDaily.date)).all()
        ser = pd.Series({pd.Timestamp(d): float(c) for d, c in rows}, dtype=float)
    return ser.sort_index()


def _day_volume(s: Session, symbol: str, d: date, market: str) -> float | None:
    if market == "glb":
        from ..globalstocks import frame
        df = frame(s, symbol)
        return float(df["volume"].iloc[-1]) if len(df) else None
    return s.scalar(select(MarketClose.volume).where(MarketClose.symbol == symbol, MarketClose.date == d))


def _day_bar(s: Session, symbol: str, d: date, market: str) -> tuple[float, float, float, float | None] | None:
    """The day's (open, high, low, previous close) for the displacement test, or None when it isn't stored."""
    if market == "glb":
        from ..globalstocks import frame
        df = frame(s, symbol)
        if len(df) and df.index[-1].date() == d:
            prev = float(df["close"].iloc[-2]) if len(df) > 1 else None
            return float(df["open"].iloc[-1]), float(df["high"].iloc[-1]), float(df["low"].iloc[-1]), prev
        return None
    from ..db import BreakoutBar, PriceDaily
    for model in (PriceDaily, BreakoutBar):
        rows = s.execute(select(model.date, model.open, model.high, model.low, model.close).where(model.symbol == symbol, model.date <= d)
                         .order_by(model.date.desc()).limit(2)).all()
        if rows and rows[0][0] == d and rows[0][2] and rows[0][3]:
            est = model is PriceDaily and s.scalar(select(PriceDaily.open_estimated).where(PriceDaily.symbol == symbol, PriceDaily.date == d))
            prev = float(rows[1][4]) if len(rows) > 1 else None
            return (float("nan") if est else float(rows[0][1] or "nan")), float(rows[0][2]), float(rows[0][3]), prev
    return None


def body_share(close: float, bar: tuple | None) -> float | None:
    """|body| / range of the day's candle (open, high, low, previous close), or None when unknown. A missing open uses
    the previous close, as the structure code does."""
    if not bar:
        return None
    o, h, l, prev = bar
    if h is None or l is None or not np.isfinite(h) or not np.isfinite(l) or h - l <= 0:
        return None
    op = o if o is not None and np.isfinite(o) and o > 0 else prev
    if op is None or not np.isfinite(op):
        return None
    return abs(close - op) / (h - l)


def close_check(day: date | None = None, market: str = "cse", closes: dict[str, tuple] | None = None) -> dict[str, Any]:
    """The verdict of the close on `day`. `closes` (symbol -> (close, volume[, open, high, low, previous close])) comes
    from the live quotes right after the close; otherwise the stored closes are used.

    A TJR-style structure level (breakouts.bos_style "tjr") also needs the day's candle to be a displacement candle (body
    at least half its range). A close beyond on a weaker candle is a WEAK CLOSE: not a BoS by that rule, and the level
    stays in the book."""
    from ..cse_client import now_local
    c = cfg()
    day = day or now_local().date()
    out = {"confirmed": 0, "weak": 0, "fakeout": 0, "failed": 0}
    min_body = float(c.get("displacement", 0.5))
    items: list[dict[str, Any]] = []
    with SessionLocal.begin() as s:
        books = [b for b in s.scalars(select(LevelBook).where(LevelBook.market == market)) if b.date < day or market == "glb"]
        today_ev = {(e.symbol, e.level_id, e.stage): e for e in s.scalars(select(BreakoutEvent).where(BreakoutEvent.day == day))}
        for b in books:
            if closes is not None:
                got = closes.get(b.symbol)
                if not got:
                    continue
                close, vol = got[0], got[1]
                bar = tuple(got[2:6]) if len(got) >= 6 else None
            else:
                ser = _closes(s, b.symbol, market)
                if ser.empty or (market == "cse" and ser.index[-1].date() != day):
                    continue
                close, vol = float(ser.iloc[-1]), _day_volume(s, b.symbol, ser.index[-1].date(), market)
                bar = None
            bar_loaded = bar is not None
            a = b.atr or 0
            if not a:
                continue
            day_rvol = (vol / b.avg_vol) if vol and b.avg_vol else None
            for lv in b.levels or []:
                L = float(lv["price"])
                beyond = (close - L) if lv["dir"] == "up" else (L - close)
                broke_live = any((b.symbol, lv["id"], st) in today_ev for st in ("break", "break_novol"))
                share = None
                if beyond >= c["close_atr"] * a and lv.get("scenario") == "smc" and lv.get("style") == "tjr":
                    if not bar_loaded:
                        bar, bar_loaded = _day_bar(s, b.symbol, day, market), True
                    share = body_share(close, bar)
                if beyond >= c["close_atr"] * a and share is not None and share < min_body:
                    stage, vol_ok, prio = "weak", False, "normal"
                elif beyond >= c["close_atr"] * a:
                    stage = "confirmed"
                    vol_ok = (day_rvol or 0) >= 1.5
                    live_high = (b.symbol, lv["id"], "break") in today_ev and today_ev[(b.symbol, lv["id"], "break")].priority == "high"
                    prio = "high" if vol_ok and b.source in ("yours", "glb") and not live_high else "normal"
                elif broke_live and beyond < 0:
                    stage, vol_ok, prio = "fakeout", False, "high" if b.source in ("yours", "glb") else "normal"
                else:
                    continue
                if (b.symbol, lv["id"], stage) in today_ev:
                    continue
                ev = BreakoutEvent(symbol=b.symbol, market=market, level_id=lv["id"], stage=stage, direction=lv["dir"], scenario=lv["scenario"],
                                   kind=lv["kind"], name=lv["name"][:160], level=L, price=close, rvol=day_rvol, volume_ok=vol_ok, priority=prio,
                                   day=day, data={"tf": lv.get("tf", "1D"), "unseen": not broke_live, "target": lv.get("target"),
                                                  "invalidation": lv.get("invalidation"), "atr": a, "body_share": share})
                s.add(ev)
                today_ev[(b.symbol, lv["id"], stage)] = ev
                out[stage] += 1
                items.append(_item(b, lv, stage, prio, close, day_rvol, day, not broke_live, body=share))
        # failed: a break confirmed in the last few sessions whose close is now back inside
        since = day - timedelta(days=int(c["fail_sessions"]) * 2 + 4)
        for e in s.scalars(select(BreakoutEvent).where(BreakoutEvent.stage == "confirmed", BreakoutEvent.market == market,
                                                       BreakoutEvent.day >= since, BreakoutEvent.day < day)):
            if (e.symbol, e.level_id, "failed") in today_ev or s.scalar(select(BreakoutEvent.id).where(
                    BreakoutEvent.symbol == e.symbol, BreakoutEvent.level_id == e.level_id, BreakoutEvent.stage == "failed")):
                continue
            ser = _closes(s, e.symbol, market)
            close = closes[e.symbol][0] if closes is not None and e.symbol in closes else (float(ser.iloc[-1]) if len(ser) else None)
            if close is None:
                continue
            # sessions since the break: stored closes after it (+ today when today's close came live), else weekdays
            if len(ser):
                sessions = int(((ser.index.date > e.day) & (ser.index.date < day)).sum()) + 1
            else:
                sessions = int(np.busday_count(e.day, day))
            if sessions > int(c["fail_sessions"]):
                continue
            back = (close < e.level) if e.direction == "up" else (close > e.level)
            if not back:
                continue
            book = s.get(LevelBook, e.symbol)
            prio = "high" if book is not None and book.source in ("yours", "glb") else "normal"
            s.add(BreakoutEvent(symbol=e.symbol, market=market, level_id=e.level_id, stage="failed", direction=e.direction, scenario=e.scenario,
                                kind=e.kind, name=e.name, level=e.level, price=close, rvol=None, volume_ok=False, priority=prio, day=day,
                                data={"confirmed_on": str(e.day)}))
            out["failed"] += 1
            lv = {"id": e.level_id, "dir": e.direction, "kind": e.kind, "scenario": e.scenario, "name": e.name, "price": e.level}
            items.append(_item(book, lv, "failed", prio, close, None, day, False, symbol=e.symbol, market=market, confirmed_on=e.day))
    if items:
        try:
            send(items)
        except Exception as exc:                                  # noqa: BLE001
            log.warning("breakout close delivery failed: %s", exc)
    return out


def _item(book: LevelBook | None, lv: dict[str, Any], stage: str, prio: str, close: float, rvol: float | None, day: date, unseen: bool,
          symbol: str | None = None, market: str | None = None, confirmed_on: date | None = None, body: float | None = None) -> dict[str, Any]:
    from .live import ticker
    sym = symbol or book.symbol
    mkt = market or (book.market if book else "cse")
    d = lv["dir"]
    t = ticker(sym)
    if stage == "confirmed":
        txt = (f"{t} closed {'above' if d == 'up' else 'below'} the {lv['name']} at {close:,.2f}"
               + (f" on {rvol:.1f}× its average volume" if rvol else "") + "."
               + (" (It broke after hours or between checks: no live alert went out.)" if unseen else ""))
        if lv.get("target"):
            txt += f" Target {lv['target']:,.2f}."
        if body is not None:
            txt += f" A displacement candle (body {body:.0%} of the day's range), as TJR's rule needs."
    elif stage == "weak":
        word = {"bos": "BoS", "choch": "CHoCH"}.get(lv["kind"], "break")
        txt = (f"{t} closed {'above' if d == 'up' else 'below'} the {lv['name']} at {close:,.2f}, but on a weak candle "
               f"(body {body or 0:.0%} of the day's range; TJR's rule needs at least half): not a {word} yet. "
               f"The swing stays on the watch list; a strong close beyond it would count.")
    elif stage == "fakeout":
        txt = f"{t} broke the {lv['name']} during the day but closed back inside at {close:,.2f}: a fake-out (often a trap)."
    else:
        txt = (f"{t} closed back {'below' if d == 'up' else 'above'} the {lv['name']} at {close:,.2f}"
               + (f", {(day - confirmed_on).days} days after the break was confirmed" if confirmed_on else "") + ": the breakout FAILED.")
    tr = track_line(sym, "break")
    if tr and stage == "confirmed":
        txt += " " + tr
    it = {"symbol": sym, "market": mkt, "stage": stage, "dir": d, "kind": lv["kind"], "priority": prio, "inbox": txt,
          "key": f"brk:{sym}:{lv['id']}:{stage}:{day}",
          "data": {"scenario": lv["scenario"], "kind": lv["kind"], "level": lv["price"], "price": close, "rvol": rvol, "unseen": unseen,
                   "names": [lv["name"]], "target": lv.get("target")}}
    it["telegram"] = tg_text(it)
    return it


# ---------------------------------------------------------------- track record
def track_line(symbol: str, stage: str = "break") -> str | None:
    """"Earlier breaks on JKH: 4, 2 kept going after 5 sessions." from the filled-in track record."""
    with SessionLocal() as s:
        rows = list(s.scalars(select(BreakoutEvent).where(BreakoutEvent.symbol == symbol, BreakoutEvent.stage.in_((stage, "confirmed")),
                                                          BreakoutEvent.r5.is_not(None)).order_by(BreakoutEvent.day.desc()).limit(12)))
    if not rows:
        return None
    seen: dict[str, BreakoutEvent] = {}
    for r in rows:
        seen.setdefault(f"{r.level_id}:{r.day}", r)
    rs = list(seen.values())
    ok = sum(1 for r in rs if (r.r5 or 0) > 0)
    return f"Earlier breaks on this stock: {len(rs)}, {ok} kept going after 5 sessions."


def fill_track_record(today: date | None = None) -> int:
    """r1 / r5 / r20: the move after the break's day in its direction (CSE: minus the ASPI's), once those sessions exist."""
    from ..cse_client import now_local
    today = today or now_local().date()
    n = 0
    with SessionLocal.begin() as s:
        aspi = pd.Series({pd.Timestamp(d): v for d, v in s.execute(select(MarketDaily.date, MarketDaily.aspi).where(MarketDaily.aspi.is_not(None)))},
                         dtype=float).sort_index()
        todo = list(s.scalars(select(BreakoutEvent).where(BreakoutEvent.r20.is_(None), BreakoutEvent.stage.in_(("break", "break_novol", "confirmed")),
                                                          BreakoutEvent.day >= today - timedelta(days=90))))
        cache: dict[str, pd.Series] = {}
        for e in todo:
            ser = cache.get(e.symbol)
            if ser is None:
                ser = cache[e.symbol] = _closes(s, e.symbol, e.market)
            if ser.empty:
                continue
            after = ser[ser.index.date > e.day]
            sign = 1 if e.direction == "up" else -1
            for h, col in ((1, "r1"), (5, "r5"), (20, "r20")):
                if getattr(e, col) is not None or len(after) < h:
                    continue
                end = after.index[h - 1]
                r = float(after.iloc[h - 1] / e.price - 1)
                if e.market == "cse" and len(aspi):
                    a0 = aspi[aspi.index.date <= e.day]
                    a1 = aspi[aspi.index <= end]
                    if len(a0) and len(a1):
                        r -= float(a1.iloc[-1] / a0.iloc[-1] - 1)
                setattr(e, col, round(sign * r, 6))
                n += 1
    return n


def glb_morning(day: date | None = None) -> dict[str, Any]:
    """After the US close (morning in Colombo): the close's verdict for GLB stocks, then their book for the next session."""
    from . import levels
    out = {"close": close_check(day, market="glb")}
    from ..db import GlobalStock
    with SessionLocal() as s:
        syms = {g.symbol: "glb" for g in s.scalars(select(GlobalStock))}
    out["book"] = levels.build(syms, glb=False)
    return out


def evening(day: date | None = None) -> dict[str, Any]:
    """The 15:30 run: the close's verdict (if the 14:40 check missed anything), the track record, then tomorrow's book."""
    from . import levels
    out = {"close": close_check(day), "track": fill_track_record(day)}
    from .live import watcher
    from .levels import watched
    with SessionLocal() as s:
        todo = watched(s)
    out["book"] = levels.build(todo, glb=False)
    watcher.books_at = 0.0                                          # reload tomorrow's book
    return out
