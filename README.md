# Investing Agent

A personal portfolio rules agent for one private investor in Germany using Scalable Capital. It checks the portfolio against 12 fixed rules for sizing, concentration, selling discipline and drawdown, checks a trade before you place it, and emails you as soon as a price move breaks a rule. It also scores your stocks, your watchlist and the whole market on five categories, and suggests the best-scoring stocks you don't own yet.

It only advises. It never trades. "Block" means "don't place this trade", but the app cannot stop you in Scalable.

**Live app:** https://d12ghawc7agp60.cloudfront.net/ (sign in with your account and authenticator code)

## How to use it

1. **Upload your trades.** In the Scalable app, export your broker transactions as CSV, then upload it under **Inputs**. Upload the whole history each time; trades already uploaded are skipped.
2. **Enter your cash.** Under **Cash in Scalable** on **Inputs**, type the cash the Scalable app shows (broker and savings account together), and again whenever it changes a lot. See [Portfolio, cash and the peak](#portfolio-cash-and-the-peak).
3. **Nothing to map.** Each holding gets its ticker, theme, country and role automatically after an upload and every evening.
4. **Upload your Simply Wall St exports** on **Inputs** (the holdings CSV of each SWS portfolio, several at once). Rows are matched to your holdings and watchlist by company name; share counts in them are ignored. SWS's fair value then drives the valuation signal (otherwise the analysts' target from Yahoo is used), and Holdings and Scores show SWS's snowflake next to the app's score, with ⚠ when the two disagree. You can still enter SWS numbers and ratings by hand there; a rating with a note counts as a written thesis review. Numbers older than 45 days are marked stale.
5. **Read Today.** Breaches first, then warnings, then allocation against target, exposure, re-tags and stale data.
6. **Look up a rule.** **Rules** explains each of the 12 rules in plain words with its count of breaches and warnings; click the count to see them on Today, and click a rule ID on Today to read what it means.
7. **Check scores and ideas.** **Scores** ranks your stocks and watchlist on value, growth, past performance, health and dividends (30 points, with a quality gate and the price trend), plus a **rank**: the score with up to +2 points for a price well below fair value and −2 above it. **Ideas** lists suggestions and the whole market by score. Each stock also gets a **signal**, Strong Buy, Buy, Hold, Sell or Strong Sell, from its score, its discount to fair value and its trend (a failed quality gate caps it at Hold, a falling trend at Buy). **Scores** also holds the whole market: use the filters to compare your stocks with the best new picks.
8. **Keep your SWS Watchlist at the best 30, weekly.** When **SWS Watchlist** (and Today) shows ⏰, download the file, import it into the 3️⃣ Watchlist portfolio in SWS (Add transactions → Import file), then press **Done**. See [The SWS Watchlist](#the-sws-watchlist).
9. **Look ahead on Calendar.** The next 30 days of your earnings reports and dividends, plus market events: Fed and ECB rate decisions, US data (CPI, PCE, jobs, GDP) and reports of bellwether companies (NVIDIA, the hyperscalers, TSMC, ASML, Micron). **What is expected** gives the analysts' EPS estimate with the last 3 reports, or the rate now and the latest data value, with how your portfolio moved on the last events like it. **What it can mean for you** gives an impact level and the euros: the usual report-day move of your position, and the stock's average move when it beat and when it missed; for a market event, how much your portfolio and your most exposed themes usually move. **What happened** (the last two weeks) gives each result (beat or miss, the rate decision, the new data value) and what it did to you in euros, with the biggest effects on top. History, not a forecast.
10. **Check before you trade.** On **Check a trade**, enter "Buy MELI €600" or "Sell PLTR 3 shares" and get PASS, WARN or BLOCK, the rules that fired, and the largest size that would pass.

## Portfolio, cash and the peak

The top of **Today** shows four figures:

- **Portfolio**: your stocks and ETFs, shares × latest price. Cash is not part of it, and every rule's percentage (R1, R2, R5–R7) is of this figure.
- **Below its peak**: how far the whole account, stocks plus cash, is below its best level. It is time-weighted, so deposits and withdrawals are not gains or losses, and cash kept after a sale does not fall with the market. R12 uses it.
- **Against the MSCI World ETF**: stocks plus cash, against the same money paid into MSCI World on the same days and taken out when you take money out.
- **Moved out**: net cash transfers to your other Scalable account, and withdrawals to your bank. Shown for information; no other figure counts them.

The export shows only the broker account, not the savings account, so its cash is an estimate: a move to savings looks like money leaving, and money paid into or out of savings directly doesn't show. The cash you enter on **Inputs** replaces that estimate from the day you enter it. The gap to the estimate counts as money paid in or out, not as a gain or loss, so entering it doesn't change the drawdown or the MSCI gap on that day. After that, sales add to your cash, buys take from it, and transfers between broker and savings account change nothing. An IPO subscription counts as cash out until its shares get a price.

## The 12 rules

| Rule | What it checks |
|---|---|
| R1 | Position size against its bucket's maximum, scaled down for high SWS weekly volatility |
| R2 | One stock above 8% (no new money) or 10% (trim back to 8%) |
| R3 | A stock under €500 (build or exit within 90 days) |
| R4 | More than 40 single stocks (a new stock needs a sale) |
| R5 / R6 / R7 | Theme above 35%, sub-theme above 15%, non-US country above 12% (warnings from 30%, 12%, 10%). ETFs count by look-through weights |
| R8 | A stock −25% against cost needs a written review within 7 days; −40% without a fresh note, or −50% if speculative, says exit |
| R9 | No buying a name rated Sell, Strong Sell or Avoid |
| R10 | Selling within 30 days of buying, or buying back within 30 days of selling out |
| R11 | A new position starts with ⅓ of its target size; the second third after an earnings report; adding below cost needs fresh SWS numbers |
| R12 | The account (stocks plus cash) 15% below its peak: new money only into ETFs and Deep Value until back above −5% |

Every threshold lives in [backend/src/investing_agent/rules.yaml](backend/src/investing_agent/rules.yaml).

## Roles and the valuation signal

Each stock gets a **role** from its score (value, growth, past performance, health and dividends, 0–6 points each) and its earnings history. The first match wins:

| Role | When | Largest position | Share of portfolio |
|---|---|---|---|
| ⚡ Speculative | Fails the quality gate (under 12 of 30, or health under 2) | €500 | up to 5% |
| 🔄 Cyclical | Revenue fell over 15% while operating profit fell over half in one year, or memory and chip-equipment makers | €1,200 | up to 15% |
| 🏛 Compounder | Health and past performance 4+ and a total of 20+ | €3,000 | 35–45% |
| 🚀 Growth | Growth 4+ | €1,500 | 15–20% |
| 🧱 Value | Value 4+ and growth 3 or less | €1,200 | up to 10% |
| 🔵 Steady | The rest that passes the gate | €900 | up to 10% |
| ETF | — | — | 15–25% |

A role changes only when the weekly scores point to a new one 4 weeks in a row (you get an email). Set a role yourself on **Holdings** to override it.

The **valuation signal** says whether now is a time to add: 🟢 buy zone (20%+ below fair value), ⚪ fair, 🔴 expensive, and ↘ when the price trend is falling. Fair value is your SWS number, otherwise the analysts' mean target. Check a trade warns when you add to an expensive or falling stock.

## The SWS Watchlist

Your watchlist is mirrored as 1-share dummy buys in the 3️⃣ Watchlist portfolio in Simply Wall St (30 holdings at most), so SWS's export covers it. After each Saturday's scoring the app works out the best 30:

- **Stays:** a watched stock that still qualifies: quality gate passed, 21 of 30 or more, trend not falling, not held.
- **Leaves:** a watched stock that fails one of these (the reason is shown), or one you unwatch by hand. A stock you unwatch is not refilled until you watch it again.
- **New:** empty slots fill from the whole market (€1B or more, same bar) by rank, then rising trend, then market cap, with at most 6 per sector.

The file holds only the changes: a sell per stock leaving and a buy per new one, priced at the last close in the listing's currency (dollars for US companies, otherwise euros), which only sets the dummy cost. **Your watchlist in the app changes only when you press Done**: stocks that left are unwatched and new ones watched. The reminder clears until the next scoring changes the list.

## Alerts

All times are Berlin time, Monday to Friday. These are the only emails the app sends.

- **Every 5 minutes, 09:00–22:00:** a live check with Yahoo quotes on the rules prices can break (R1, R2, R5–R8, R12). You get an email as soon as one breaks or gets worse. Each rule and stock emails at most once until it clears. US prices are near real time; some European quotes lag up to about 15 minutes. This check never wakes the database.
- **19:00, every day:** the briefing. First, today's big moves: a theme (or the whole portfolio) that moved at least 2.5 times its normal daily move and at least 3%, with the stocks that moved it, their headlines from the last 36 hours and one line from Claude on the likely reason, written from those headlines only. Then storylines that started heating up and new storylines that Claude proposes (see below). Then held stocks that report tomorrow, and tomorrow's market events with what is at stake for your portfolio and themes. No email when nothing happened today and nothing happens tomorrow.
- **22:30:** closing prices, all 12 rules, and an email with anything new and anything that cleared.

Portfolio value and every rule on the screens use the live check's quotes during the day and closing prices after 22:30, so they update without an upload. Only your share counts need a fresh Scalable export, after you trade.

Market event dates come from the Fed's and the ECB's calendar pages and the FRED API (US data release dates). FRED needs a free API key in the SSM parameter `/investing-agent/fred-api-key` (SecureString, eu-central-1); without it, the calendar shows Fed and ECB dates only. The same key gives the Fed's target range and the values of the US data; the ECB's deposit rate comes from its key-rates page. The `refresh-macro` job stores them nightly in the table `macro_readings`. Claude runs on Amazon Bedrock (Haiku 4.5, EU inference profile), so it is paid from the AWS account; without Bedrock access the shock still shows, without Claude's line. Bellwethers, their descriptions and the shock limits are in [backend/src/investing_agent/market_events.yaml](backend/src/investing_agent/market_events.yaml).

**Storylines** are topics that build up over days or weeks, such as data-centre moratoriums or quantum computing against Bitcoin's encryption. The app starts with 8, in [backend/src/investing_agent/storylines.yaml](backend/src/investing_agent/storylines.yaml); after that the Storylines screen is the source of truth. Every evening it counts each storyline's Google News headlines for the day before (free, at most 100 a day) and compares the last 3 days with the 2 weeks before: **heating up** at twice the normal count and at least 5 more a day. Claude reads the headlines of storylines with more news than normal and writes what is new; it also reads the headlines about your stocks and proposes a new storyline when at least 3 headlines about 2 or more of your stocks share a topic. You keep or stop each proposal. Each storyline has your map: the themes that would likely go up or down if the story gets stronger, with the euros you hold on each side. The counts are facts; the map is your view, not a forecast.

Scores refresh weekly: the tradable list on Tuesday evening, the whole market on Saturday night (including each stock's distance to the analysts' target, used for the rank), and your holdings' and watchlist's company data and roles on Saturday at 08:00.

Prices are daily closes in euros from Yahoo Finance, so totals can differ from Scalable's live prices. US companies use their US listing, converted at the ECB rate. SK Hynix GDR is priced from Frankfurt, and NVIDIA CDR from Toronto, converted from Canadian dollars.

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and Node 22. Local data stays in `backend/.data/`, which git ignores.

```bash
uv run --directory backend python -m investing_agent.dev
```

Then, in a second terminal:

```bash
npm --prefix frontend install
```

```bash
npm --prefix frontend run dev
```

Open http://localhost:5173. The API runs on port 8000.

To run the backend tests:

```bash
uv run --directory backend pytest
```

## Deploy

The app runs on AWS in `eu-central-1` (stack `InvestingAgent`), defined in `infra/`.

```bash
cd infra && npm install && npm run build:lambda && npm run build:web && npx cdk deploy --profile account-891377052501
```

## More detail

- Product summary: [PRODUCT.md](PRODUCT.md)
- Concept (the earlier, broader app): [docs/CONCEPT.md](docs/CONCEPT.md)
- Plan for the rules app: [.scratch/rules-agent/spec.md](.scratch/rules-agent/spec.md)
- Design system: [DESIGN.md](DESIGN.md)
