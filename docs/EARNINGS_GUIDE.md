# Earnings: the results watcher, the earnings card and the signal

This guide explains the earnings features added on 11 November 2026, after ASHO jumped the day after its
July–September 2026 results and the app had not noticed. Everything here is measurement and alerting.
None of it changes an engine's BUY / WATCH / AVOID verdict.

## 1. Why the app used to miss results

- **It only watched the 13 stocks you track.** ASHO had only just been added, and SMOT was not in the app at all.
- **It only checked for new statements once a day,** at 15:30 on weekdays. Statements often go up in the
  evening or at the weekend (ASHO's went up at 15:24, HAYC's at 17:41, DIAL's at 06:11).
- **A bug stopped new statements from being read** even in that evening run.
- **The old reader of statement PDFs got most companies wrong.** It picked the Company column instead of the
  Group one, or a 6-month figure instead of the 3-month one, or a year printed next to the EPS.

All four are fixed.

## 2. The results watcher (instant alerts)

- **Every 5 minutes, from 06:00 to 23:00, every day including weekends,** the app looks at the CSE's list of
  newly posted financial statements. It covers every listed company, not only yours.
- **When a new quarterly statement appears,** the app downloads it, reads the quarter's EPS, builds the
  earnings card (section 3) and grades it (section 4). It then alerts you, usually within a few minutes of the
  statement going up.
- **Telegram:** you get every result, as you chose. When several results arrive in the same 5 minutes, they
  come as one message, best signal first.
- **The bell (inbox)** keeps every alert.
- **Statements that can't be read** (scanned images, odd layouts) still alert you straight away: "figures need
  a check", with a link to the PDF. Open it and type the EPS in on the stock's Fundamentals tab.
- **Each statement alerts once.** A restart or the evening run never sends it again.
- **If the PC was off,** the app catches up when it starts. Alerts for statements posted while it was off say
  "caught up late". Statements older than 3 days are not alerted.
- **Results due:** at 08:05 each morning you get a list of your stocks whose results are expected within 7
  days. The expected date is the date of the same quarter last year plus a year, capped at the CSE deadline:
  45 days after the quarter ends, or 60 days for the financial year's last quarter.

**Changing what you get:** on the ALERTS page (F9), choose "New quarterly results". The "Stock" box then also
offers "Whole market" and "My lists and portfolio". You can also choose only BEAT-or-better or only STRONG BEAT
results. Your default rule is "whole market, every result". Switch it off or delete it there if Telegram gets
too busy in results season.

**The app must be running** for the watcher to work. If the PC is off, alerts arrive late, never not at all.

## 3. The earnings card (Fundamentals tab, at the top)

It follows the method in the analysts' posts you shared:

| Figure | What it is |
|---|---|
| **Quarterly EPS** | Earnings per share for each of the last four quarters. Each one says where it came from: TradingView, the statement itself, or typed in by you. |
| **TTM EPS** | The four quarters added up: one full year of earnings. |
| **Forward TTM EPS** | The TTM you would have after the next quarter if that quarter earns exactly what the latest one did (the oldest quarter drops out, the latest counts twice). An assumption, not a forecast. |
| **YoY** | The latest quarter against the same quarter last year. This is what the grade is based on. |
| **QoQ** | The latest quarter against the one just before it. |
| **P/E** | Price ÷ TTM EPS. |
| **Forward P/E** | Price ÷ forward TTM EPS. |
| **Value at a P/E** | Forward TTM × a P/E, and the increase that would mean on today's price. It lists the current P/E, the next two whole P/Es (or the next multiples of 5 above P/E 10), the sector's median P/E and the market P/E. Type in your own P/E to add a row. |

The card reproduces both analyst cards to the cent: ASHO TTM 1,061.38, forward 1,145.21, values
3,227.77 / 3,435.63 / 4,580.84; SMOT TTM 469.66, forward 506.74.

The analysts' "YoY" figure (92% for ASHO, 32% for SMOT) does not match any year-on-year calculation from the
figures, so the card shows two growth figures with plain definitions instead.

**Extras the analysts' cards don't have:**
- **Earnings yield:** TTM EPS ÷ price, shown next to the T-bill rate.
- **PEG:** P/E ÷ TTM growth.
- **Quarters growing:** how many of the last eight quarters beat the same quarter a year before.
- **Revenue growth and net margin.**
- **Dividend yield,** for stocks with recorded dividends.
- **A seasonal warning** when this quarter is usually the company's strongest. Then "next quarter = this one"
  is too rosy.
- **A 12-quarter EPS chart,** with the same quarter a year earlier drawn as an outline beside each bar.

## 4. The earnings signal

There are three parts, each with its reason written out.

**Results grade.** It is only given when the latest EPS is confirmed.

| Grade | Rule |
|---|---|
| **STRONG BEAT** | EPS up 30% or more on the same quarter last year, not down on the previous quarter, and TTM growing |
| **BEAT** | Up 10% or more |
| **IN LINE** | Within ±10% |
| **MISS** | Down 10% or more |
| **TURNAROUND** | A profit after a loss |
| **LOSS** | A loss this quarter |

**Valuation:** forward P/E against the sector's median P/E. The whole market is used when the sector has fewer
than 5 companies with a usable P/E.
- **CHEAP:** below 0.7× that median
- **FAIR:** in between
- **RICH:** above 1.3×

**Reaction:** the price change since the results, measured from the last close before the market could react.
- **NOT YET PRICED:** under +5%
- **MOVING:** +5% to +15%
- **ALREADY MOVED:** +15% or more

**Where it shows:**
- a chip in the stock header
- the earnings card
- the CN tab's scorecard (shown there but not counted)
- the Results page
- All stocks and CANDIDATES (P/E, forward P/E, EPS YoY and grade columns)
- EQS, with a "Strong results, cheap" preset

The thresholds are in `backend/config/settings.yaml` under `earnings:`.

## 5. RESULTS page (type `RES`)

Every quarterly statement posted in the last 3–60 days, across the whole market, with:
- EPS, YoY, QoQ, P/E and forward P/E
- the signal
- the price move since the statement
- a link to the PDF

Filter by grade, by "my lists", or by "not yet priced". On the right is the list of companies whose results are
due soon. Click a row for the full earnings card.

## 6. Does the signal work? (Quant Lab › Earnings signal)

The study graded every result since 2019 with the same rules, using only the quarters known at the time: 6,742
results from 256 companies. It then measured the stock against the ASPI from the first open you could have
bought at.

**What it found (11 November 2026):**
- **Over 1–20 sessions there is no edge after costs.** Fees and slippage of 2.64% a round trip eat the small
  moves.
- **Over 60 sessions (about 3 months) there is an edge:**
  - STRONG BEAT results beat the ASPI by **+6.9%** on average (+4.2% after costs, t 5.5, both halves of the
    period positive). For liquid stocks only, it was +6.2%.
  - **STRONG BEAT · CHEAP · not yet moved:** +7.3% (+4.6% after costs). For liquid stocks only, +5.1%.
  - **MISS and IN LINE results lagged the ASPI,** clearly so among liquid stocks.
- **Careful:** every graded result together also beat the ASPI by +2.4% over 60 sessions. That is partly
  because companies that delisted are missing from the data. So judge STRONG BEAT by how far it is above +2.4%:
  about +4.5 points, not +6.9.
- **Other caveats:**
  - TradingView's EPS history includes later corrections, which is slight hindsight.
  - Dividends are not added back.
  - Opens in thinly traded stocks may not have been tradable in size.

This is the first rule since the factor study that held up on CSE data. The engines' BUY rules are unchanged.
Whether to let STRONG BEAT feed the CANDIDATES ranking or a BUY confluence is your decision.

## 7. Where the figures come from

- **TradingView** supplies up to 8 years of quarterly EPS for about 277 of the 295 listed securities, refreshed
  daily. It includes later corrections; for example SMOT's December 2025 erratum shows as 89.43, not 101.23.
- **The statement itself** is read the moment it is posted, because TradingView lags 1–3 days. The reader
  looks for the column whose year-earlier figure matches the company's known history, so it knows which column
  is the Group's 3-month figure instead of guessing. On a test of 90 real statements, every figure it marked as
  confirmed was right. Figures it couldn't confirm are shown as "unconfirmed" and never graded.
- **When TradingView later disagrees** with a statement figure by more than 2%, TradingView's figure is used and
  the difference is noted on the card.
- **Prices** are TradingView's daily history for every listed stock, adjusted for splits, bonus and rights
  issues, kept current by the CSE's daily trade summary.

## 8. Key ratios on the Fundamentals tab (how each one is worked out)

These were corrected on 12 November 2026. Before that, many of them came from a PDF reader that skipped the newest
statements and sometimes treated a full-year figure as one quarter, so they could be months old or plainly wrong
(ASHO showed a P/E of 0.9 and a P/BV built on the March book value).

| Tile | Where it comes from now |
|---|---|
| **Price** | The live price while the market is open (it says "live"), otherwise the last close |
| **P/E and EPS (TTM)** | The last four checked quarters of EPS added up, the same figures as the earnings card. The tile says which quarter they run to |
| **P/BV and NAV / share** | The newest net assets per share: the figure printed in the latest statement (read the minute it is posted), otherwise TradingView's. The tile says the date and the source. Price ÷ that NAV is the P/BV |
| **ROE** | TTM EPS ÷ net assets per share |
| **Net margin** | Last four quarters' profit ÷ revenue |
| **Profit growth** | EPS of the last four quarters against the four before |
| **Dividend yield** | Cash dividends with an ex-date in the last 12 months (from the CSE announcements) ÷ price |
| **Debt / equity, current ratio, CFO / profit** | From TradingView (the statements never gave them), labelled with the quarter. Shown for information; they do not change any score |
| **Interest cover** | Still from the statement rows. It shows "–" when those rows are more than two quarters older than the newest checked quarter |
| **P/E vs market, P/BV vs market** | The live CSE market P/E and P/BV (with their date). The values in `settings.yaml` are only a fallback |
| **Market cap, 52-week range, shares, beta, YTD turnover** | The company details are refreshed every evening and at start-up if they are over a day old. Market cap is price × shares, and the 52-week range widens if today's price goes outside it |

**When a figure can't be worked out the tile shows "–" and says why**, for example after a share issue (a bonus, split
or rights issue) that came after the statement, because the price is then on a different share count from the book value.

The quarterly revenue and profit chart now uses every company's full quarterly history, so it is right for stocks whose
statements the old reader could not handle.

**Engine scores:** the Fundamental score and the engines' valuation inputs use these corrected figures, so the scores of
stocks that had bad inputs moved. BUY / WATCH / AVOID rules are unchanged.
