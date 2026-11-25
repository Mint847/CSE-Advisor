# Morning brief (BRIEF), Ask AI (ASK), phone notifications

## 1. Phone notifications (replacing Telegram)

**Turn them on (once per device):**
1. **Open the app from its home-screen icon.** Notifications work only in the home-screen app, not a Safari tab, on
   iOS 16.4 or newer.
2. Go to **SET** and find **Phone notifications & AI**, then tap **Turn on notifications** and allow.
3. Tap **Send a test**. A notification should arrive within seconds, even with the app closed.

Do the same on the iPad if you want alerts there too.

**Where alerts go ("Automatic", the default):**
- **Before any device is on:** Telegram only, as before.
- **From the first device:** your phone **and** Telegram, for a week.
- **After a week with every notification delivered:** Telegram steps back. It then only sends a message that no phone
  could take, for example if the subscription expired. A failed notification restarts the week.
- **Overriding it:** under **Where alerts go** you can choose *Both*, *Phone only* or *Telegram only* at any time.

**What's covered:** every alert that went to Telegram now goes to the phone too: price, dividend, insider, crossing,
results and rates alerts, world stocks, the evening digest, and the morning brief. Replies to Telegram commands (/chart
etc.) stay in Telegram.

**Signing keys:** the app makes its own signing keys once (`vapid_private.pem` in the data folder). Keep that file: if
it is lost, each device must turn notifications on again.

## 2. Morning brief (menu BRIEF, command `BRIEF`)

**When it's built:** at 08:30 Colombo on weekdays, then a short version is sent to your phone (or Telegram).

**What's in it:**
- **The world overnight:** S&P 500, Nasdaq-100, Nifty, Brent, gold, USD/LKR, and big moves (4%+) in your GLB stocks.
- **The CSE's last session:** ASPI, rises and falls, foreign net.
- **Rates:** the stance, what the T-bills price, the last auction, the next decision.
- **Your stocks:** announcements and headlines since yesterday afternoon (Friday afternoon on Mondays), and your alerts.
- **Today:** XD dates in the next 3 sessions, dividends paid today, results expected, rate releases.
- **Yesterday:** director dealings (yours, and the biggest) and crossings.
- **Opening times:** when the CSE, US, London and Tokyo open, in Colombo time.

**Other details:**
- **The AI summary:** with a Claude API key, Claude Haiku first writes a 5–8 line summary using only those figures. It
  is labelled as AI. Without a key, or at the cap, the brief goes out without it.
- **Past briefs:** kept; pick a day at the top. An admin can press **Build now**.

## 3. Ask AI (menu ASK, or type `ASK` and your question on the command line)

**How it works:** type a question in plain English, for example "Is COMB cheap compared with other banks?" or "Which of
my stocks go XD soon?". Claude (Sonnet 5.5) answers by looking things up in this app only:
- prices and the engines' verdicts
- valuation against peers
- dividends
- director dealings
- news
- the rates outlook
- the market today
- your own positions (never other accounts')

**Its limits:**
- It can't trade or change anything.
- Each answer lists what it looked up, and what it cost.
- Answers are labelled **AI – check the figures**.
- The conversation stays in your browser tab only.
- Refusal fallback is on: if Claude Sonnet 5.5 declines a question, Anthropic's server retries it on another model.

## 4. The Claude API key and the monthly cap

1. **Create a key:** at console.anthropic.com → API keys (pay as you go).
2. **Add it on the Pi:** run `nano ~/cse-advisor/backend/.env`, add a line `ANTHROPIC_API_KEY=sk-ant-...`, save, then
   run `sudo systemctl restart cse-advisor`.
3. **The cap:** `llm.monthly_cap_usd` in `backend/config/settings.yaml` (default **USD 5**). It covers every AI use
   together: the brief summary, Ask, and the news reader if switched on.
   - At the cap, AI stops until the 1st.
   - The cap is checked before each call, so the last call of a month can go a few cents over.
   - SET shows this month's spend by feature.

**Rough costs** (Nov 2026 prices):
- **Brief summary:** on Haiku 5.5, well under a cent a day.
- **Ask:** a question on Sonnet 5.5 is typically 1–5 US cents, depending on how many look-ups it needs.

**Settings** (`llm:` in `settings.yaml`):
- `brief_model`
- `ask_model`
- `ask_effort` (low / medium / high)
- `ask_max_rounds` (look-ups per question, default 8)
