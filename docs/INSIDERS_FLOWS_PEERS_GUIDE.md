# Insiders (INSD), flows (FLOW) and peers (RV)

## INSD: director dealings and ownership changes (menu INSD, command `INSD`)

**Where it comes from:** the CSE's "Dealings by Directors" announcements, for every listed company. The CSE types each
one: the director, acquisition or disposal, the shares, and the price. The app reads a year of history once, then the new
ones each evening, together with the dividends (see [DIVIDENDS_GUIDE.md](DIVIDENDS_GUIDE.md)).

The page has four parts:
- **Net director buying:** each company's director buying minus selling over 30 days, 90 days or a year (by
  announcement date). It also shows how many directors bought (↑) or sold (↓), and the net as a share of the company's
  market value. Sortable; your stocks are marked.
- **Latest dealings:** every trade announced in the last 30 days, with a "My stocks" filter.
- **Ownership changes:** mandatory offers, private placements and share swaps, and corporate disclosures whose document
  is about a stake (for example "Public Holding... Disposal"), each with a link to the document. These are kept from 24
  Nov 2026 on.
- **What followed before:** the median change after directors were net buyers (or sellers) of LKR 1 mn or more in a
  week, minus the ASPI over the same sessions, 20 and 60 sessions on.
  - **On 24 Nov 2026 (one year of dealings):** after net buying, −0.4% (beat the ASPI 44% of the time, n=88) over 20
    sessions and −1.2% (n=66) over 60. After net selling, about the same as the ASPI.
  - **So:** director buying hasn't been a reliable buy signal on the CSE in this sample.

**On each stock:** a "Directors' dealings" card on DES, and on the quote page of stocks you don't track. It shows the
trades of the last two years, the net for 90 days and a year, and any ownership notices.

**Alert** ("Directors buy (or sell) shares"):
- **The default rule:** a rule was made for your lists and portfolio, buying only, LKR 1 mn or more net, with Telegram
  on. Change it on the ALERTS page: sell, or buy or sell; the whole market or one stock.
- **When it's checked:** each evening; an announcement alerts once.

## FLOW: crossings and foreign flow (menu FLOW, command `FLOW`)

**Crossings** are negotiated block trades: a large holder selling to another, a fund rebalancing, or a deal.
- **Where they come from:** the CSE's daily trade summary. Its "crossing" figures are the day's totals including
  crossings, and its share volume leaves them out, so the crossing is the difference. The app stores it each evening
  from 24 Nov 2026; there is no history before that.
- **Value:** the CSE doesn't publish the crossing price, so the value is shares × the day's close.
- **The table:** today's crossings, biggest first. Each shows its share of the day's volume, and how it compares with
  the stock's usual crossing size once 3 or more earlier crossings are stored.
- **This week:** a chip per stock with its total crossing value.
- **Alert** ("An unusually large crossing"): for your lists and portfolio, a crossing at least 3× the stock's usual
  size and LKR 10 mn. It starts once 20 sessions of crossings are stored.

**Foreign investors:** the daily net foreign buying for the **whole market** and its 20-session total. The CSE
doesn't publish foreign buying or holdings per company: the field exists in its company record but is empty for every
stock. So there is no per-stock foreign flow.

## RV: a stock against its peers (stock tab RV, command `<TICKER> RV`; also on quote pages)

**The peer group:**
- **Who's in it:** the same TradingView industry, or the sector when the industry has fewer than 4 companies; the
  largest 25 by market value.
- **A limit:** a conglomerate like JKH lands in a group of unlike companies, so read its comparison with care.

**The columns:**

| Column | How it's worked out |
|---|---|
| P/E | Price ÷ the last four checked quarters' EPS |
| P/BV | Price ÷ the newest net assets per share |
| ROE | That EPS ÷ net assets per share |
| EPS growth | The last four quarters against the four before |
| Dividend yield | 12 months of cash dividends, before tax |
| Debt / equity | TradingView's latest quarter |
| 1-year price change | Today's close against the close a year ago |
| Rate move | From the RATE page, where that study covers the stock |

**Reading it:**
- **Colours:** green = cheapest or best in the group, red = dearest or worst. Lower is better for P/E, P/BV and debt;
  higher for yield, ROE and growth.
- **"Beats":** how many peers the stock is better than on each figure.
- **Summary lines:** a few lines in words sit above the table.

**Non-voting shares** now show as **COMB.X** (voting: COMB) everywhere in the app, so the two never look the same.

## Settings (`backend/config/settings.yaml`)

| Setting | Default | What it does |
|---|---|---|
| `insiders.min_net_lkr` | 1,000,000 | Net buying or selling (LKR, within a week) for the alert and the study |
| `insiders.study_horizons` | [20, 60] | Sessions after the announcement |
| `flows.unusual_mult` | 3.0 | "Unusual" crossing: this many times the stock's usual size... |
| `flows.min_value_lkr` | 10,000,000 | ...and at least this much in value |
| `flows.min_history_days` | 20 | Crossing alerts start after this many sessions are stored |
