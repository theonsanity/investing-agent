# Investing Agent – Concept v0.4

> **What changed since v0.3** (older versions in `docs/archive/`)
> - All v0.3 "Proposed" items are now decided (§11).
> - Two equal jobs: co-pilot and alpha seeker (§1).
> - Success = after-tax return vs MSCI World, with a drawdown limit (§1, §5).
> - New: **trading audit** of your own history (§5, Phase 1).
> - Alerts reworked: agent-owned ±10% price alerts, pre-earnings email 2 days ahead, fast post-earnings email (§4).
> - Belief #2 added: quality stocks with a temporary earnings miss recover (§2).
> - Concentration defaults, monthly ETF/stock split, journal auto-matching, upload staleness (§4–§6).
> - Cost: target 0.5%, hard cap 1% per year (§7).
> - Horizon closed: weeks to months (§11 #11).
> - Web app is desktop-first; email only for now (§9).
>
> Detailed requirements: `.scratch/investing-agent-v1/spec.md`.

## 1. Goal
A personal investment guide that watches the whole portfolio (~€75k, about 84% single stocks and 16% ETFs, plus €500–1k per month), reads the market the way a diligent analyst would, and proposes concrete actions. **You make every decision.** The agent never places trades.

The agent has two jobs, **weighted equally**:
1. **Co-pilot.** Tax, contributions, risk, discipline, and an honest audit of how your own trading performs.
2. **Alpha seeker.** Picks and timing. Must prove it beats the benchmark after all costs, or its picks get switched off (§6).

**Success** is after-tax return in EUR against MSCI World (S&P 500 shown too), after fees, German tax and the agent's own running cost, **subject to a drawdown limit** (§5).

Horizon: **weeks to months**, matching your event-driven style (±10% moves, earnings). No minimum holding period, but every suggestion shows its cost of trading.

## 2. Core philosophy: fundamentals first, then the human layer on top

```
          ┌───────────────────────────────┐
 Layer 3  │  Narrative & sentiment (LLM)  │  news, earnings calls, guidance, analyst moves
          ├───────────────────────────────┤
 Layer 2  │  Momentum & trend             │  is the market agreeing right now?
          ├───────────────────────────────┤
 Layer 1  │  Fundamentals ("snowflake")   │  value, growth, past perf, health, dividends
          └───────────────────────────────┘
```

- **Layer 1 – Fundamentals.** A gate and a score. Our own snowflake-style 5-axis score from raw data; Simply Wall St exports shown side by side as a cross-check. Weak fundamentals rule a stock out, however good its story.
- **Layer 2 – Momentum/trend.** Decides *timing*. Strong fundamentals in a downtrend go on the watchlist with a "buy when trend turns" trigger.
- **Layer 3 – Narrative.** The LLM reads news, earnings reports, transcripts and filings, and answers "what changed, and does it break the thesis?" It explains and flags; it does not override Layers 1–2 on its own.

### Beliefs we will test, not assume
1. **"Strong snowflake stocks that drop come back soon."** Quality companies recover more often than weak ones, but "soon" can mean years, and some become value traps.
2. **"Quality stocks with a temporary earnings miss recover."** Markets sometimes overreact to a miss; sometimes the miss starts a slide. Every miss is classified as *temporary* (one-off, timing, FX), *guidance cut*, or *thesis-breaking*.

Both are backtested on data that includes delisted companies. "Buy the dip" or "buy the overreaction" suggestions only go live once the data supports them.

## 3. Universe
- **Rule:** every company with **market cap ≥ €1B equivalent** that is **tradable on Scalable Capital**, global, plus ETFs. **No options, leverage or derivatives in v1.**
- **Tradability:** built from the official gettex and Xetra instrument lists, keyed by ISIN, with a manual override list.
- **US ↔ Frankfurt mapping:** via ISIN. Signals use the primary listing; prices and P&L use the listing you hold, in EUR.
- **Staged rollout:**
  - Phases 1–3: holdings + watchlist + a hand-picked list (~50–150 names), updated daily.
  - Phase 4: full universe (several thousand), scored weekly.
  - LLM deep analysis only runs on holdings, watchlist and top-ranked candidates.

## 4. What the agent does

### Cadence
| Cadence | Output |
|---|---|
| **Real time (market hours)** | Price alerts and post-earnings emails for holdings and watchlist. |
| **2 days before earnings** | Pre-earnings email. |
| **Weekly** | Briefing email + dashboard: portfolio health, what changed per holding, risks, (from Phase 4) top new candidates. |
| **Monthly** | Contribution plan for the next €500–1k, plus trim/sell suggestions with tax. |
| **On demand** | "Analyze ticker X": one-page report with snowflake, trend, narrative, bull/bear case, verdict. |

### Price alerts
- The agent owns your **±10% alerts** (threshold configurable per stock).
- Phase 1: plain email alert.
- Phase 3: each alert says *why* it moved (company news, earnings, sector, whole market), whether the thesis still holds, and suggests hold / add / trim / sell with tax.

### Earnings
- **Earnings calendar** for holdings and watchlist.
- **Pre-earnings email, 2 days before:** date and time (CET, before US open / after close), consensus EPS and revenue, last quarter, the 2–3 metrics that matter for this company's thesis, your position size, unrealized P&L and tax-if-sold-now, and the stock's typical earnings-day move. Same-week reports grouped into one email.
- **Post-earnings email within ~15–30 minutes** of the release during gettex hours: results and guidance vs consensus, beat/miss, miss classification, price reaction, suggested action with tax.
- **Follow-up email** once the earnings call transcript is available.
- **No pre-earnings positioning.** The agent reacts to results; it does not suggest trading ahead of them.

### Monthly plan
- Suggests the **split between ETFs and single stocks** for new cash, with reasons (concentration, drawdown status, trading audit), and which names to add to. You can override it.
- Prefers rebalancing with new cash over selling, to avoid tax.

### Every recommendation includes
Action, conviction, reasons, the risk that would invalidate it, after-tax impact for sells, and the **cost of trading** (fees + tax realized now + upside given up by selling early).

**Default action is "do nothing".** A trade is only suggested if it clears fees, tax and a margin of safety.

## 5. Portfolio, tax and risk engine

### Imports
- Scalable Capital transaction CSV, uploaded in the dashboard: **after each trading session, or at least weekly**. Overlapping uploads are de-duplicated.
- Scalable tax statements, for reconciliation.
- Simply Wall St exports, for snowflake cross-checks.
- **Staleness:** if the last upload is older than 7 days, the dashboard shows a banner and alert emails carry a note.

### Tax (German rules)
- FIFO lot tracking, realized/unrealized P&L in EUR, FX effects shown separately.
- 25% Abgeltungsteuer + 5.5% Soli (= 26.375%), **no church tax**, €1,000 Sparerpauschbetrag, separate **Aktienverlusttopf** vs general loss pot, 30% Teilfreistellung for equity ETFs, Vorabpauschale.
- **Reconciled against Scalable's tax statements**; mismatches are flagged.
- Fees: Scalable PRIME+ (configurable).
- "What if I sell this?" calculator: tax due, fees, net proceeds.

### Trading audit (Phase 1)
Replays your full transaction history. For every trade it compares what you got against (a) holding the position and (b) the same money in the MSCI World ETF, after fees and tax. Results are grouped by trigger: **sold after +10%, bought after −10%, around earnings, other**. Shows the total euro cost of your trading. The result becomes the baseline the agent must beat.

### Risk
- Position, sector and theme concentration; correlation between holdings.
- **Concentration warnings** (warn, never block): 10% per position, 35% per sector/theme, optional minimum ETF core. All configurable.
- **Portfolio drawdown:** warning at −15% from peak, hard limit at −25%. At the limit the agent switches to defensive suggestions (trim the weakest scores, favour the ETF core with new cash).
- **Per-position thesis check** at −20% from peak since purchase.

## 6. Proving it works

### Backtest (rules-based layers only)
- Fundamentals + trend, beliefs #1 and #2, on 10–15+ years, in EUR, with fees and tax.
- Data must include **delisted companies** and use **fundamentals as known at the time**. Otherwise results are labelled "indicative only" and don't count toward decisions.
- Turnover, tax drag and max drawdown reported next to return.

### Live evidence
- **Decision journal:** every recommendation and your decision.
  - Uploaded trades are **matched automatically** to a recommendation (same stock and direction, within ~5 trading days).
  - Unmatched trades are logged as **your own ideas**, so your ideas and the agent's can be compared.
  - "Ignored" / "modified" is one click in the GUI, with an optional note.
- **Paper portfolio:** what following the agent 100% would have given.
- **Benchmark portfolio:** your exact contributions put into MSCI World.
- At a few dozen decisions a year, it takes **years** to separate skill from luck. Early on, the journal is a discipline tool, not proof.

### Annual review and kill criteria
Every 12 months, paper portfolio vs benchmark, after fees, tax **and running cost**:

| Result | Action |
|---|---|
| Ahead | Keep the alpha seeker, consider expanding. |
| Roughly level (within ±1%/yr) | Keep running, no cost increases. |
| Behind for 2 reviews in a row | Switch off picks and timing. Keep the co-pilot and cut costs to match. |

## 7. Architecture (personal AWS account, lean)

**Cost:** total running cost (AWS + data vendor + LLM) **targets ≤ 0.5%** of portfolio value per year (≈ €375 today) with a **hard cap of 1%** (≈ €750). Shown on the overview; AWS Budgets alarms at both levels. Nothing runs or costs money when idle.

```mermaid
flowchart LR
  subgraph Sources
    A[Market data API<br/>prices, fundamentals, earnings]
    B[SEC EDGAR<br/>10-K/10-Q/8-K]
    C[News & transcripts API]
    V[Venue instrument lists<br/>gettex / Xetra]
  end
  subgraph Uploads
    D[Simply Wall St export]
    E[Scalable CSV + tax statements]
  end
  subgraph AWS
    EB[EventBridge Scheduler] --> JOB[Job Lambdas<br/>daily jobs, earnings poller]
    EB -.weekly / on demand.-> FG[Fargate task<br/>universe scoring, backtests]
    A & B & C & V --> JOB & FG
    JOB & FG --> S3[(S3 data lake<br/>Parquet + DuckDB)]
    S3 --> LLM[Analyst step<br/>Bedrock Claude]
    JOB & FG --> DB[(Aurora Serverless v2 Postgres<br/>auto-pause)]
    LLM --> DB
    API[HTTP API + Lambda<br/>Python FastAPI] --> DB
    WEB[React web app<br/>S3 + CloudFront] --> API
    DB --> SES[SES email]
  end
  D & E --> WEB
  U((You)) -->|Cognito login + MFA| WEB
```

- **Jobs:** EventBridge Scheduler → Lambda for daily/weekly jobs and the **earnings poller** (driven by the earnings calendar; polls around expected release times so the post-earnings email goes out within ~15–30 min). Fargate only for heavy runs, never always-on. Step Functions only if job chains outgrow simple invocations.
- **Data lake:** S3 + Parquet, queried with DuckDB.
- **App state:** Aurora Serverless v2 Postgres with auto-pause.
- **LLM:** Amazon Bedrock (Claude). One analyst step with role-specific prompts (news, earnings, filings) plus a synthesis. Prompt caching and a monthly token cap.
- **Backend:** Python (FastAPI on Lambda) behind API Gateway HTTP API.
- **Frontend:** React + TypeScript on S3 + CloudFront.
- **Auth:** Cognito, single user, MFA. No unauthenticated endpoints.
- **Email:** Amazon SES.
- **IaC:** AWS CDK in TypeScript, personal AWS account, eu-central-1 (Frankfurt).
- **Testability:** market data, LLM, email and clock each sit behind an interface with a fake for tests (see spec, Testing Decisions).

## 8. Data sources (to confirm in Phase 0)
- **Simply Wall St:** export only.
- **Market + fundamentals + earnings + transcripts + news:** paid vendor. Candidates: Financial Modeling Prep, EODHD, Finnhub, Polygon.
- **Vendor criteria, in priority order:**
  1. Price fits the cost budget (§7).
  2. Xetra/gettex coverage + ISIN mapping.
  3. **Earnings results available within minutes** of release.
  4. Fundamentals history, ideally as known at each date.
  5. **Delisted companies** included.
  6. Earnings transcripts and news.
  7. Licence allows personal use.
- A cheaper live vendor plus a separate historical source for backtests is fine if cheaper overall.
- **Filings:** SEC EDGAR (free) for US companies.
- **Tradability:** gettex and Xetra instrument lists.

## 9. Web app screens
Desktop-first web app (MacBook). Email links open the relevant screen.

| # | Screen | Phase |
|---|---|---|
| 1 | **Overview:** value, after-tax P&L, vs benchmark, drawdown, alerts, running cost vs budget, upload staleness | 1 |
| 2 | **Holdings:** tax if sold, concentration; snowflake, trend, news verdict and thesis health added as layers land | 1 → 3 |
| 3 | **Trading audit:** your past trades vs hold and vs ETF, by trigger type | 1 |
| 4 | **Monthly plan:** ETF/stock split, names to add, trims with tax | 1 |
| 5 | **Uploads & settings:** imports, thresholds, tradability overrides | 1 |
| 6 | **Ticker deep-dive:** full analyst report, earnings history | 2–3 |
| 7 | **Journal:** recommendations vs decisions vs outcomes; paper and benchmark portfolios | 2 |
| 8 | **Ideas:** full-universe screener + "strong but falling" watchlist with buy triggers | 4 |

## 10. Phases

| Phase | Scope | You get |
|---|---|---|
| 0 | Data feasibility: vendor comparison against §8, tradability list, sample exports parsed | Confirmed data plan, cost estimate, universe size |
| 1 | **Co-pilot.** Lean AWS foundation, portfolio + tax engine (reconciled with Scalable), **trading audit**, monthly plan, risk view, plain ±10% email alerts, web app MVP | Your real portfolio after tax vs benchmark, whether your trading habits pay, where to put next month's cash |
| 2 | Fundamentals + trend for holdings/watchlist, "Analyze ticker X", decision journal, paper and benchmark portfolios | Scores and reports; evidence starts accumulating |
| 3 | **Daily-use milestone.** Context-rich price alerts, pre-earnings and post-earnings emails, transcript follow-ups, weekly briefing | The agent working alongside you every day |
| 4 | Full-universe ingestion and screener, backtests of beliefs #1 and #2, recommendations | New ideas, with evidence |
| 5 | Annual review against kill criteria, tuning from journal data | Keep, expand, or slim down |

**Stop point:** Phase 1 already answers "am I doing it right?" and is useful on its own.

## 11. Decisions log
| # | Decision | Status |
|---|---|---|
| 1 | Web app: React + TypeScript, desktop-first, MVP screens first | Decided |
| 2 | Universe: market cap ≥ €1B, tradable on Scalable, global, stocks + ETFs | Decided |
| 3 | No options/leverage in v1 | Decided |
| 4 | Notifications via email (SES) only for now | Decided |
| 5 | No church tax | Decided |
| 6 | Simply Wall St: export only | Decided |
| 7 | Hosting: personal AWS, lean, scale-to-zero, eu-central-1 | Decided |
| 8 | Data vendor | Open – Phase 0 |
| 9 | Exact snowflake scoring formula | Open – Phase 2 |
| 10 | Running cost: target 0.5%/yr, hard cap 1%/yr | Decided |
| 11 | Horizon: weeks to months, cost of trading always shown | Decided |
| 12 | Universe rollout: staged, full universe weekly from Phase 4 | Decided |
| 13 | Backtest only counts with data including delisted companies and fundamentals as known at the time | Decided |
| 14 | Annual review with kill criteria (§6) | Decided |
| 15 | Two equal jobs: co-pilot and alpha seeker | Decided |
| 16 | Success: after-tax return vs MSCI World with drawdown limit (−15% warning, −25% limit, −20% per-position check) | Decided |
| 17 | Trading audit of your history in Phase 1 | Decided |
| 18 | Agent owns ±10% price alerts; plain in Phase 1, with context in Phase 3 | Decided |
| 19 | Earnings: react after results only; pre-earnings email 2 days ahead; post-earnings email within ~15–30 min; transcript follow-up | Decided |
| 20 | Belief #2 (temporary earnings miss recovers) tested before trusted | Decided |
| 21 | Concentration warnings: 10% per position, 35% per sector, configurable, never blocking | Decided |
| 22 | Monthly plan suggests the ETF/stock split | Decided |
| 23 | Transaction upload after trading or weekly; staleness warning after 7 days | Decided |
| 24 | Journal: automatic trade matching (~5 trading days) + one-click marking | Decided |

## 12. Needed from you before Phase 0
- Full **Scalable transaction CSV** history (amounts can be anonymised for samples) and one **Scalable tax statement**.
- Sample **Simply Wall St export** (portfolio or screener).
- Approval to subscribe to the chosen data vendor once compared.
- Personal **AWS account** + CLI profile name, region eu-central-1, Bedrock model access to Claude enabled.

*Disclaimer: this is a decision-support tool, not financial advice. All decisions stay with you.*
