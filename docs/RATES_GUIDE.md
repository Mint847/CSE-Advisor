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
| Policy rate and every decision since 2003 | TradingView (economic data) | Checked every 6 hours, and every 5 minutes on a decision day |
| Decision dates, the consensus, inflation release dates | TradingView's economic calendar | Every 6 hours |
| T-bill auction yields (3, 6, 12 months) | EconomyNext's weekly auction report | Every 30 minutes, 08:00–19:00 on weekdays |
| Bond yields | EconomyNext's market reports: dealers' quotes for each bond, morning and close | Every 30 minutes, 08:00–19:00 on weekdays |

**About these sources:**
- **CBSL's website** refuses automated requests (since November 2026), so the app does not read it. That also means the
  app's older T-bill rate stopped updating; the weekly auction yield now keeps it current. The earnings card's "vs
  T-bill" and the QNT risk-free rate use it.
- **The 5- and 7-year bond yields** are read off each day's quoted bonds, between the two nearest maturities. No 10-year
  bond is quoted in these reports, so there is no 10-year figure rather than a guessed one.
- **Quoted yields** are dealer quotes as reported, not the central bank's official secondary-market rates.

## Alerts (inbox heading "Rates & macro")

A rule was made for you; change it on the ALERTS page under "Sri Lanka rates". Everything goes to the inbox. The Telegram
setting decides what also reaches your phone.

| Setting | Telegram gets |
|---|---|
| **Decisions, inflation and big moves** (default) | Each CBSL decision (with the consensus and whether it was a surprise), the heads-up the morning before, inflation releases. T-bill auctions only when a yield moves 15 bp or more on the last auction (or 30 bp in 4 weeks). Bond yields only when they move 20 bp or more on average in a day (or the 5/7-year 40 bp in a week). |
| Everything | Also every weekly auction and every evening's bond close |
| Decisions and inflation only | Only decisions, their heads-up and inflation |
| Nothing | Inbox only |

The thresholds are in `backend/config/settings.yaml` under `rates:`. Rate decisions and inflation dates also appear on the
CAL page (marked RATE).
