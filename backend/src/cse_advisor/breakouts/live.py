"""The live watcher: every minute in the CSE session (after the trade-summary fetch in live.py) and every 5 minutes for
GLB stocks (world_live.poll), each watched stock's price and volume against its level book.

- volume is measured against normal for the time of day: today's volume so far / (20-day average x the share of a normal
  day's volume done by now, from the stock's own intraday history). A 15-minute version catches a sudden burst;
- SETUP: price within 0.5 ATR (and 2%) of an unbroken level with volume running 1.5x normal: a heads-up;
- BREAK: price beyond the level by 0.1 ATR with a volume spike (2x normal, or 3x in the last 15 minutes) and enough
  turnover: high priority. Without the spike it is logged as "no volume yet" (normal priority), and upgraded if the
  volume arrives later in the day;
- intraday structure for your stocks: a completed 15-minute or 1-hour bar closing beyond the last swing high / low
  (BoS / CHoCH on that timeframe).
Each (stock, level, stage) fires once a day (breakout_events has a unique key), across restarts.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
from sqlalchemy import select

from ..db import BreakoutEvent, LevelBook, PriceIntraday, SessionLocal
from . import cfg
from .deliver import send, tg_text
from .levels import expected_share

log = logging.getLogger(__name__)
_lock = threading.Lock()
OPEN_MIN = 9 * 60 + 30


def ticker(symbol: str) -> str:
    return symbol.split(":")[-1] if ":" in symbol else symbol.split(".")[0] + ("" if symbol.endswith(".N0000") or "." not in symbol else "." + symbol.split(".")[1][0])


class Watcher:
    def __init__(self) -> None:
        self.books: dict[str, LevelBook] = {}
        self.books_at = 0.0
        self.day: date | None = None
        self.snaps: dict[str, list[tuple[float, float, float]]] = {}    # symbol -> [(minute of session, price, cumulative volume)]
        self.prior: dict[str, dict[str, list[dict[str, Any]]]] = {}     # symbol -> tf -> earlier sessions' bars
        self.fired: set[tuple[str, str, str]] = set()                    # (symbol, level id, stage) today

    # ------------------------------------------------------------ books
    def load(self, max_age: float = 300) -> None:
        if self.books and time.monotonic() - self.books_at < max_age:
            return
        with SessionLocal() as s:
            self.books = {b.symbol: b for b in s.scalars(select(LevelBook))}
            for b in self.books.values():
                s.expunge(b)
        self.books_at = time.monotonic()

    def _new_day(self, d: date) -> None:
        if self.day == d:
            return
        self.day, self.snaps, self.prior = d, {}, {}
        with SessionLocal() as s:
            self.fired = {(e.symbol, e.level_id, e.stage) for e in s.scalars(select(BreakoutEvent).where(BreakoutEvent.day == d))}

    # ------------------------------------------------------------ measures
    def rvol(self, book: LevelBook, volume: float | None, share: float) -> float | None:
        if not volume or not book.avg_vol or share < 0.02:
            return None
        exp = book.avg_vol * share
        return float(volume / exp) if exp > 0 else None

    def rvol15(self, book: LevelBook, sym: str, minute: float) -> float | None:
        sn = self.snaps.get(sym) or []
        if len(sn) < 2 or not book.avg_vol:
            return None
        past = [x for x in sn if x[0] <= minute - 15]
        if not past:
            return None
        dv = sn[-1][2] - past[-1][2]
        share = expected_share(book.profile, minute) - expected_share(book.profile, past[-1][0])
        exp = book.avg_vol * share
        return float(dv / exp) if exp > 0 and dv > 0 else None

    # ------------------------------------------------------------ the check
    def assess(self, book: LevelBook, price: float, rvol: float | None, rvol15: float | None, turnover: float | None,
               change_pct: float | None) -> list[dict[str, Any]]:
        """Which levels this price breaks or nears, with the stage and priority each would fire at."""
        c = cfg()
        a = book.atr or 0
        if not a or not price:
            return []
        out = []
        # a spike: 2x normal for the time of day, or a 3x burst in the last 15 minutes on a day that is at least normal
        # (the replay showed 15-minute bursts on 0.3x days were noise)
        vol_ok = (rvol or 0) >= c["break_rvol"] or ((rvol15 or 0) >= c["break_rvol15"] and (rvol or 0) >= 1.0)
        traded = book.market == "glb" or (turnover or 0) >= c["min_turnover"]
        for lv in book.levels or []:
            L = float(lv["price"])
            beyond = (price - L) if lv["dir"] == "up" else (L - price)
            if beyond >= c["break_atr"] * a:
                if not traded:
                    continue
                stage = "break" if vol_ok else "break_novol"
                if stage == "break":
                    strong = (rvol or 0) >= c["liquid_high_rvol"] and (turnover or 0) >= c["liquid_high_turnover"]
                    prio = "high" if book.source in ("yours", "glb") or strong else "normal"
                else:
                    prio = "normal"
            elif 0 < -beyond <= c["near_atr"] * a and (-beyond) / L * 100 <= c["near_pct"] and (rvol or 0) >= c["setup_rvol"] and traded:
                stage, prio = "setup", "normal"
            else:
                continue
            out.append({"level": lv, "stage": stage, "priority": prio, "beyond": beyond, "vol_ok": vol_ok})
        return out

    def check(self, quotes: dict[str, dict[str, Any]], now: datetime, market: str = "cse",
              share_of: Any = None) -> list[dict[str, Any]]:
        """One look. `quotes`: symbol -> {close, volume, turnover, change_pct}. `share_of(symbol)` (GLB) gives the share of
        the session done; the CSE uses the clock (09:30-14:30). Returns the items sent."""
        if not cfg()["enabled"]:
            return []
        with _lock:
            self.load()
            self._new_day(now.date())
            minute = (now.hour * 60 + now.minute) - OPEN_MIN
            items: list[dict[str, Any]] = []
            for sym, book in self.books.items():
                if (book.market or "cse") != market:
                    continue
                q = quotes.get(sym)
                if not q or not q.get("close"):
                    continue
                if market == "cse" and q.get("time") and q["time"] != str(now.date()):
                    continue                                      # no trade today yet
                price, vol = float(q["close"]), q.get("volume")
                if market == "cse":
                    sn = self.snaps.setdefault(sym, [])
                    if not sn or sn[-1][0] < minute:
                        sn.append((float(minute), price, float(vol or 0)))
                    share = expected_share(book.profile, minute)
                    rv15 = self.rvol15(book, sym, minute)
                else:
                    share = share_of(sym) if share_of else 1.0
                    rv15 = None
                rv = self.rvol(book, vol, share)
                hits = self.assess(book, price, rv, rv15, q.get("turnover"), q.get("change_pct"))
                if market == "cse" and book.source == "yours" and cfg()["intraday"]:
                    hits += self.intraday_breaks(book, sym, minute, rv15, rv)
                fresh = []
                for h in hits:
                    lid = h["level"]["id"]
                    if (sym, lid, h["stage"]) in self.fired:
                        continue
                    if h["stage"] == "setup" and any((sym, lid, st) in self.fired for st in ("break", "break_novol")):
                        continue
                    if h["stage"] == "break_novol" and (sym, lid, "break") in self.fired:
                        continue
                    fresh.append(h)
                if fresh:
                    items += self._record(book, sym, price, rv, rv15, q, fresh, now)
            if items:
                try:
                    send(items)
                except Exception as exc:                          # noqa: BLE001
                    log.warning("breakout delivery failed: %s", exc)
            return items

    # ------------------------------------------------------------ intraday structure (15m / 1h) for your stocks
    def _prior_bars(self, sym: str, tf: str) -> list[dict[str, Any]]:
        got = self.prior.setdefault(sym, {})
        if tf not in got:
            since = datetime.combine(self.day - timedelta(days=8), datetime.min.time())
            with SessionLocal() as s:
                rows = s.execute(select(PriceIntraday.ts, PriceIntraday.open, PriceIntraday.high, PriceIntraday.low, PriceIntraday.close)
                                 .where(PriceIntraday.symbol == sym, PriceIntraday.interval == tf, PriceIntraday.ts >= since,
                                        PriceIntraday.ts < datetime.combine(self.day, datetime.min.time())).order_by(PriceIntraday.ts)).all()
            seen: dict[datetime, dict] = {}
            for ts, o, h, l, c in rows:
                seen[ts] = {"ts": ts, "open": o, "high": h, "low": l, "close": c}
            got[tf] = list(seen.values())
        return got[tf]

    def _today_bars(self, sym: str, step: int, minute: float) -> list[dict[str, Any]]:
        """Completed bars of `step` minutes from today's 1-minute snapshots."""
        out = []
        sn = self.snaps.get(sym) or []
        for k in range(int(minute // step)):
            seg = [p for m, p, _ in sn if k * step <= m < (k + 1) * step] or ([sn[0][1]] if sn and k == 0 else [])
            if not seg:
                continue
            out.append({"ts": datetime.combine(self.day, datetime.min.time()) + timedelta(minutes=OPEN_MIN + k * step),
                        "open": seg[0], "high": max(seg), "low": min(seg), "close": seg[-1]})
        return out

    def intraday_breaks(self, book: LevelBook, sym: str, minute: float, rv15: float | None, rv: float | None = None) -> list[dict[str, Any]]:
        """A completed 15-minute / 1-hour bar closing beyond the last swing on that timeframe. Only with a volume burst (3x
        in the last 15 minutes, and the day's volume at least normal) and only when it clears the swing by a quarter of
        the daily ATR and two price ticks: a replay of eight sessions (Nov 2026) showed one-tick 15-minute "breaks" on no
        volume made up three quarters of everything, so those are not sent.

        The swings and the break rule follow breakouts.bos_style (default "tjr": colour-flip swings, and the bar that
        breaks must be a displacement candle)."""
        from ..analysis.smc import structure_style
        from .levels import bos_style
        out = []
        c = cfg()
        if (rv15 or 0) < c["break_rvol15"] or (rv or 0) < 1.0:
            return out
        for tf, step in (("15m", 15), ("1h", 60)):
            today = self._today_bars(sym, step, minute)
            if not today:
                continue
            bars = self._prior_bars(sym, tf) + today
            if len(bars) < 12:
                continue
            h = np.array([b["high"] for b in bars], float)
            l = np.array([b["low"] for b in bars], float)
            cl = np.array([b["close"] for b in bars], float)
            op = np.array([b.get("open") if b.get("open") is not None else np.nan for b in bars], float)
            ev = structure_style(op, h, l, cl, bos_style(), k=2, min_body=float(c.get("displacement", 0.5)))["events"]
            if not ev or ev[-1]["idx"] != len(bars) - 1:
                continue                                          # only a break on the bar that just completed
            e = ev[-1]
            tick = 0.10 if cl[-1] < 100 else 0.25                 # the CSE's price steps
            if abs(cl[-1] - e["level"]) < max(0.25 * (book.atr or 0), 2 * tick):
                continue
            swing_ts = bars[e["swing_idx"]]["ts"]
            vol_ok = True
            lv = {"id": f"I{tf}:{swing_ts:%Y%m%d%H%M}:{e['dir']}", "scenario": "smc", "kind": e["kind"], "dir": e["dir"], "tf": tf,
                  "price": float(e["level"]), "name": f"{tf} swing {'high' if e['dir'] == 'up' else 'low'} {e['level']:.2f} "
                  f"({'CHoCH: the ' + tf + ' trend turns' if e['kind'] == 'choch' else 'BoS: the ' + tf + ' trend continues'})"}
            out.append({"level": lv, "stage": "break" if vol_ok else "break_novol", "priority": "high" if vol_ok else "normal",
                        "beyond": abs(cl[-1] - e["level"]), "vol_ok": vol_ok})
        return out

    # ------------------------------------------------------------ record and word
    def _record(self, book: LevelBook, sym: str, price: float, rv: float | None, rv15: float | None, q: dict[str, Any],
                hits: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
        """Store each new stage (the unique key makes it once a day) and word one message per stage for this stock."""
        from .eod import track_line
        c = cfg()
        stored: list[dict[str, Any]] = []
        with SessionLocal.begin() as s:
            n_today = len([1 for k in self.fired if k[0] == sym])
            for h in hits:
                if n_today >= c["max_per_stock_day"] and h["priority"] != "high":
                    continue
                lv = h["level"]
                self.fired.add((sym, lv["id"], h["stage"]))
                if s.scalar(select(BreakoutEvent.id).where(BreakoutEvent.symbol == sym, BreakoutEvent.level_id == lv["id"],
                                                          BreakoutEvent.stage == h["stage"], BreakoutEvent.day == now.date())):
                    continue
                s.add(BreakoutEvent(symbol=sym, market=book.market or "cse", level_id=lv["id"], stage=h["stage"], direction=lv["dir"],
                                    scenario=lv["scenario"], kind=lv["kind"], name=lv["name"][:160], level=float(lv["price"]), price=price,
                                    rvol=rv if rv is not None else rv15, volume_ok=bool(h["vol_ok"]), priority=h["priority"], day=now.date(),
                                    data={"tf": lv.get("tf", "1D"), "also": lv.get("also"), "target": lv.get("target"),
                                          "invalidation": lv.get("invalidation"), "rvol15": rv15, "atr": book.atr}))
                n_today += 1
                stored.append(h)
        by_stage: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for h in stored:
            by_stage.setdefault((h["stage"], h["level"]["dir"]), []).append(h)
        items = []
        for (stage, d), hs in by_stage.items():
            lead = max(hs, key=lambda h: (h["priority"] == "high", -["pattern", "smc", "trendline", "level"].index(h["level"]["scenario"])))
            lv = lead["level"]
            names = [h["level"]["name"] for h in hs] + [x for h in hs for x in (h["level"].get("also") or [])]
            names = list(dict.fromkeys(names))
            gap = abs(lead["beyond"])
            verb = {"setup": f"is {gap:,.2f} ({gap / lv['price'] * 100:.1f}%) {'below' if d == 'up' else 'above'}", "break": "broke",
                    "break_novol": "broke"}[stage]
            mult = lambda x: "over 100×" if x >= 100 else f"{x:.1f}×"          # noqa: E731 - a thin stock's ratio can run to the thousands
            vol_txt = (f" on {mult(rv)} normal volume for this time of day" if rv is not None else "") + \
                      (f" (last 15 min {mult(rv15)})" if rv15 and rv15 >= 2 else "")
            chg = q.get("change_pct")
            txt = (f"{ticker(sym)} {verb} the {names[0]} at {price:,.2f}" + (f" ({chg:+.2f}% today)" if chg is not None else "") + vol_txt + ".")
            if len(names) > 1:
                txt += " Also: " + "; ".join(names[1:4]) + "."
            if stage == "break_novol":
                txt += " Volume has not confirmed it yet: a break on thin volume often fails."
            if lv.get("target"):
                txt += f" Target {lv['target']:,.2f}"
                txt += f", invalid {'below' if d == 'up' else 'above'} {lv['invalidation']:,.2f}." if lv.get("invalidation") else "."
            tr = track_line(sym, stage if stage != "break_novol" else "break")
            if tr:
                txt += " " + tr
            it = {"symbol": sym, "market": book.market or "cse", "stage": stage, "dir": d, "kind": lv["kind"], "priority": lead["priority"],
                  "inbox": txt, "key": f"brk:{sym}:{lv['id']}:{stage}:{now.date()}",
                  "data": {"scenario": lv["scenario"], "kind": lv["kind"], "level": lv["price"], "price": price, "rvol": rv, "rvol15": rv15,
                           "tf": lv.get("tf", "1D"), "names": names, "target": lv.get("target"), "invalidation": lv.get("invalidation")}}
            it["telegram"] = tg_text(it)
            items.append(it)
        return items


watcher = Watcher()


def check_cse(quotes: dict[str, dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    return watcher.check(quotes, now, "cse")


def check_glb(rows: dict[str, dict[str, Any]], now_utc: datetime) -> list[dict[str, Any]]:
    """GLB quotes (TradingView scanner rows) while their market is open; the session share comes from world_markets."""
    from .. import world_markets as wm
    from .. import globalstocks as gx

    def share_of(sym: str) -> float:
        m = wm.market_of(gx.split(sym)[0])
        if not m:
            return 1.0
        sess = wm._sessions(m, now_utc.astimezone(gx.tz_of(sym)).date())
        total = sum((b - a).total_seconds() for a, b in sess)
        done = sum(max(0.0, (min(b, now_utc) - a).total_seconds()) for a, b in sess)
        return max(0.02, min(1.0, done / total)) if total else 1.0

    quotes = {sym: {"close": r.get("close"), "volume": r.get("volume"), "change_pct": r.get("change")} for sym, r in rows.items()}
    from ..cse_client import now_local
    local = now_local()
    return watcher.check(quotes, local, "glb", share_of)
