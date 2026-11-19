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

Three rules were made for you; change them on the ALERTS page, under "World stocks (GLB) & IPOs".

| Rule | When | Default |
|---|---|---|
| World stock results | 08:05 heads-up for GLB stocks reporting in the next 24 hours; then the result (EPS and revenue vs estimate, grade), checked every 15 minutes around the expected time; for US stocks also the moment the 8-K "results" filing appears (needs SEC_CONTACT) | Inbox + Telegram |
| World stock big move | A GLB stock moved 4% or more in a session, with the first headline around it | Inbox only |
| IPO news | Each stage of a followed IPO (below) | Inbox + Telegram |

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
