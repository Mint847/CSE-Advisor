"""Breakout and break-of-structure alerts (29 Nov 2026).

- levels.py: each evening, every level that can break for the watched stocks (the user's lists and holdings, the liquid
  stocks the screener ranks, GLB stocks): chart-pattern lines, SMC swing highs / lows (BoS / CHoCH, daily and weekly),
  support / resistance, 52-week high / low, trendlines; with ATR, average volume and a volume-by-time-of-day profile.
- live.py: every minute in the session, a heads-up near a level with volume building, a high-priority alert on a break
  with a volume spike, and intraday 15-minute / 1-hour structure breaks for the user's stocks.
- eod.py: the close's verdict (confirmed / fake-out), failed breakouts over the next sessions, breaks nobody watched
  live, and each alert's track record.
- study.py: does a break with a volume spike lead anywhere on the CSE? (QLAB > Breakouts)

Alerts only: nothing here changes an engine's verdict or score.
"""
from __future__ import annotations

from typing import Any

from ..config import settings

DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "near_atr": 0.5, "near_pct": 2.0,          # heads-up: within 0.5 ATR and 2% of the level
    "setup_rvol": 1.5,                         # ... with volume running at 1.5x normal for the time of day
    "break_atr": 0.1,                          # a live break: price beyond the level by 0.1 ATR
    "break_rvol": 2.0, "break_rvol15": 3.0,    # volume spike: 2x normal for the time of day, or 3x in the last 15 minutes
    "close_atr": 0.2,                          # the close confirms a break when beyond the level by 0.2 ATR
    "min_turnover": 2_000_000,                 # LKR traded today before a CSE break counts (thin stocks print odd prices)
    "liquid_high_rvol": 3.0, "liquid_high_turnover": 5_000_000,   # stocks you don't follow: high priority only when this strong
    "fail_sessions": 3,                        # a confirmed break that closes back inside within this many sessions failed
    "max_per_stock_day": 6,
    "range_pct": 12.0, "range_atr": 6.0,       # levels further than this from the close are not watched
    "intraday": True,                          # 15-minute / 1-hour structure for your stocks
    "bos_style": "tjr",                        # BoS definition: "tjr" (colour-flip swings, a displacement candle must close
                                               # beyond), "tjr_close" (colour-flip swings, any close) or "fractal" (the
                                               # SMC engine's rule: 3 bars each side, any close)
    "displacement": 0.5,                       # tjr: the breaking candle's body must be at least this share of its range
}


def cfg() -> dict[str, Any]:
    return {**DEFAULTS, **((settings().get("breakouts") or {}))}
