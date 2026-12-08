# RATES guide: Sri Lanka interest rates in the app

The **RATE** page (menu, or type `RATE` in the command line) follows the Central Bank of Sri Lanka's policy rate, Treasury
bill and bond yields, and inflation. It alerts you when they change and shows what the share market did after past
decisions. MKT has a small summary card. This is information only: none of it changes the engines' signals.

## The words, briefly

- **Policy rate (OPR, Overnight Policy Rate):** the rate the central bank sets. It is the anchor for all other rupee
  rates. CBSL reviews it about every two months.
- **SDFR / SLFR:** the standing deposit and lending facility rates. They form a corridor just below and above the OPR,
  for banks' overnight money.
- **T-bills (Treasury bills):** government borrowing for 3, 6 and 12 months, sold at an auction every Wednesday. Their
  yields follow the policy rate closely.
- **Bonds (Treasury bonds):** government borrowing for 2 to about 10 years. Their yields reflect where investors think
  rates and inflation are going.
- **Basis point (bp):** one hundredth of a percent. 25 bp = 0.25%, so a policy rate going from 8.75% to 9.00% is +25 bp.
- **Yield curve:** bond yields lined up by how long until each bond matures. Normally longer bonds yield more.
- **CCPI / NCPI:** inflation in Colombo / for the whole country, as % over a year.
- **Real policy rate:** the policy rate minus inflation. Negative means money is still cheap after inflation.
- **Consensus:** what analysts expected before a decision. A decision different from it is a **surprise**, and
  surprises move markets most.

## Why rates matter for CSE shares

- **Share valuations:** higher rates make safe returns (T-bills, fixed deposits) more attractive than shares, and make
  future profits worth less today. That usually puts pressure on share prices, and P/E ratios tend to fall.
- **Borrowers:** companies with big loans pay more interest, so their profit falls.
- **Banks:** mixed. Lending margins can widen at first, but bad loans and the value of the bonds they hold can suffer.
  Finance companies and leasing firms feel funding costs quickly.
- **Rate cuts** usually work the other way.

The page's **"What the market did after past decisions"** table shows the ASPI and the bank, finance, insurance and
property sector indices after each hike, cut and hold since 2003 (the ASPI from 2012). It gives the median change 1, 5
and 20 sessions later, with how many decisions it is based on. Amber means fewer than 5: too few to rely on. It is a
record of what happened, not a forecast.

## Where the figures come from

| Figure | Source | How often |
|---|---|---|
| Policy rate and every decision since 2003 | TradingView (economic data), and EconomyNext's headline on the day | Every 6 hours; every 2 minutes on a decision day |
| Decision dates, the consensus, inflation release dates | TradingView's economic calendar | Every 6 hours; every 2 minutes on the day of a decision or an inflation release |
| First word of a decision or an inflation figure | EconomyNext's headlines (and the article, for the new rate) | Every 5 minutes, 06:00–22:00 every day |
| T-bill auction yields (3, 6, 12 months) | EconomyNext's weekly auction report | Every 5 minutes, 06:00–22:00 every day |
| Bond yields | EconomyNext's market reports: dealers' quotes for each bond, morning and close | Every 5 minutes, 06:00–22:00 every day |
| The yield curve (3 months to 15 years), the 5-, 7- and 10-year yields | Every listed treasury bond's daily price (ICE, via TradingView), since 2019 | 10:30 and 15:30 on weekdays, and the evening run |
| Other countries' 10-year yields | TradingView | With the curve |
| Credit ratings (S&P, Moody's, Fitch) | Rating headlines in the news feeds | Every 5 minutes, with the rates feed |

**About these sources:**
- **CBSL's website** refuses automated requests (since November 2026), so the app does not read it. That also means the
  app's older T-bill rate stopped updating; the weekly auction yield now keeps it current. The earnings card's "vs
  T-bill" and the QNT risk-free rate use it.
- **Dealer quotes** cover only the 4–11 bonds the report names (about 1.5–10 years). Since 6 Dec 2026 the curve and the
  5-, 7- and 10-year figures come from the bond prices instead (below); the dealer quotes stay for the intraday alerts and
  as a cross-check.
- **Quoted yields** are dealer quotes as reported, not the central bank's official secondary-market rates.

## The yield curve (added 6 Dec 2026)

**How it is built:**
1. TradingView lists every rupee treasury bond (about 54, maturing within a month to 18 years) with a daily price from
   ICE, a bond-pricing service. New bonds are picked up each week.
2. Each price is turned into a yield to maturity: coupons twice a year, plus the interest built up since the last coupon.
3. Each day's yields are smoothed into one curve, then read at fixed maturities: 3 months, 6 months, 1–10 years and 15
   years. Nearby bonds count most, so the curve follows the market where bonds are many and evens out one bond's noise.
   A bond far off the rest, or one whose price has not changed for 10 sessions, is left out.
4. The 3- and 6-month points are the latest weekly T-bill auction (when at most 10 days old): bills are what those
   maturities trade as.
5. Nothing past the longest bond: no guessed figures.

It matched worldgovernmentbonds.com's Sri Lanka page within about 3 bp on 6 Dec 2026 (10-year 12.43%). The curve is
worked out by the app; it is not an official CBSL rate.

**Reading it:**
- **Spreads** (in bp): the longer maturity's yield minus the shorter one's. Positive is the usual shape (*normal*). Near
  zero is *flat*. Negative (*inverted*) often comes before rate cuts or a slowdown. *Steepening* or *flattening* means
  the spread moved 10 bp or more in a month.
- **vs policy:** how far each maturity sits above the CBSL policy rate. A large gap at the long end means the market
  expects rates to rise, or wants extra pay for holding long.
- **Zero price:** what 100 paid at maturity is worth today at that yield.
- **Yields ±1% and duration:** how much a bond's price moves if yields rise or fall one percentage point. Long bonds move
  most. This is why rising yields hurt bond funds, and why the market re-prices banks' bond holdings.
- **Year ends:** the curve each December since 2019; earlier years show only T-bill yields.
- **10-year yields:** Sri Lanka against the US, India, China, Indonesia, Vietnam and the Philippines. The gap is the extra
  pay for Sri Lanka's risk.
- **Credit ratings:** read from rating headlines (each linked). The admin can add or hide one by hand if a headline is
  missed or misread.

## The outlook and the newer sections (added 24 Nov 2026)

**Stance** (header tile and the Outlook section): **Tightening**, **Easing** or **On hold**. It comes from four signals,
each pointing to tighter money (▲), easier money (▼) or neither (●):
1. **The last rate change**: counts for 180 days.
2. **What the T-bills price**: see below.
3. **The 5-year yield's month**: a move of 25 bp or more counts.
4. **Inflation against the band**: above it and not falling, or below it and not rising, counts.

Two or more signals the same way make the stance. Otherwise it reads "On hold", with "leaning tighter / easier" when one
signal points a way. Underneath: what the ASPI did 60 sessions after past decisions of that kind.

**What the T-bills price**:
- **The spread**: the 12-month T-bill minus the policy rate in force on that auction day.
- **The comparison**: the spread against its own median over the year before.
- **The verdict**:
  - 40 bp or more above usual: "pricing a hike".
  - 40 bp or more below usual: "pricing a cut".
  - Otherwise: "no change priced".
  - Once made, a call holds until the gap falls back under 30 bp.
- **After a rate change**: for 45 days, a call against that change reads as the market settling, not as the next move.
- **Chart**: the gauge, and the spread's history with the "usual ± 40 bp" band.

**Inflation vs CBSL's target**: CCPI against the 5% target and its 3–7% band, with the policy rate on the same chart, and
the **real policy rate** (policy rate minus CCPI). A negative real rate means inflation is above the policy rate.

**Next decision** line: the date, the consensus, what the bills price, inflation and the stance. The same text is added
to the morning-before heads-up alert ("Going in: …").

**Shares vs T-bills**:
- **Earnings yield** = 1 ÷ the CSE's market P/E. It is compared with the 12-month T-bill.
- **Taxes**: T-bill interest is tax-free for individuals (Inland Revenue notice PN/IT/2024-03); dividends carry 15%
  withholding tax. Both rates are settings (`rates.signals.tbill_tax_pct`, `dividend_tax_pct`), in case yours differ.
- **Yield gap**: positive means shares earn more; negative means risk-free bills pay more.
- **Your portfolio**: its dividends of the last 12 months against today's value.
- **History**: the CSE's P/E has only been stored since 2 Nov 2026, so the gap's history fills in from there.
- **Charts**: the ASPI and the T-bills on two charts with one date axis. Hover either and both show that day.

**Rate-sensitive stocks**:
- **Which stocks**: your stocks, every bank and every finance / leasing company.
- **Move per +1 pp**: the stock's average weekly change for each 1 percentage-point rise in the 3-month T-bill yield, over
  6 years (late 2020 on: the 2020 cuts, the 2022 hikes, the 2023–24 cuts).
- **Why the 3-month bill**: it is the longest weekly rate series the app holds; the bond history only starts in Oct 2026.
- **"Clear?"**: yes when |t| ≥ 2. With 60 stocks, about 3 would pass by chance, so look for patterns (e.g. leasing
  companies), not single names.
- **Also shown**: debt / equity, and the median 20-session change after past hikes and cuts.
- **Updated**: after each evening run. The ALL / YOURS / BANK / FINANCE CO. buttons filter; click a column heading to sort.
- **On a stock's DES tab**, a "Rate-sensitive" line shows only when its link is clear.
- **On 24 Nov 2026**: 9 of 60 were clear, mostly finance / leasing companies plus MBSL and NTB, all falling when rates
  rose. The ASPI itself showed no clear link.

**T-bill auctions**:
- **Demand**: sold ÷ offered each week. Red marks "weak", under 75% sold.
- **Table**: the last 8 auctions, with each tenor's yield and its change in bp.
- **Weak auctions**: what the 12-month yield did by the next auction after weak ones and after the rest.
- **Backfill**: the past year's reports are read once for the amounts.

**Credit, money and reserves** (monthly, CBSL's figures via TradingView): the bank lending rate, private-sector credit
growth and M2 growth (each over a year), and foreign reserves (USD). A note appears when credit grows faster than money,
one of the things CBSL watches before tightening.

All thresholds are in `backend/config/settings.yaml` under `rates: signals:`. They are rules of thumb, not CBSL guidance.

## How fast you hear (26 Nov 2026)

CBSL announces at 07:30 Colombo time; the CSE opens at 09:30. EconomyNext has reported every decision since 2019 within
about 30 minutes (20 Nov 2026: 07:54), usually well before TradingView's calendar fills in the figure. So:

- **First word.** The feed is read every 5 minutes (a conditional request, so it is light). A headline that announces a
  decision ("Sri Lanka Central Bank raises key policy rate ...", "... keeps policy rate steady") or an inflation figure
  goes to Telegram at once. When the new rate can be read (the headline, or "to 9.00 percent" in the article) the alert
  is the full decision, with the consensus, the surprise, your most rate-sensitive stocks and the minutes left before the
  open. When it can't (say, a reserve-ratio change), a short "EconomyNext reports CBSL raised ..." with the link.
  Previews ("likely to", "analysts expect"), the US Fed and market reports are ignored: the rules are tested on about 70
  real headlines since 2019.
- **Confirmation.** The calendar confirms later without a second message; if its figure differs, you get a CORRECTION.
- **Release days.** On a decision or inflation day the calendar and the feed are read every 2 minutes until the figure is
  in. If nothing has come by its usual time (09:00 for a decision, 18:00 for inflation), you get an alert saying so, so
  silence never means nothing happened.
- **Heads-up** at 18:00 the evening before (and 06:15 on the day if it was missed). It used to come at 08:05, after the
  07:30 announcement.
- **A failing source.** If EconomyNext or the calendar can't be read for 45 minutes within the hours, one alert a day says
  so; the RATE page and the health strip ("Rates watcher") show it too.

The RATE page refreshes every minute (and as soon as you come back to it) and shows what is being watched.

## Alerts (inbox heading "Rates & macro")

A rule was made for you; change it on the ALERTS page under "Sri Lanka rates". Everything goes to the inbox. The Telegram
setting decides what also reaches your phone.

| Setting | Telegram gets |
|---|---|
| **Decisions, inflation and big moves** (default) | Each CBSL decision (with the consensus and whether it was a surprise), the heads-up the evening before, inflation releases, the first word from the headlines, corrections, and the "not reported yet" and "source failing" warnings. T-bill auctions only when a yield moves 15 bp or more on the last auction (or 30 bp in 4 weeks). Bond yields only when they move 20 bp or more on average in a day (or the 5/7-year 40 bp in a week): from the dealer quotes during the day, and from the bond curve's 5- and 10-year once its prices are in (skipped if the dealers already flagged that day). A new credit rating action. |
| Everything | Also every weekly auction and every evening's bond close |
| Decisions and inflation only | Only decisions, their heads-up and inflation |
| Nothing | Inbox only |

**Alerts on real changes** (Telegram at the default setting, each change once):
- **Bill pricing**: the bills start (or stop) pricing a hike or a cut.
- **Real policy rate**: it turns negative, or positive again.
- **Auctions**: a T-bill auction sells under 75% of what was offered.
- **Shares vs T-bills**: the balance flips, meaning the yield gap crosses zero by more than 0.5 pp, so small wobbles
  don't alert.

The first check after an update only records where things stand, so nothing fires for old news.

The thresholds are in `backend/config/settings.yaml` under `rates:`. Rate decisions and inflation dates also appear on the
CAL page (marked RATE).
