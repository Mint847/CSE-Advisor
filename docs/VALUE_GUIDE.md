# Intrinsic value and cash flows on the Fundamentals tab

This guide covers the two cards added to the Fundamentals (DES) tab on 29 November 2026, Intrinsic value and Cash flows,
and the Quant Lab tab that tests them. They are **display only**: neither one changes the fundamental score, the CN
scorecard total or any engine's BUY / HOLD. That will only happen if a study shows they help and you decide to use them.

## 1. What was there before

- **No intrinsic value.** There was only a "value range": EPS × P/E 8 / 11 / 14, blended with NAV × 0.5 / 0.75 / 1.0.
  That range is still on the tab, now called the **multiples range**, as a quick rule of thumb.
- **No cash flow statement.** The only cash flow figure was TradingView's "CFO / profit" ratio. Investing cash flow,
  financing cash flow, free cash flow and capex appeared nowhere.

## 2. Where the cash flows come from

| Source | What it gives | When |
|---|---|---|
| TradingView (one request for the whole market) | Latest quarter, latest year and last 12 months of operating, investing and financing cash flow, plus capex, for about 274 companies. Up to 32 quarters and **20 years** of free cash flow, revenue, profit, EPS, EBITDA, debt and dividend per share. | Each evening, with the earnings refresh |
| The statement's own cash flow page | The Group column, year to date as printed, and the same period a year earlier | The minute each interim statement is posted (results watcher); each night for older statements (80 a night, tracked stocks first); straight away for a stock you add |

**How a statement is read:**
- **Finding the page:** the reader looks for "Net cash … operating / investing / financing activities" and the "net
  increase / (decrease) in cash" line that closes the statement.
- **Units:** Rs '000, Rs millions or full rupees.
- **Columns:** the Group column is taken before the Company or Bank column.
- **Last year's figures printed before the label** (Hayleys, Dipped Products) are skipped.
- **Turning year-to-date into quarters:** cash flow statements are cumulative, so a quarter is this year to date minus
  the last one.

**Checks:**
- **Adds up:** operating + investing + financing must equal the printed change in cash. When it does, the figure is
  marked *checked*. This held on 60 of the 70 statements read in testing; the rest were scanned images or had odd
  layouts.
- **Against TradingView:** JKH's quarter and full year matched TradingView exactly.
- **Restatements:** for other companies the two often differ, because a later statement reprints earlier figures.
  Hayleys reprinted its March 2026 operating cash flow as −17.1 bn, against −10.5 bn in its March interim. The printed
  figure is used, and TradingView's is shown beside it.

### Periods, restatements and bank figures (added 2 December 2026)

A user compared PABC's card (the last 12 months: operating −6.52 bn) with its 9-month statement (−2.54 bn) and thought
the app was wrong. The figure was right, but the card didn't say clearly which period it showed or how it was worked
out. Now:

- **A period selector**, defaulting to the last 12 months. Each period shows its exact dates and how it was worked out.

  | Period | What it is | Use it for |
  |---|---|---|
  | Last 12 months | this year to date + the last full year − the same months a year earlier, all from the statements; e.g. 9 months to Sep 2026 + the year to Dec 2025 − 9 months to Sep 2025 | judging the business now; the ratios, the industry comparison and the warnings use it |
  | As printed | the newest statement's year-to-date figures exactly as in the PDF, with a link to the PDF | checking against the PDF; its length changes each quarter (3, 6, 9, 12 months) |
  | Latest quarter | this year to date less the last one, with the same quarter a year earlier | spotting change; one quarter swings with when payments land |
  | Last full year | the year-end statement's figures | the long view |

- **Restatements:**
  - When a later statement reprints an earlier period differently, the newer figure is used, and the first-printed one
    is shown as "restated".
  - PABC's Sep 2026 statement restates 9M Sep 2025 operating cash flow as 5,957.8 mn (first printed 5,969.6 mn), so its
    last 12 months is −6.508 bn, not −6.520 bn.
  - An older statement read later never overwrites a newer one's figure.
- **The trend:**
  - each quarter's three flows (up to 12 quarters);
  - operating cash flow over a rolling 12 months, on its own chart;
  - each quarter against the same quarter a year earlier;
  - the last 5 financial years side by side.
- **Statement against TradingView:** shown where they differ by more than 5%, and highlighted beyond 25%. The statement's
  figure is always the one used.
- **Banks and finance companies:**
  - Customer loans and deposits are read from each statement's balance sheet (TradingView has none for CSE banks).
  - Each column is stored under its own date: the quarter-end, and the last financial year-end.
  - Finance companies' leases and hire purchase count as lending.
  - The card shows loan growth against deposit growth (12 months, since the year-end, the last quarter), loans per
    rupee of deposits, new borrowing raised, dividends paid and cash at the period end.
  - Checked on PABC, SAMP, HNB, NDB, LOFC, CDB, PLC and CFIN.
- **More history for your stocks:**
  - Your stocks get 12 quarters and 5 year-ends of statements; other companies get 6 and 3.
  - Statements read before 2 December are read once more, for restated figures, loans, deposits and borrowing. That is
    your stocks and every lender, newest statements first, within the nightly limit of 80.
- **Bugs fixed on the way:**
  - "in thousands" never matched as a unit, because of stray control characters in the reader.
  - Statements printed in full rupees on a page that says Rs '000 elsewhere (LOLC Finance) read 1,000 times too big.
    Both readers now check the size.

## 3. How the cash flows are read

Each flow gets one of these verdicts: **positive / negative / normal here / watch / not meaningful**. It also gets a
sentence for this kind of business. The profile comes from the company's TradingView industry, except for the
conglomerates TradingView files under one of their businesses: JKH ("Food Retail"), CARS, SPEN, HHL, SUN, BUKI, MELS,
HAYL and others are read as holding companies. You can add to that list in `settings.yaml` under
`cashflow.profile_overrides`.

| Profile | Industries | How the three flows are read |
|---|---|---|
| Bank / finance company | banks, leasing, brokers | Operating cash moves with deposits and loans, so its sign is *not meaningful*. These are valued on book value instead. |
| Insurer | life, general | Operating cash positive from premiums is normal. Negative investing is the float being invested. |
| Holding / investment company | conglomerates, investment trusts | Investing follows the portfolio. Judged over several years. |
| Property developer | real estate | Negative operating cash while building is normal. |
| Capital-heavy business | hotels, power, telecoms, plantations, manufacturing | Heavy investment is normal. Free cash flow is judged over five years. |
| Trading / consumer / services | everything else | Operating cash should track profit. A negative figure is a red flag. |

**Also on the card:**
- **The life-cycle stage**, from the three signs (Dickinson 2011):
  - mature (+ − −);
  - growth (+ − +);
  - early stage (− − +);
  - decline (− + ±);
  - shake-out (anything else).
- **Ratios:**
  - operating cash ÷ profit;
  - free cash flow yield;
  - capex ÷ operating cash;
  - dividends covered by free cash flow;
  - 5-year free cash flow;
- **The same ratios against the industry's median.**
- **Flags**, for example "dividends paid above free cash flow while borrowing".
- **A 10-year bar chart.**
- **A table of every period, showing where each figure came from.**

The fundamental score card shows a greyed **"Cash flow (shown, not scored yet)"** row. The CN scorecard has a
**Cash flow** row at weight 0.

## 4. The intrinsic value

**Discount rate.** Every input is shown on the card with its date and source:

- **Risk-free:** the LKR 7-year government benchmark yield. No 10-year yield is quoted in the market reports the app
  reads.
- **Beta:** the CSE's published beta against the ASPI, else TradingView's 5-year beta. It is Blume-adjusted
  (0.67 b + 0.33) and held to 0.5-1.8.
- **Equity risk premium:** 6% (in settings, and editable on the card).
- **Cost of equity:** Ke = Rf + beta × ERP.
- **WACC:** uses the company's own interest rate on debt and 30% tax.

**Models, by profile:**

| Profile | Main model | Cross-checks |
|---|---|---|
| Ordinary companies | **DCF on free cash flow to the firm** (60%) | Earnings power value (20%); dividend model for steady payers, else excess return (20%) |
| Banks, finance companies, insurers | **Excess return / residual income** (70%) | Dividend model (30%) |
| Holding companies | **Net assets per share** (60%) | Excess return on those net assets (40%) |

**The DCF:**
- **Base:** the 5-year average free cash flow plus interest after tax. Averaging smooths lumpy investment.
- **Growth for years 1-5:** the median of:
  - revenue growth and profit growth over 5 and 10 years, each with 3-year averages at both ends, so one boom or slump
    year doesn't set the rate;
  - ROE × retained profit.

  The result is held to −5% … 15%.
- **After year 5:** growth fades in a straight line to 5% by year 10. That terminal rate is always at least 1 point
  below Rf.
- **Equity:** enterprise value less net debt.

**Excess return:** book value, plus the present value of (ROE − Ke) × book value, with ROE fading to Ke over 10 years.

**Dividend model:** built on earnings. It uses today's payout for 5 years, then the mature payout 1 − g/Ke. This avoids
undervaluing a bank that keeps most of its profit.

**What the card shows:**
- **The value range:** bear / base / bull (slower or faster growth, dearer or cheaper money).
- **Margin of safety.**
- **What the price assumes:** the growth rate, or the ROE, that today's price implies.
- **A sensitivity grid** of cost of equity × terminal growth.
- **What-if inputs:** ERP, growth, terminal growth and beta. Nothing you type there is saved.
- **Graham reference lines.**
- **A grade:**
  - **A:** good inputs;
  - **B:** fair inputs;
  - **C:** rough. This includes any case where the blended models disagree by more than three times.

## 5. Does it work? (Quant Lab › Value & cash flow)

**How the test works:**
- Each 30 June since 2013, every company that is not a bank or insurer is valued.
- Only figures that were out by then are used (year end + 150 days).
- Shares at the time are worked out as that year's profit ÷ EPS.
- Companies are then ranked into fifths, and each fifth's return against the ASPI over the next 12 months is measured.
- 2023-25 is the held-out test.

**First run (29 Nov 2026, on a copy of the database: 209 companies, 1,828 company-years):**

| Figure | Top minus bottom fifth, per year | t | Held-out 2023-25 |
|---|---|---|---|
| Margin of safety (DCF) | −3.2 pp | −0.55 | −13.4 pp |
| Free cash flow yield | −2.8 pp | −0.42 | +13.4 pp |
| Cash conversion | −1.4 pp | −0.27 | +7.5 pp |
| Free cash flow positive | −0.4 pp | −0.11 | +4.3 pp |

None of the four is a reliable edge. In the 2023-25 held-out years, three of the four signs flip against the earlier
years. So the value is a way to understand a company, not a timing signal. The card says so under the value. The study
re-runs every Saturday.

## 6. Settings (`backend/config/settings.yaml`)

- `intrinsic.erp_pct`, `terminal_g_pct`, `g1_min_pct`, `g1_max_pct`, `years`, `explicit_years`: the DCF's inputs and
  limits.
- `intrinsic.scenario`: the steps between the bear, base and bull values.
- `intrinsic.weights`: how much each model counts, by profile.
- `intrinsic.nightly_reads`: how many statements' cash flow pages are read each night.
- `cashflow.profile_overrides`: read a company with a different profile, e.g. `{"ABC.N0000": holding}`.
