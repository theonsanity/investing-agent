# Plan: Simplify the app to the 12 portfolio rules

Status: ready-for-human (built 2026-11-09; deploy pending)

Source: `portfolio-agent-spec.md` (Portfolio Rules Agent build spec) and the conversation on 2026-11-09.

## Goal

One job: **tell me, clearly and on time, when my portfolio breaks one of my 12 rules, and check a trade against the rules before I place it.**

Everything else in the app goes, unless the rules or the alerts need it.

## What we keep, change and remove

### Keep (the rules and alerts depend on it)

| Part | Code today | Why |
|---|---|---|
| Scalable CSV import | `scalable.py`, `POST /imports/scalable` | Positions, buys and sells, NVIDIA CDR, splits and ISIN changes already work and are tested (`test_corporate_actions.py`, `test_import.py`) |
| Daily prices | `market_store.py`, `market_yahoo.py`, `refresh-market` job | Market values for every rule, without uploading a snapshot by hand |
| Earnings dates | from `market_store.earnings_dates` | R11 (second tranche only after earnings) |
| Average cost, tax on a sale | `tax.py` (`average_cost`, `simulate_sale`) | R8 is measured against average cost; each sell alert shows the tax it would cost |
| Portfolio vs ETF | `journal.performance` | One line: am I beating an MSCI World ETF while following the rules? |
| Login, hosting, email, scheduler | `infra/`, `mail.py`, `aws.py`, `auth.ts` | Live alerts on my phone |

### Change

| Today | Becomes |
|---|---|
| `risk.py` limits (10% position, 35% Yahoo sector, 20% below peak, 15/25% drawdown) | The 12 rules (R1–R12) with the spec's thresholds |
| Yahoo sectors | My own theme, sub-theme and country map |
| ±10% price-step emails (`alerts.py`) | Live rule emails every 5 minutes in market hours (see Alerts below); reuse its re-arm logic |
| Overview / Holdings / Uploads screens | Today / Holdings / Check a trade / Inputs |

### Remove

| Feature | Code to delete |
|---|---|
| Ideas (screener) | `universe.py`, `venues.py`, `scores.py`, `/screener`, `/scores`, jobs `universe-list`, `universe`, `refresh-fundamentals`, schedules `UniverseList`, `UniverseBatches`, `Ideas.tsx`, `Snowflake.tsx` |
| Analyze, watchlist scores | `/analyze`, `analyst.py`, `sec.py` (if nothing else uses them), `Analyze.tsx` |
| Evidence (backtests) | `backtest.py`, `backtest_run.py`, `/backtests`, `Evidence.tsx` |
| Trading audit | `audit.py`, `/audit`, `Audit.tsx` |
| Monthly plan, journal, annual review | `plan.py`, `review.py`, journal recommendations, `/plans`, `/plan`, `/journal`, `/reviews`, `annual-review` job, `Plan.tsx`, `Journal.tsx` (keep only `performance`) |
| Weekly briefing | `briefing.py`, `weekly-briefing` job, `Weekly.tsx` |
| Earnings emails | `earnings-preview`, `earnings-watch` jobs, the `EarningsWatch` schedule and its role, most of `earnings.py` |
| Running cost | `costs.py`, `running-cost` job, `/costs`, the Cost Explorer permission |
| Full Tax screen | `Tax.tsx` and `/tax/*` (the tax engine stays for sell alerts) |

Delete these **last**, once the rule screens work, so the app is never broken in between.

## The new app

**Screens**

1. **Today**: breaches 🔴 and warnings 🟡, each showing the rule, stock, measured value, threshold and action. Above them, one line comparing the portfolio with the ETF.
2. **Holdings**: each position with its bucket (computed and Scalable tag), size, % of the portfolio, theme, return against cost, and rule status.
2a. **Calendar** (added 2026-11-16): earnings reports, ex-dividend and dividend payment dates for holdings and the watchlist, the next 90 days and the last two weeks. Upcoming reports show the time (before/after the US session, Berlin time), the EPS estimate, the stock's typical report-day move (average absolute move over its last 8 reports) and what that means in euros for your position; past reports show EPS against the estimate, the move on the day, the move since the report to the latest close, and what that move did to your position in euros (added 2026-11-17). Each report also shows its last 3 results (beat/in line/miss against the EPS estimate, and the move on the day) and how often the estimate was met or beaten in the last 8 reports: history, not a forecast. Dividend dates come from Yahoo nightly (`refresh-calendar`), earnings dates with `refresh-market`.
3. **Check a trade**: BUY/SELL, stock, € amount → PASS / WARN / BLOCK, the rules that fired, the largest size that would pass, and for sells the tax due.
4. **Inputs**: CSV upload, SWS numbers (form or CSV paste), ratings, themes map, rule thresholds, earnings notes.

**Alerts (email) — the only emails the app sends**

Decided 2026-11-09: live checks during market hours; no reminders, no ±10% price emails, no earnings emails.
Changed 2026-11-16: an opportunities email after the evening rule check, only for stocks that newly enter a level or move up one (🟢🟢 strong: ≥40% below fair value, score ≥18/30, trend not falling, no rule against it; 🟢 buy zone: ≥20% below with nothing against it; ⏳ wait: cheap, but the trend is falling, the score fails, or a rule flags the position). The same list shows on Today. Fair value: your SWS numbers for holdings (else the analysts' target, est.), the SWS export or the analysts' target for the watchlist.
Changed 2026-11-16: one earnings email after all, at 18:00 Berlin every day, for held stocks that report the next day (time, EPS estimate, last 3 results, beat rate, typical move and your euro swing). It links to the Calendar.

- **Live rule check, every 5 minutes, 09:00–22:00 Berlin on trading days** (Xetra open to US close). Fetches current quotes from Yahoo for every holding, recomputes the rules that prices move, and emails at once when one **breaks or clears**:
  - R2 single stock above 8% / 10%
  - R5 / R6 / R7 theme, sub-theme and country caps
  - R8 return against cost at −25% / −40% (−50% speculative)
  - R12 portfolio 15% below its peak (and back above −5%)
  - R1 position above its volatility-adjusted maximum
- **No repeat emails**: each rule and stock alerts at most once a day. It re-arms only after it clears by a margin (as `alerts.py` does today with half a step), so a stock moving around 8% doesn't send ten emails.
- **The database stays asleep**: the 5-minute check must not wake Aurora (see commit 6e975c4). After every import, inputs change and evening run, the backend writes a small JSON snapshot to S3: shares, average cost, themes map, thresholds, peak and the current alert state. The live check reads only that file and Yahoo, and writes its alert state back to S3.
- **Evening run, 22:30**: refreshes daily closes, runs all 12 rules on closing prices, updates the peak and rewrites the snapshot. No email unless something changed that the live check missed.

**Limits to know**

- Yahoo quotes are free and unofficial. US prices are close to real time, while some European listings lag up to about 15 minutes, and Yahoo can rate-limit or change without notice. So an alert comes within roughly 5–20 minutes of the price crossing, not to the second.
- Rules that don't depend on prices (R3 under €500, R4 count, R9 Sell-rated, R10 cool-off, R11 thirds) are checked by the Check a trade screen and by the evening run, and shown on Today. They never send emails.

## Build order

Each step ends with tests passing and the app deployable.

1. **Inputs and storage**: tables for themes (ISIN → ticker, theme, sub-theme, country, speculative, ETF look-through), SWS numbers with the date pulled, ratings with history (R9 needs the rating on a past date), and rule state (R3 `first_flagged`, R8 `review_due`, peak total). Rule thresholds go in a `rules.yaml` file in the backend. Seed the themes from the spec's map.
2. **Buckets**: the classifier and the spec's Phase 2 test cases (CLS → Prime, APP → Deep Value through the gap zone, decimal ×100, …).
3. **Rules R1–R12**: one function per rule returning `rule_id, status, tickers, measured, threshold, message`. Tests use a fixture built from a real export plus the spec's 9 Oct 2026 numbers (open question 3).
4. **Check a trade**: simulate the trade, rerun the rules, and BLOCK when a breach is created or worsened, or WARN when a warning is. Add the largest size that would pass, and the tax for sells. Tests: the spec's Phase 4 cases (NVDA 500 → BLOCK, MELI 600 → PASS, NVO 300 → BLOCK, LIN 2000 → WARN first tranche ≤ €300).
5. **Live alerts**: the S3 snapshot, the 5-minute market-hours check (Yahoo quotes → price rules → email on break or clear, once a day per rule and stock), and the 22:30 evening run. Replaces `price-alerts`. Test that a live check never touches Aurora.
6. **Screens**: Today, Holdings, Check a trade, Inputs.
7. **Remove** everything in the Remove table: code, endpoints, screens, schedules, unused tables. Update `README.md` and `PRODUCT.md`.
8. **Optional**: a Claude summary at the top of the evening email, and thesis-review questions for R8. Nothing depends on it.

## Open questions

1. ~~How live?~~ Decided: every 5 minutes, 09:00–22:00 Berlin.
2. ~~±10% price alerts~~ Decided: removed, together with all reminders and earnings emails.
3. **Test fixture**: the spec's numbers (€77,469 total, NVDA €7,431, ~53 stocks) need the matching 9 Oct 2026 export and SWS values to become exact tests. Can you provide them?
4. **Keys**: the app identifies stocks by ISIN and the spec by ticker. Plan: ISIN inside the app, ticker shown on screen and used in the themes map.
5. **Scalable bucket tag**: does the Scalable CSV contain it, or do you enter it on the Inputs screen?

---

Rule check against your own framework — not financial advice.
