# Investing Agent

A personal portfolio rules agent for one private investor in Germany using Scalable Capital. It checks the portfolio against 12 fixed rules for sizing, concentration, selling discipline and drawdown, checks a trade before you place it, and emails you as soon as a price move breaks a rule. It also scores your stocks, your watchlist and the whole market on five categories, and suggests the best-scoring stocks you don't own yet.

It only advises. It never trades. "Block" means "don't place this trade", but the app cannot stop you in Scalable.

**Live app:** https://d12ghawc7agp60.cloudfront.net/ (sign in with your account and authenticator code)

## How to use it

1. **Upload your trades.** In the Scalable app, export your broker transactions as CSV, then upload it under **Inputs**. Upload the whole history each time; trades already uploaded are skipped.
2. **Map your positions.** On **Inputs**, press **Match tickers**. It names each holding by its ticker and loads the starting theme map. Fill in the ticker or theme for anything it lists as missing.
3. **Enter your SWS numbers and ratings.** On **Inputs**, add Simply Wall St discount, growth and weekly volatility (one by one or as a CSV), and a rating per stock. A rating with a note counts as a written thesis review. Numbers older than 45 days are marked stale.
4. **Read Today.** Breaches first, then warnings, then allocation against target, exposure, re-tags and stale data.
5. **Look up a rule.** **Rules** explains each of the 12 rules in plain words with its count of breaches and warnings; click the count to see them on Today, and click a rule ID on Today to read what it means.
6. **Check scores and ideas.** **Scores** ranks your stocks and watchlist on value, growth, past performance, health and dividends (30 points, with a quality gate and the price trend). **Ideas** lists suggestions and the whole market by score.
7. **Check before you trade.** On **Check a trade**, enter "Buy MELI €600" or "Sell PLTR 3 shares" and get PASS, WARN or BLOCK, the rules that fired, and the largest size that would pass.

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
| R12 | 15% below the peak: new money only into ETFs and Deep Value until back above −5% |

Every threshold lives in [backend/src/investing_agent/rules.yaml](backend/src/investing_agent/rules.yaml). Each stock gets a bucket (Prime, Deep Value, Growth Compounder, Core Hold, Speculative) from its SWS numbers. Until you enter them, the app estimates the bucket from Yahoo: the discount to the analysts' mean target price, next year's forecast earnings growth, the health score and net income, marked "est." on Holdings. Weekly volatility comes from a year of prices when SWS doesn't give it.

## Alerts

All times are Berlin time, Monday to Friday. These are the only emails the app sends.

- **Every 5 minutes, 09:00–22:00:** a live check with Yahoo quotes on the rules prices can break (R1, R2, R5–R8, R12). You get an email as soon as one breaks or gets worse. Each rule and stock emails at most once until it clears. US prices are near real time; some European quotes lag up to about 15 minutes. This check never wakes the database.
- **22:30:** closing prices, all 12 rules, and an email with anything new and anything that cleared.

Portfolio value and every rule on the screens use the live check's quotes during the day and closing prices after 22:30, so they update without an upload. Only your share counts need a fresh Scalable export, after you trade.

Scores refresh weekly: the tradable list on Tuesday evening, the whole market on Saturday night, and your holdings' and watchlist's fundamentals on Saturday at 08:00.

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
