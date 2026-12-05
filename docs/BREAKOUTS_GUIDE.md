# Breakout and break-of-structure alerts

Added on 29 November 2026. These are alerts only: nothing here changes an engine's verdict or score.

## What was there before

- **Break of structure (BoS / CHoCH): never alerted.** It only showed up indirectly as an "[SMC] verdict change" in the
  15:30 digest.
- **Chart-pattern breakouts: only in the 15:30 digest.** Only high-priority patterns qualified, there was no volume
  check, and a forming pattern could be re-announced every night.
- **During the session:** only a bullish "price above trigger" for the engine's chosen plan, with no volume check.

## What happens now

Every minute of the CSE session (and every 5 minutes for GLB stocks while their market is open), each watched stock's
price and volume is checked against its **level book**.

### Which stocks

- Everything on your lists and holdings.
- The roughly 100 liquid stocks the screener ranks each night.
- Your GLB stocks.

### Which levels

The level book is rebuilt each evening:

| Scenario | Levels |
|---|---|
| Chart patterns still forming | bull / bear flag, triangles, wedges, rectangle, double top / bottom, head & shoulders, **cup & handle** and **channels** (both new): the breakout line, and the invalidation line (the pattern failing) |
| SMC structure | the last unbroken swing high and low, daily and weekly. Breaking one with the trend is a **BoS**, against it a **CHoCH**. Swings and breaks follow TJR's rule (see below) |
| Key levels | the nearest two support / resistance zones each side, the 52-week high and low, unbroken trendlines (projected to the next session) |
| Intraday structure (your stocks) | a completed 15-minute or 1-hour bar closing beyond the last swing on that timeframe, on a displacement candle |

Levels within a quarter ATR of each other are merged into one, for example "bull-flag line + daily swing high +
52-week high". Each level has a stable id, so it is never announced twice.

### What counts as a break of structure (TJR's rule, since 30 November 2026)

- **Swings sit where the candles turn colour.** A run of up candles followed by a down candle makes a swing high, at the
  higher of the two highs at the turn. A run of down candles followed by an up candle makes a swing low. Candles with no
  body don't end a run.
- **A break needs a displacement candle to close beyond the swing.** Its body must be at least half its range.
  - A close beyond on a weaker candle doesn't count: the swing stays on the watch list.
  - A wick beyond that closes back inside is a liquidity sweep, not a break.
- **The live alert still fires during the day** on price and volume, before the candle has finished. The close then
  gives the verdict:
  - **CONFIRMED** when the day's candle was a displacement candle;
  - **WEAK CLOSE** when it closed beyond on a weak candle: not a BoS yet.
- **The SMC engine's own verdicts don't change.** The engine still uses its original rule: a swing is a high above the
  3 days each side, and any close beyond breaks it.
- Set `bos_style: fractal` to go back to that rule for the alerts too, or `tjr_close` for TJR's swings with any close.

### Volume is measured against normal for the time of day

Relative volume (RVOL) = today's volume so far ÷ (20-day average × the share of a normal day's volume done by now). The
share comes from each stock's own intraday history; for example, COMB does 54% of its day's volume by 12:00. A
15-minute version catches a sudden burst.

### The stages

| Stage | When | Priority |
|---|---|---|
| 👀 **SETUP** | price within 0.5 ATR (and 2%) of a level, with volume running at 1.5× normal | normal |
| 🚨 ⚡ **BREAKOUT / BREAKDOWN / BoS / CHoCH** | price beyond the level by 0.1 ATR **with a volume spike**: 2× normal for the time of day, or 3× in the last 15 minutes on a day that is at least normal; and at least LKR 2 M traded | **high**: your stocks and GLB, or the liquid market when 3× volume and LKR 5 M |
| ⚡ break · no volume | the same break without the spike. It is upgraded to high priority if the volume arrives later in the day | normal |
| ✅ **CONFIRMED** | the close (checked at 14:42 and again at 15:30) is beyond the level by 0.2 ATR, and for structure levels the day's candle is a displacement candle. Breaks that happened between checks are caught here too | high if on 1.5× volume and not already sent loud |
| 〰 **WEAK CLOSE** | a structure level closed beyond on a weak candle (body under half the range): not a BoS yet. It arrives with your "close" alerts | normal |
| ⚠ **FAKE-OUT** | it broke during the day but closed back inside | high for your stocks |
| ⚠ **FAILED** | a confirmed break that closes back inside within 3 sessions | high for your stocks |

### How alerts reach you

- **High priority:**
  - its own Telegram message at once (never folded into the digest), starting 🚨🟢 or 🚨🔴;
  - a phone notification that stays on screen until dismissed and vibrates;
  - the top of the inbox.
- **Normal:** the inbox, and a quiet phone notification.
- **The look:** breakouts use their own colours, which appear nowhere else:

  | Colour | Used for |
  |---|---|
  | cyan | up |
  | magenta | down |
  | violet | heads-up |
  | orange | fake-out / failed |

  Every badge also carries an icon and a word, so the colour is never the only signal.
- **Where to find them:**
  - the inbox has a **⚡ Breakouts** tab, and the bell's badge pulses cyan while one is unread;
  - each stock page has a **Breakout watch** strip, with the nearest levels and what broke lately. "Show on chart" draws
    the levels as dotted lines.

### Your rules

Two default rules are created:
- your stocks: every stage, Telegram for high priority;
- the liquid market: breaks and the close only.

Change them in **ALRT › Alert me when › Breakout / break of structure**.

## How noisy is it?

A replay of 8 real sessions (17-27 November 2026, 19 tracked stocks) gave:

| | Per day |
|---|---|
| All alerts | about 9 |
| High-priority breaks | about 4 |
| Heads-ups | 2-3 |
| Breaks without volume | about 3 |

The first version sent about 45 a day. Three quarters of those were one-tick 15-minute "breaks" on no volume; they are
no longer sent.

Good examples from the replay:
- MELS broke its bull-flag line on 12× normal volume;
- PKME broke its 52-week high, first logged "no volume yet", then upgraded to high priority at 3.5×;
- DOCK broke a falling trendline on 2.2×.

## Does it work? (Quant Lab › Breakouts)

Every daily close since 2013 that broke structure or made a new 52-week high or low, in 69 stocks (6,255 breaks). It
measures the move in the break's direction against the ASPI. 2023 onwards is held out.

| Break | on 2× volume, 20 sessions later | After costs | t | Held out (since 2023) | Verdict |
|---|---|---|---|---|---|
| New 52-week high | +6.3% | +3.6% | 3.6 | +7.4% | **holds** |
| BoS up | +2.1% | −0.5% | 4.1 | +2.1% | real, but smaller than the costs |
| CHoCH up | +2.3% | −0.3% | 1.9 | +3.1% | not reliable |
| BoS down / CHoCH down / new 52-week low | about 0 or negative | | | | no follow-through |

### Which BoS definition? (re-run 30 November 2026, the same 14 years)

| Definition | BoS up on 2× volume: breaks | 20 sessions later | After costs | t | Held out (since 2023) | Verdict |
|---|---|---|---|---|---|---|
| The app's original (3 days each side, any close) | 890 | +2.1% | −0.5% | 4.1 | +2.1% | smaller than the costs |
| TJR swings, any close | 1,203 | +2.4% | −0.2% | 3.9 | +2.8% | smaller than the costs |
| **TJR swings + displacement close** | 1,085 | **+3.1%** | **+0.4%** | 4.3 | +3.2% | **holds, just** |

- **It isn't tied to the 0.5 threshold.** A body of 0.3 to 0.7 of the range gives +2.8% to +3.1%, and +0.15% to +0.44%
  after costs.
- **The edge is thin.**
  - Three definitions were tried, so one passing could partly be luck.
  - The typical (median) break still lagged the ASPI by 0.4%: the average comes from a minority of big winners, and
  - fewer than half (47%) went the right way.
- **New 52-week highs on volume remain much stronger:** +3.6% after costs.
- **Downside BoS and CHoCH (any definition) still lead nowhere:** the stock tends to beat the ASPI afterwards.

- **Volume helps:** upside BoS goes +1.0% → +1.6% → +2.1% as volume rises from under 1× to over 2×. On average, a 2×
  volume break did 1.5 points better than one on below-average volume.
- **Breakouts on volume to new highs are the one result that held**, which matches the earlier factor study.
- **Downside breaks didn't lead anywhere** on the CSE, where short selling isn't available.
- **Track record:** the live alerts keep their own record (the move after 1, 5 and 20 sessions). Each alert says how the
  stock's earlier breaks went.

## Settings (`backend/config/settings.yaml`, `breakouts:`)

All thresholds above can be changed there:
- `near_atr`, `near_pct`, `setup_rvol`;
- `break_atr`, `break_rvol`, `break_rvol15`;
- `close_atr`, `min_turnover`;
- `liquid_high_rvol`, `liquid_high_turnover`;
- `fail_sessions`, `max_per_stock_day`, `intraday`.
- `bos_style` (`tjr`, `tjr_close` or `fractal`), `displacement` (0.5).

Set `enabled: false` to switch the watcher off.
