# A plain-English guide to the quant features

This guide explains every quant feature in CSE Advisor and every number those pages show. You don't need any maths or finance background. Where a word is new, it is explained the first time it appears, and there is a quick-reference list of every metric near the end.

## The big picture

"Quant" just means "using numbers and history to measure things". The quant features do **not** tell you what to buy or sell, and they never change what the three engines (Classic, Levels, SMC) say. They do three jobs:

1. **Measure** how risky and how rewarding a stock or your portfolio has been.
2. **Test** an idea on past prices to see what it would have done.
3. **Look for** stocks that fit a description you choose.

Everything is computed from the prices the app has stored. The maths comes from Goldman Sachs' open-source toolkit, **gs-quant** (only its offline parts, because the rest needs Goldman's private data service). The app also checks its own work against gs-quant, so the numbers match what that toolkit would give.

### Rules that apply everywhere

These choices make the numbers fit the Colombo market instead of a textbook:

- **Prices are adjusted** for rights issues, bonus issues and share splits, so a split doesn't look like a crash.
- **Total return** (the default) adds dividends back on the day a stock goes ex-dividend. A "price only" switch is there if you want to leave them out.
- **A year has about 239 trading days** on the CSE, not the 252 used in US textbooks. Yearly figures use 239.
- **The risk-free rate** is the Central Bank's 3-month Treasury bill rate, read from their website. It is what "safe" money earns, and it is the yardstick for "was the extra risk worth it?"
- **Thinly traded stocks** (no trade on more than 20% of days) are flagged. Their price often doesn't change, which makes them look calmer than they are. Weekly figures are shown for them because they are fairer.
- **Too little history** shows "not enough history" instead of a misleading number.
- **The past is not a forecast.** Every page says so, and so does this guide.

---

## 1. The QNT tab (on every stock page)

Open any stock and choose **QNT** (or type `JKH QNT`). It shows how that stock behaved over 1, 3 or 5 years or all history, against a benchmark you choose (the ASPI, its sector, or the S&P 500). A short "in plain words" summary sits at the top, and each figure has an ⓘ button with its explanation.

Right under the summary is a **comparison chart**: the stock and the benchmark drawn as two lines on the same scale. Both start at zero on the first day they both have a price, so a line at +100% means it doubled. Hover the chart to read both values for any date. Where the lines pull apart, the stock did something the market did not. The stock line includes dividends when "Total return" is selected, while the benchmark line is its price only, so a dividend payer gets a small, honest head start. Switch to "Price only" for a like-for-like picture.

### Return: how much it made

- **Total return**: how much the value changed over the whole window, dividends included. +50% means 100 became 150. It says nothing about the bumpy ride on the way.
- **Return a year** (CAGR): the steady yearly growth that would give the same result. A smoother way to compare windows of different lengths. If it is below the T-bill rate, you'd have done better in safe Treasury bills.
- **Return above T-bills**: return a year minus what T-bills paid. Positive means the stock beat safe money.
- **Up months**: the share of calendar months that ended higher. Above 50% means more winning months than losing ones.
- **Best month / worst month**: the single best and worst calendar month. They show how big a good or bad month can get.

### Risk: how bumpy the ride was

- **Volatility**: how much the price typically swings, as a yearly percentage. 20% means a normal year lands within about ±20% of where it started (roughly two years in three). The ASPI is usually 10–20%. Higher means a wilder ride.
- **Recent volatility**: the same idea, but recent days count more, so it shows whether the stock has become jumpier or calmer lately.
- **Worst fall (max drawdown)**: the biggest drop from a high to a later low. -30% means someone who bought at the very top lost 30% before things recovered. It also shows when it happened and whether the stock has recovered.
- **Below its high now**: how far today's price is under the highest price in the window. 0% means it is at its high.
- **Recovery**: how many trading days it took to climb back after the worst fall ("not yet" if it hasn't).
- **Bad-day loss (VaR 95%)**: on 1 day in 20 the stock fell at least this much. -3% means a 3% drop or worse happens about once a month. A rough guide, since a real crisis can be worse than anything in the window.
- **Average of the worst days (CVaR)**: the average loss on those worst 1-in-20 days. It is always worse than the bad-day loss and shows what a bad day typically looks like.
- **Downside deviation**: volatility counting only the days that did worse than T-bills, the "bad" part of volatility.
- **Semi-variance**: another measure of how big the below-average days are.
- **Skew**: whether big moves tend to be up (positive) or down (negative). Negative skew means occasional sharp falls with many small gains.
- **Fat tails (kurtosis)**: how often extreme days happen compared with the usual bell-curve picture. Above 3 means extreme days are more common than they "should" be, so risk figures like the bad-day loss may understate the danger.

### Return for the risk: was it worth it?

- **Sharpe ratio**: extra return over T-bills divided by volatility. It asks "how much did each unit of risk pay?" Below 0 is worse than T-bills, 0–0.5 weak, 0.5–1 decent, above 1 strong (rare over long periods).
- **Sortino ratio**: like Sharpe, but it only counts bad swings as risk. Much higher than Sharpe means most of the swinging was upward.
- **Calmar ratio**: return a year divided by the worst fall. Above 1 means a year's gain more than made up the worst fall.

### Against the benchmark: how it relates to the market

- **Beta**: how much the stock moves for every 1% move in the benchmark. 1 moves with the market, 1.5 moves about 1.5% for every 1%, 0.5 moves half as much. A "weekly beta" is shown too, which is more reliable for stocks that don't trade every day.
- **Correlation**: how closely the daily moves follow the benchmark, from -1 (opposite) through 0 (unrelated) to +1 (in lockstep).
- **R²**: the share of the stock's day-to-day swings explained by the benchmark. 0.6 means 60% came with the market and 40% were the stock's own story.
- **Alpha (Jensen)**: yearly return above what its beta alone would have earned. Positive means it did better than its market risk explains. Short windows produce big alphas by pure chance, so be careful.
- **Tracking error**: how far the stock typically strays from the benchmark in a year.
- **Information ratio**: the return above the benchmark divided by the tracking error. Positive means it beat the benchmark for the extra wandering. 0.5 or more is good, and rare.
- **Treynor ratio**: extra return over T-bills per unit of market risk (beta). Shown only when the stock actually follows the market; for a stock that barely does, the number would be meaningless, so it is hidden.
- **M² (Modigliani)**: the return the stock would have had if it had been exactly as volatile as the benchmark. It puts risk-adjusted performance in plain percent so you can compare it directly with the benchmark's return.
- **Up capture / down capture**: in the benchmark's up months, how much of the gain the stock caught; in its down months, how much of the loss. 120% up capture means it rose 1.2 times as much. Under 100% down capture means it fell less than the market.
- **Up-market and down-market versions** of alpha, information ratio and tracking error show how it behaves when the market rises and when it falls separately.

### Habits and today

- **Up days**: the share of days that closed higher (unchanged days count as not up, which is common on the CSE).
- **Longest up run / down run**: the most days in a row it rose or fell.
- **Price vs its 1-year average (z-score)**: how many "typical swings" today's price sits above (+) or below (−) its average over the last year. +2 or more is unusually high for it, −2 or less unusually low. This is not a buy or sell signal; a trending stock can stay far from its average for a long time.
- **Today's move, ranked**: where today's change ranks among the past year of daily moves (95 means only 5% of days rose more).

### Charts on the tab

- **Below its previous high (drawdown)**: the "underwater" picture of every fall and recovery.
- **Volatility, rolling 3 months**: how its jumpiness changed over time.
- **Beta and correlation, rolling 6 months**: how its link to the benchmark drifted over time.
- **Price vs its 1-year average (z-score)** over time.
- **Daily-move histogram**: how big its daily moves were, with the bad-day line marked.
- **Monthly returns table** and **average by calendar month**: month-by-month history, plus a check on whether any month is reliably good. With only a few years of data, a "best month" is mostly chance. Look for many years and a large t-value before trusting one.
- **Price and its long-run trend**: the price with the yearly seasonal pattern removed, to show the underlying direction.

### What moves it (factor regression)

This splits the stock's daily moves into parts explained by three things: the ASPI, the rupee (USD/LKR) and Wall Street the evening before. Each gets a **coefficient** (the stock's typical move for a 1% move in that factor) and a **t-value**. A t-value above 2 (or below −2) means the link is probably real rather than chance; smaller means treat it as noise. The **R²** at the bottom says how much of the stock's movement all three together explain. A leftover "alpha" is what the factors don't explain.

World stocks (on the GLB page) get the same tab, measured against the S&P 500 or Nasdaq-100.

---

## 2. Portfolio risk and performance (PORT page)

Scroll down the Positions page to see these sections. They use the positions you recorded.

### Performance vs the ASPI

- **Your return (time-weighted)**: a line showing how your holdings grew day by day, with the money you added or withdrew taken out. Putting in more money isn't a "gain", and this line is built so it doesn't count as one. Fees and estimated dividends are included. Compare it with the ASPI line: above it means your picks beat the market over the same days.
- The same set of figures as the QNT tab (return, volatility, Sharpe, worst fall, beta and so on) is worked out for your portfolio.
- **Profit after fees** in rupees, and your **monthly returns**.
- A note appears for positions bought before November 2025, since the app only began storing the exact traded prices then; those start from the price you paid.

### Risk of what you hold now

Based on the last year of daily prices:

- **Volatility of your holdings**: how much the whole group would typically swing in a year. It is usually lower than the average of the stocks' own volatility, because they partly cancel each other out.
- **Beta of your holdings**: how much the group moves per 1% move in the ASPI.
- **Bad-day loss in rupees (VaR 95%)**: each of the past year's daily moves applied to today's holdings; on 1 day in 20 the loss was at least this much.
- **Average of the worst days (CVaR)** in rupees.
- **Diversification ratio**: the stocks' volatilities averaged by weight, divided by the group's volatility. 1.0 means no diversification (they all move together); above 1.5 is well spread. The CSE moves together a lot, so don't expect high numbers.
- **Share of the risk**: how much of your total swing comes from each stock (adds to 100%). A stock with a bigger share of the risk than of the money is the one driving your ups and downs.
- **Correlation table**: how closely each pair of your holdings moves together. Near 1 means holding both adds little protection.
- **Stress tests**: your current holdings put through the ASPI's worst past falls (over 1 week, 1 month and 3 months). Two answers are shown: what your stocks actually did then, and what their beta suggests. When they differ a lot, your stocks behaved differently in that crisis than their usual pattern.

### What if you'd held your lists

For each of your watchlists, equal amounts in every stock, rebalanced to equal each month, after CSE fees, compared with buying once and holding, and with the ASPI. It also shows how much the result would have changed if the monthly rebalancing had happened on a different day, which can be a lot when a basket includes very jumpy stocks.

---

## 3. Quant Lab (QLAB)

Open it with `QLAB <GO>` or the Quant Lab menu item. It has five tabs.

### 3.1 Strategy backtest

A **backtest** replays a trading rule on past prices to see what it would have done. You don't need to write code: you pick things from lists.

**How to use it**

1. Choose the **stocks** (up to 15, from the ones the app has at least a year of prices for).
2. Say **when to buy**: one or more conditions joined by ALL, ANY or NOT. Examples: price above its 50-day average, a new 55-day high, an uptrend, price far below its recent average (a "dip"), the 50-day average crossing above the 200-day ("golden cross"), a stock among your strongest, beating the ASPI, or a few days before a recorded dividend date.
3. Say **when to sell**: after a number of days, a stop loss, a trailing stop, a profit target, or another condition.
4. Set the starting money, how many positions at once, the period, the return basis and slippage.
5. Press **Run the test**. It runs in the background with a progress bar.

There are six starting ideas: buy every month (the simplest control), the trend-near-high-strong rule from the app's 14-year study, buy dips in an uptrend, breakouts with a trailing stop, golden cross, and the dividend run-up. You can save your own strategies.

**How the test stays honest**

- A rule only looks at **past** prices. A test cuts the future away to prove it.
- Rules look at the close; the order is filled at the **next open the stock actually traded**. A stock that didn't trade that day can't be bought.
- **Costs are real**: the CSE's fees (about 1.12% each way) plus a **slippage** allowance (0.2% by default). Slippage is for not getting the exact opening price because of the gap between buyers and sellers.
- **Idle cash earns the T-bill rate.**
- The same decisions are run through gs-quant's own trading engine as a double check, and the page shows a tick when both agree.

**What you get**

- A **bottom line** first: did it beat simply buying and holding the same stocks?
- A plain-English reading, a chart against buy-and-hold, the ASPI and cash, and a comparison table.
- **Trading statistics**:
  - **Winning trades**: the share of closed trades that made money after costs. Trend-following often wins only 30–40% of the time but wins big.
  - **Profit factor**: total rupees won divided by total rupees lost. Above 1 it made money; 3 or more over few trades is usually luck.
  - **Time invested**: the share of days it held stocks (the rest was cash).
  - **Turnover a year**: how many times the account was bought and sold. Each side costs about 1.3%, so high turnover eats the profit.
  - Fees, slippage and interest on idle cash in rupees.
- **Did it work in both halves?** The period is split in two and re-run from scratch. A rule that only worked in one half may owe its result to one lucky stretch.
- **The reshuffle test ("is it luck?")**: each stock's days are put in random order (same volatility, gaps and overall rise, but no trends or dips) and your rule is run again about 100 times. If your real result beats nearly all of them, the rule used patterns that were really in the prices. If it sits in the middle, luck can explain it. This is a check on timing skill, not on whether the stocks were a good pick.
- **Every trade**, with why it ended, which you can export.

**Honest warnings the page repeats**

- The stocks are ones you track today, chosen with hindsight, and the stocks that fell and disappeared are missing (**survivorship**). Real-time results would have been worse.
- Trying many rules on the same history will eventually find one that looks good by chance.
- A past result is not a forecast.

### 3.2 Event studies

The question: *does a price tend to move around a certain kind of event?*

- **Company events**: a dividend announcement, ex-dividend date, results published, director dealing, rights issue, and so on, for one stock or all of yours.
- **World shocks**: for example "the S&P 500 fell 2% in a day", or Brent oil, gold, the Nifty, USD/LKR or a world stock moving by a size you choose. The result shows what the ASPI (or one of your stocks) did afterwards. Markets that close after Colombo (US, Europe, India, oil, gold) act on the **next** CSE session; ones that close before it (Korea, Japan, Hong Kong) and the rupee act on the **same** session.

You get a chart of the average move from 5 sessions before to 20 after, with a shaded "could be chance" band, and a table over the first 1, 2, 5, 10 and 20 sessions. By default the ASPI's own move is taken out ("beyond the ASPI"), so you see what was special about the stock.

- **Average / Middle case**: the mean and the median of the moves.
- **Up in**: how often the move was positive.
- **t**: the average divided by its uncertainty. Around 2 or more (in size) is the usual bar for "probably not chance". With fewer than 8 separate dates, the page says it is too few to conclude anything.
- Events less than 20 sessions after another in the same stock are left out, and events on the same day are averaged first, so one big market day isn't counted many times.

It shows what tended to happen, not why, and not what will happen.

### 3.3 Correlations

Pick up to 12 things (stocks, the ASPI, sector indices, world stocks, oil, gold, the rupee) and see a **matrix** of how closely each pair moves together. A blue cell means they move together, magenta against each other, and the number is always written. Faded cells could be chance. Click a cell to see a **rolling chart** of that pair's correlation over time; a link that moves around a lot is unreliable. Choose **daily** or **weekly** moves; weekly is fairer for stocks that often don't trade (marked with *). A list of the strongest links is shown alongside.

### 3.4 Baskets

Build your own index from your stocks. Choose **weights**: equal, "steadier stocks count more" (each stock's share is smaller the jumpier it has been), or your own percentages. Choose how often it **rebalances** (monthly, weekly or never), and the period. Fees are charged on the first purchase and on every rebalance, and dividends are included. The result is compared with the ASPI and with "bought once and held". For a monthly basket, the page also shows how much the answer changes with the day of the month you rebalance.

### 3.5 gs-quant & glossary

Lists every part of gs-quant and what became of it: **used**, **re-created** (the method needed Goldman's data, so the same maths runs on ours), **not possible** (only runs on Goldman's servers), **not applicable**, or **plumbing**. It also holds a searchable glossary of every figure above.

---

## 4. ASPI risk panel (MKT page)

A short health check of the whole market:

- **Volatility, 63 sessions** (about 3 months), next to its typical value.
- **Market mood**: how today's volatility ranks against all past readings. Calm (lower than about a third of the past), normal, or stormy (higher than about 80%).
- **Below its high**: how far the ASPI is under its previous peak, and the worst fall in the last year.
- **Follows Wall Street**: the correlation between the ASPI and the S&P 500 of the evening before, over the last 120 sessions, compared with its long-run level. Near 0 means the CSE is following its own news.
- Three charts: rolling volatility, drawdown and rolling correlation.

---

## 5. Quant columns in tables

The **CANDIDATES** and **All stocks** pages have four extra sortable columns computed over the last year: **1Y vol** (volatility), **Sharpe**, **Beta** and **Worst fall**. They use exactly the same maths as the QNT tab. Tracked stocks have them straight away; the other liquid stocks get them after the next evening candidate run. A dash means the figure isn't available for that stock.

---

## 6. EQS: your own screener

Open it with `EQS <GO>` (or `G` then `X`). Since December 2026 it is the **Custom screen** tab of the one Screener page (`SCR`, F5), next to the Candidates ranking; the menu has it under **Equity**. A **screen** is a list of conditions a stock must meet; EQS checks every listed stock and shows who passes. Build conditions from three groups of facts:

- **Today's market and size**: price, change today, turnover, volume, market cap, sector, industry, name.
- **Trend and strength** (liquid stocks): returns over 1, 3 and 6 months, return versus the ASPI, strength rank (where its 6-month return ranks among the liquid stocks), distance from the 52-week high, how stretched it is above its 20-day average, uptrend yes/no, above its 50-day average, and whether it meets the app's candidate rule.
- **One-year risk** (liquid and tracked stocks): volatility, Sharpe, beta, worst fall.
- **Mine**: on one of your lists or held.

Five presets get you started (meets the candidate rule, steady and strong, uptrend close to the high, big movers on real volume, defensive low beta). You can sort, save your own screens, and export the result. A stock with no value for something you filter on is left out and counted, with the reason, so you aren't misled about how many stocks were really checked. A screen is a list to look at, not a signal.

---

## 7. Related tools added with them

- **Price-spike check** (Settings → Data health): flags a day when a stock's closing price was far above or below *both* its neighbours, which usually means a bad data point. Genuine jumps that stay are not flagged. A bad tick would quietly distort every risk figure above.
- **Calendar countdown**: each upcoming event shows roughly how many trading days away it is. It counts weekdays, so it can be a day or two high because future holidays aren't known.
- **Positions**: edit a position, sell part of it, see the CSE fee breakdown (brokerage, CSE fee, SEC fee, CDS fee and share transaction levy) before you confirm, and a heads-up if a split or bonus issue happened after you bought. **Export CSV** buttons save tables as spreadsheet files.

---

## Quick reference: every metric in one line

| Metric | What it is |
|---|---|
| Total return | How much the value changed over the whole window, dividends included |
| Return a year (CAGR) | The steady yearly growth that gives the same result |
| Return above T-bills | Return a year minus what safe Treasury bills paid |
| Volatility | How much the price typically swings in a year |
| Recent volatility | Volatility with recent days counting more |
| Max drawdown (worst fall) | Biggest drop from a high to a later low |
| Below its high now | How far today's value is under its highest value |
| Recovery | Days taken to get back to the previous high after the worst fall |
| VaR 95% (bad-day loss) | The loss that was equalled or beaten on 1 day in 20 |
| CVaR (average of worst days) | The average loss on those worst 1-in-20 days |
| Downside deviation | Volatility counting only the bad days |
| Semi-variance | Spread of the below-average days |
| Skew | Whether big moves lean up (+) or down (−) |
| Kurtosis (fat tails) | How often extreme days happen versus a bell curve |
| Sharpe ratio | Extra return over T-bills per unit of volatility |
| Sortino ratio | Like Sharpe, counting only bad swings as risk |
| Calmar ratio | Return a year divided by the worst fall |
| Beta | Move per 1% move of the benchmark |
| Correlation | How closely two things move together (−1 to +1) |
| R² | Share of its swings explained by the benchmark |
| Alpha (Jensen) | Return beyond what its beta explains |
| Tracking error | How far it strays from the benchmark in a year |
| Information ratio | Return above the benchmark per unit of tracking error |
| Treynor ratio | Extra return over T-bills per unit of beta |
| M² (Modigliani) | The return it would have had at the benchmark's volatility |
| Up / down capture | Share of the benchmark's gains / losses it caught |
| z-score | How many typical swings today's price is from its 1-year average |
| Time-weighted return | Growth of your holdings with deposits and withdrawals removed |
| Diversification ratio | Weighted average volatility ÷ the group's volatility |
| Share of the risk | How much of your portfolio's swing each stock supplies |
| Stress test | Your holdings replayed through the ASPI's worst past falls |
| Winning trades | Share of closed trades that made money after costs |
| Profit factor | Total won ÷ total lost on trades |
| Time invested | Share of days spent holding stocks |
| Turnover a year | Rupees bought plus sold ÷ account size |
| Slippage | Allowance for not getting the exact opening price |
| Reshuffle test | Re-running your rule on randomly reordered days to test for luck |
| t-value | Average ÷ its uncertainty; about 2+ in size means probably not chance |
| Factor regression | Splitting a stock's moves into ASPI, rupee and Wall Street parts |
| Market mood | Today's volatility ranked against all past readings |

## Limits to keep in mind

1. History describes the past. A rule or relationship that held can stop holding.
2. Results look better than reality because the stocks are ones you follow today.
3. Small samples (few trades, few events, short windows) mislead. The pages warn you, and you should listen.
4. Costs matter on the CSE. Fast-trading rules often lose to fees alone.
5. None of this is financial advice, and none of it changes what the engines say.
