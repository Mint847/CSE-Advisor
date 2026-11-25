# Dividends (DVD) and income (PORT)

## Where the figures come from

- **The CSE's own announcements, for every listed company** (not only the stocks you track).
  - **Each evening:** the whole market's announcements of the last 7 days are read. Each new dividend, director dealing,
    rights issue, sub-division or capitalisation is read once.
  - **Once, the first time the app starts with this feature:** each company's own announcement list is read for the past
    3 years of dividends (and 1 year of director dealings).
- **How long the one-time backfill takes:** it reads one request a second, so it takes a while (about an hour). It saves
  each company as it goes, so a restart carries on where it stopped. If it is cut short, it continues 80 companies a night
  after the evening run.
- **Progress:** the DVD page shows "History loaded 120 / 295" while the backfill runs, then "complete".

## DVD page (menu: DVD; command line: `DVD`)

- **Coming up:** every dividend whose XD date or payment date falls in the next 30 / 60 / 120 days. It shows:
  - the amount per share and what it is as a share of today's price
  - the XD date and the last day to buy (the trading day before XD)
  - the payment date
  - which dividend it is (interim / final, financial year)

  "My stocks" shows only your watchlists and portfolio.
- **Dividend yield ranking:** every company by its cash dividends with an XD date in the last 12 months, divided by the
  latest close. Sort by any column and filter by sector. A very high yield can be a one-off special dividend or a falling
  price: check the number of payments.
- **XD-day drop:** how much of a dividend usually comes off the price on the XD day, using the close before XD and the
  XD day's close, across the whole market. Dividends under 1% of the price are left out, because the price tick swamps
  them.
- **Calendar:** dividends also appear on the CAL page ("All" shows every company).

## Alerts

- **The default rule:** a rule was made for you, "Dividend: XD in 3 trading days, and payment day", for **your lists and
  portfolio**, with Telegram on. Change it on the ALERTS page; it can also cover the whole market or one stock.
- **The morning alert (08:10 on weekdays):**
  - **XD coming:** "MELS goes ex-dividend on Wed 02 Dec (LKR 2.75 a share): buy by Tue 01 Dec to get it."
  - **Payment day** (only for shares you held before XD): "600 shares × LKR 2.75 = LKR 1,650.00, LKR 1,402.50 after 15%
    tax."
- **Trading days** count weekdays, because the CSE's future holidays aren't known.

## PORT: Income

- **Dividends:** every dividend on shares you held before its XD date, after the 15% withholding tax:
  - **paid:** the payment date has passed
  - **expected:** announced, not paid yet
  - **✓:** you confirmed it
  - **✗:** you didn't get it, so it isn't counted

  A part sale counts correctly: shares sold on or after the XD date still get that dividend.
- **Profit by month / year:** sales (realised profit after fees both ways) plus dividends received, and the unrealised
  profit on what you hold now.
- **Cash (optional):** record deposits to and withdrawals from your CDS / broker account. The balance then counts buys
  (with fees), sales (after fees) and dividends from your first deposit on.
- **Performance chart:** now also shows **12-month T-bills** over the same days, as if the money had been in T-bills at
  each auction's yield (tax-free for individuals). Dividends in it now come from every company's announced dividends.

## Settings (`backend/config/settings.yaml`, `dividends:`)

| Setting | Default | What it does |
|---|---|---|
| `backfill_years` | 3 | How far back the one-time backfill reads dividends, rights and splits |
| `backfill_years_dealings` | 1 | How far back it reads director dealings |
| `heads_up_sessions` | 3 | Trading days before XD for the alert |
| `dividend_tax_pct` | 15 | Withholding tax used for the "after tax" figures |
