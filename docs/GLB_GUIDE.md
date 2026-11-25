# GLB guide: world stocks, their results, filings and IPOs

The GLB page follows stocks outside the CSE (NVIDIA, SK Hynix, Apple, Anthropic...). This guide covers what was added on
19 Nov 2026: earnings, report dates, filings, alerts and IPO pre-alerts.

## Two keys to set (once)

Both go in `backend/.env`; restart the app after.

| Line | What it turns on | Where to get it |
|---|---|---|
| `SEC_CONTACT=you@example.com` | US company filings (10-K, 10-Q, 8-K, insider trades), the fundamentals table, early IPO warnings for watched names, the "results are out" 8-K alert | Your own email. The SEC is free and needs no key, but asks every program to say who runs it. It is sent to sec.gov only. |
| `FINNHUB_API_KEY=...` | The IPO calendar (every big US IPO with its price range and date), older quarters' estimates, insider buy/sell totals | Free sign-up at finnhub.io/register |

Without them everything else still works: the earnings card, beat/miss and report dates come from TradingView.
**Data health** (the footer, then Details) shows each source as current, off or in error.

## Market timers (top of GLB)

One tile per major market (US, London, Frankfurt, Tokyo, Hong Kong, Shanghai, India, Korea, Australia) and the CSE, open
markets first. All times are Colombo time.

- **Open**: a big HH:MM:SS countdown to the close, ticking every second. Underneath: when it opened, how long it has been
  open, and a bar through the session.
- **Lunch** (Tokyo, Hong Kong, Shanghai): the countdown pauses, with the time trading resumes. The time left counts
  trading time only.
- **At the close**: the timer reads 00:00:00 and stops. The tile then shows when it closed and "opens Tue 20:00 · in
  17:29:12". At the next open the countdown starts again.
- **US pre-market and after hours**: shown as such, with the time to the open.
- **Today's hours timeline** (fold it away with the link at the top right): every market's trading hours across 00:00–24:00
  Colombo, with an amber "now" line. On a phone it scrolls sideways inside its own box.
- **Holidays**:
  - **US**: holidays and early closes (e.g. 13:00 New York the day after Thanksgiving) are known.
  - **CSE**: Poya days and other closures come from the CSE's own market status.
  - **Elsewhere**: a public holiday is not known ("holidays not known" on the tile), so the tile can show the market as
    open on a holiday.
- **Your device's clock**: the server sends the session times, and the page corrects for a device clock that is a little
  off.

## The GLB list

- **Next report**: the next results date (amber if within 7 days); hover for the Colombo time.
- **P/E**: TradingView's trailing P/E.
- **Last surprise**: how far the last quarter's EPS was above (+) or below (−) the analysts' estimate, with its grade.
- **Filters**:
  - **Reports this week**: stocks with results due within 7 days.
  - **Beat last quarter**: stocks whose last EPS came in more than 1% above the estimate.
- **Next IPOs** (under the filters) and the **IPOs** section further down. **Reports due** at the bottom lists the next 30
  days of results dates.

## A stock's tabs

- **EARN: Earnings**
  - **The headline**: EPS and revenue against the analysts' estimate ("+7.6% beat"), and the next report date with its
    estimates and the Colombo time.
  - **The grade**: the surprise first.
    - BEAT = more than 1% above the estimate.
    - STRONG BEAT = at least 5% above, with revenue at or above its estimate and EPS up on a year ago.
    - MISS = more than 1% below.
    - Without an estimate, the stock is graded against the same quarter a year ago, as on the CSE.
  - **Valuation**: the forward P/E against the median P/E of US companies worth over $10B in the same sector.
  - **Reaction**: the move since the last close before the results.
  - **The quarter table**: 8 quarters. "SEC ✓" means the same EPS is in the company's filing.
  - **TTM and values at several P/Es**: the same maths as the CSE card.
- **FIL: Filings & fundamentals** (US companies)
  - **Fundamentals**: revenue, profit, EPS, cash flow, cash, debt, equity, by quarter and by year, as filed with the
    SEC. Δ marks a fourth quarter worked out as the year minus the first three.
  - **Insider trades**: open-market buys and sells over 90 days.
  - **Filings**: the latest filings, with 8-K items in words ("2.02 results", "5.02 executive or director change").
  - Korean and Japanese stocks don't file with the SEC; they show TradingView's quarterly figures instead.

**Currencies**:
- A Korean or Japanese stock's quarters are in its own currency.
- TradingView gives its estimate, and the reported figure compared with it, in US dollars. The card says so.
- The analysts' price target is in US dollars, so "upside" is only shown for stocks priced in dollars.

## Alerts (inbox heading "World & IPOs")

Four rules were made for you; change them on the ALERTS page, under "World stocks (GLB) & IPOs".

| Rule | When | Default |
|---|---|---|
| World stock results | 08:05 heads-up for GLB stocks reporting in the next 24 hours; then the result (EPS and revenue vs estimate, grade), checked every 15 minutes around the expected time; for US stocks also the moment the 8-K "results" filing appears (needs SEC_CONTACT) | Inbox + Telegram |
| World stock big move | **Live:** a GLB stock is up or down 5% on the day (or in US pre-market / after hours), then again at each further 5% (10%, 15%…), with the newest headline. The next morning's recap of 4%+ closes stays in the inbox. | Inbox + Telegram |
| World stock major news | A headline about a major event for the company itself: a leadership change, a takeover or merger, a guidance change, a probe or lawsuit, a ban or sanctions, distress. One alert per company per type per day, however many outlets carry it. | Inbox + Telegram |
| IPO news | Each stage of a followed IPO (below) | Inbox + Telegram |

## Live during market hours

Every 5 minutes while a GLB stock's market is active (US: 14:30–06:30 Colombo, including pre-market and after hours;
Korea: 05:30–12:00 Colombo):
- **Quotes:** the GLB list and stock pages show TradingView's delayed quote (15 min for US stocks, 20 for Korea), with
  the pre-market and after-hours change. A **LIVE** chip marks any stock moving 5% or more.
- **Today's candle:** it is drawn on the daily chart and in the sparkline during the day, and a 4%+ move appears under
  "Last big move" the same day. The night run then replaces today's candle with the final one.
- **Headlines:** Finnhub (US stocks, within minutes) and Google News, about every 10–30 minutes per stock. They appear in
  the NEWS tab, which refreshes by itself and marks headlines from the last 3 hours as NEW.
- **Health:** Data health shows "World live quotes & news". If the quote feed fails, it says so there, and the stock
  page says "last stored close (live quote failed)" instead of showing an old price as if it were current.

The engines (CLS / LVL / SMC) still run once a night on world stocks.

## IPOs

- **Followed IPOs**:
  - every IPO raising $500M or more (`ipo.min_deal_usd` in settings)
  - any IPO by a name on your **IPO watch list**, whatever its size. The list starts as OpenAI, SpaceX, Databricks,
    Stripe, Anduril and xAI; edit it at the bottom of the IPOs section.
  - Blank-check companies (SPACs) are skipped.
- **Stages**, each announced once:
  1. filed (S-1 / F-1; often weeks ahead)
  2. price range set
  3. expected this week
  4. the day before
  5. priced
  6. first trade (the opening price against the IPO price)
- On its first trade the stock is added to GLB › New listings, so its chart, EARN and news start from day one.
- If the app first hears of an IPO several stages along, it says only the latest stage.

Dates slip and deals get pulled: everything before pricing is "expected".

## Limits

- TradingView's scanner is unofficial and can change.
- Estimates are the data provider's consensus, not the app's own.
- The SEC covers US-registered companies only.
- Finnhub's free tier is US-centred and its limits can change.
- None of this was tested for an edge, and the engines' verdicts don't use it.
