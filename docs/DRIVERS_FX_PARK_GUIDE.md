# Sector drivers (DRV), FX & commodities (FX), where to park money (PARK)

## DRV: sector drivers (menu DRV, command `DRV`)

Each card puts an outside figure beside an equal-weighted basket of the companies it should move:

| Figure | Basket | Source |
|---|---|---|
| Colombo tea auction price | Plantations (19) | World Bank monthly commodity prices |
| Rubber price (RSS3) | Plantations | World Bank |
| Tourist arrivals | Hotels (35) | TradingView economics (SLTDA) |
| Car registrations | Motor trade (DIMO, UML, SMOT, AUTO, ASHO, TYRE) | TradingView economics |
| Worker remittances | Banks (18) | EconomyNext's monthly report headline |
| Merchandise exports | Apparel & glove exporters (TJL, HEXP, MGT, DIPD) | TradingView economics |
| Brent crude | Fuel & lubricants (LIOC, LLUB) | TradingView |
| Whole milk powder (NZX) | Lanka Milk Foods | TradingView |

Each card shows:
- **Charts:** two charts on one date axis, the figure (monthly) and the basket as an index.
- **Changes:** the latest change, on the month or against the same month a year before for seasonal figures like
  tourist arrivals.
- **The basket's return:** over 3 and 12 months.
- **The link:** the correlation of the figure's change with the basket's return the same month and the next month,
  over all the months both have (from 2012).
  - **What r means:** it runs from −1 to +1, and 0 is no link.
  - **"Clear":** only when |r| ≥ 2/√n.

**Found on 24 Nov 2026:**
- **Tea:** prices and plantation shares moved together the same month (r = +0.15, 175 months).
- **Car registrations:** growth was followed by better motor-trade shares the next month (r = +0.17, 171 months).
- **Everything else:** no clear link, including tourist arrivals and hotels.
- **Remittances:** too few months stored so far (EconomyNext's headlines go back to late 2022).

Even the clear links are loose: most of a sector's move comes from other things. A record, not a signal.

**Why these baskets:** the S&P/CSE sector indices have no history the app can read, so each basket is built from its
companies' daily closes. A month's move beyond ±50% (a split) is left out.

## FX: the rupee and commodities (menu FX, command `FX`)

- **Currencies:** rupees per USD, EUR, GBP, INR, CNY, JPY, AUD and AED, with the change over 1 day, 1 month and 1 year,
  a 1-year line, and who each one touches. Up means the rupee weakened.
  - **INR/LKR:** worked out from USD/LKR and USD/INR, because TradingView has no INR/LKR.
- **Commodities:**
  - **Daily:** Brent, gold, and the nearest futures for palm oil, rubber (TSR20), sugar, wheat and whole milk powder. A
    futures roll can show as a small jump.
  - **Monthly:** the World Bank's Colombo tea auction, coconut oil and rubber RSS3 prices.
- **Loading:** about 5 years load the first time (a few minutes after start-up); after that, a small top-up each
  evening.

## PARK: where to park money (menu PARK, command `PARK`)

Type an amount and pick 3 months, 6 months, 1 year or 3 years. The table ranks the options by their after-tax rate:

| Option | Rate used | Tax |
|---|---|---|
| T-bill (3/6/12 months) | The latest auction yield | None for individuals |
| Treasury bond (3 years) | Today's quoted curve at 3 years; if no bond is quoted there, the 12-month bill rolled over | None |
| Bank FD | **Your own rates** (add them under "Your rates": bank, months, % a year) | 10% withholding tax |
| Dividend shares | The CSE's dividend yield, and your portfolio's | 15% withholding tax |
| Unit trust / money-market fund | Your fund's yield after its fees | – |

- **What each row shows:** the money at the end, what you earn, and the return **after inflation** (the after-tax rate
  less the latest CCPI inflation, assuming it stays the same).
- **How the interest is counted:** simple interest up to a year, as bills and FDs pay; compounded yearly for 3 years.
- **Risk and access:** each option's risk and how you can get the money out are listed under the table.
- **Shares:** only the dividend is counted. The share price can move far more than that.

The app has no free source for banks' FD rates, so none are shown until you add yours. Figures to compare, not advice.

## Settings (`backend/config/settings.yaml`)

| Setting | Default | What it does |
|---|---|---|
| `park.fd_tax_pct` | 10 | Withholding tax on deposit interest |
| `rates.signals.tbill_tax_pct` | 0 | Tax on T-bill interest (exempt for individuals) |
| `rates.signals.dividend_tax_pct` | 15 | Withholding tax on dividends |
| `drivers.list` | (the eight above) | Replace the drivers and their baskets: each entry is `{id, label, code, unit, change: mom/yoy, basket: {industries: [...]} or {symbols: [...]}, basket_label, why}` |
