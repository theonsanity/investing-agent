# Investing Agent

A personal investment co-pilot for one private investor in Germany using Scalable Capital. It shows your real portfolio after German tax, tests your habits against simply holding an MSCI World ETF, and suggests what to do with next month's cash.

It only advises. It never trades, and warnings never block anything.

**Live app:** https://d12ghawc7agp60.cloudfront.net/ (sign in with your account and authenticator code)

## How to use it

1. **Upload your trades.** In the Scalable app, export your broker transactions as CSV, then upload the file under **Uploads & settings**. Upload the whole history each time; trades already uploaded are skipped. The app tells you when your export is getting old.
2. **Set your limits.** On the same screen, set your Sparerpauschbetrag, single-stock and sector limits, drawdown warnings and price alert step.
3. **Check in.** Start on **Overview** in the evening, or read **This week** at the weekend.
4. **Plan new cash each month.** Enter the amount under **Monthly plan** and save the plan. Saving starts the journal and the paper portfolio.
5. **Make your trades in Scalable, then upload a fresh export.**

## Features

### Screens

| Screen | What it does |
|---|---|
| **Overview** | Your portfolio, warnings about your limits, how you compare with the ETF, and stocks worth re-checking |
| **This week** | Reports, score and trend changes, limits crossed, and next week's earnings |
| **Holdings** | Every position, with its weight against your limits and its fall from peak |
| **Analyze** | Look up any stock by ISIN for its scores and trend, add it to your watchlist, and rank your stocks and watchlist by score |
| **Ideas** | Candidates from every stock of €1 billion or more tradable on Scalable, rescored each Saturday |
| **Evidence** | Backtests of two beliefs: that strong stocks recover after a dip, and after falling on results |
| **Trading audit** | Whether your trading habits have paid, compared with holding or buying the ETF |
| **Monthly plan** | Where new cash could go inside your limits, and any stocks to trim, with the tax due if sold |
| **Journal** | Saved recommendations, your real portfolio against the ETF and a paper portfolio, and the annual review |
| **Tax** | Gains worked out first in first out, the Sparerpauschbetrag used, and loss pots, to compare with your bank's Steuerbescheinigung |
| **Uploads & settings** | CSV upload, your limits and your tax allowance |

### Emails and scheduled jobs

All times are Berlin time.

- **Weekday evenings, 22:30:** refreshes prices, then sends price alerts and pre-earnings emails.
- **Results days:** checks every 5 minutes during US reporting hours and emails you after results come out. This only runs on days when a holding or watchlist stock reports.
- **Saturdays, 08:00:** runs a full refresh and sends the weekly briefing. The whole-market screener is rescored overnight beforehand.

Stock commentary comes from an AI analyst (Claude on Amazon Bedrock). Budget alarms email you if running costs get too high.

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
- Concept: [docs/CONCEPT.md](docs/CONCEPT.md)
- Design system: [DESIGN.md](DESIGN.md)
