# Investing Agent – Concept v0.3

> **What changed since v0.2** (v0.2 kept in `docs/archive/CONCEPT-v0.2.md`)
> - Running cost is now a hard budget, because it is the hurdle the agent must clear before adding any value (§7, §11 #7, #10).
> - Lean AWS architecture: scale-to-zero services, no always-on compute (§7).
> - Backtest data must be survivorship-bias-free and point-in-time, or the backtest is not trusted (§6, §8).
> - Phases reordered so the value that doesn't depend on beating the market (tax, contributions, risk) ships first. Universe-wide screening moves later (§10).
> - Explicit success and kill criteria (§6).
> - Horizon and turnover reopened as a decision (§11 #11).
>
> Items marked **Proposed** need your OK before they count as decided.

## 1. Goal
A personal investment guide that watches the whole portfolio (~€75k, plus €500–1k per month), reads the market the way a diligent analyst would, and proposes concrete actions. **You make every decision.** The agent never places trades.

Success is measured in EUR, **after fees, German tax and the agent's own running cost**, against an honest benchmark (MSCI World and S&P 500, both in EUR).

The agent has two jobs. Keep them apart when judging it:
1. **Portfolio co-pilot.** Tax, contributions, risk and discipline. Useful even if it never beats the index.
2. **Alpha seeker.** Picks and timing. Must *prove* it beats the benchmark after all costs, or it gets switched off (§6).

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

- **Layer 1 – Fundamentals.** A gate and a score. We compute our own snowflake-style 5-axis score from raw data. Simply Wall St exports are imported as a cross-check and shown side by side. Weak fundamentals rule a stock out, however good its story.
- **Layer 2 – Momentum/trend.** Decides *timing*. Strong fundamentals in a downtrend go on the watchlist with a "buy when trend turns" trigger, so we don't catch a falling knife.
- **Layer 3 – Narrative.** The LLM reads news, earnings reports, transcripts and filings, and answers "what changed, and does it break the thesis?" It explains and flags. It does not override Layers 1–2 on its own.

### Belief we will test, not assume
> "Strong snowflake stocks that drop come back soon."

Quality companies do recover more often than weak ones, but "soon" can mean years, and some turn into value traps. The backtest measures how often, and how fast, high-quality dip buys actually recovered, **including the ones that were later delisted**. The rule then gets tuned to the data.

## 3. Universe
- **Rule:** every company with **market cap ≥ €1B equivalent** that is **tradable on Scalable Capital**. Global, not US-only. Stocks and ETFs. **No options, leverage or derivatives in v1.**
- **Tradability check:** built from the official instrument lists of the venues Scalable routes to (gettex, Xetra), keyed by ISIN, with a manual override list in the dashboard.
- **US ↔ Frankfurt mapping:** via ISIN. Signals use the primary listing. Prices and P&L use the listing you actually hold, in EUR.
- **Staged rollout (Proposed):**
  - Phases 1–2: holdings + watchlist + a hand-picked list (~50–150 names).
  - Phase 4: full universe (several thousand), scored weekly, not nightly. Daily trend updates only for holdings and watchlist.
  - LLM deep analysis only ever runs on holdings, watchlist and the top-ranked candidates.

## 4. What the agent does

| Cadence | Output |
|---|---|
| **Daily** | News and earnings scan of holdings and watchlist. Email only when something matters: earnings beat or miss, guidance change, sharp move, thesis-breaking news. |
| **Weekly** | Email briefing + dashboard: portfolio health, what changed per holding, risks, and (from Phase 4) top new candidates. |
| **Monthly** | Contribution plan: where the next €500–1k should go (rebalancing with new cash, no tax), plus trim/sell suggestions with the tax impact of each. |
| **On demand** | "Analyze ticker X": one-page report with snowflake, trend, narrative, bull/bear case and verdict. |

Every recommendation includes: action, conviction, reasons, the risk that would invalidate it, **after-tax impact** for sells, and the **turnover/tax drag** it adds.

**Default action is "do nothing".** A trade suggestion must clear its expected fees + tax + a margin of safety, or it isn't shown as a recommendation.

## 5. Portfolio & tax engine
- Import Scalable Capital transaction CSV exports (upload in the dashboard).
- Import Simply Wall St exports for snowflake cross-checks.
- FIFO lot tracking, realized/unrealized P&L in EUR, including FX effects.
- German tax model: 25% Abgeltungsteuer + 5.5% Soli (= 26.375%), **no church tax**, €1,000 Sparerpauschbetrag, separate **Aktienverlusttopf** vs general loss pot, 30% Teilfreistellung for equity ETFs, Vorabpauschale.
- **Reconcile against Scalable's own tax statements.** Scalable withholds the tax; our model must match its numbers. Any mismatch is flagged rather than silently trusted.
- Fees: Scalable PRIME+ model (configurable).
- "What if I sell this?" calculator: tax due and net proceeds before you decide.
- Risk view: position and sector concentration (e.g. how much of the portfolio is really one AI bet), correlation, and drawdown from peak with alert bands at -15% and -25%.

## 6. Proving it works

### Backtest (rules-based layers only)
- Fundamentals + trend on 10–15+ years, in EUR, with fees and tax.
- **Data must be survivorship-bias-free** (delisted companies included) **and point-in-time** (fundamentals as known on that date, not later restatements). If the vendor can't provide both, backtest results are labelled "indicative only" and don't count toward the go/no-go decision.
- Report turnover, tax drag and max drawdown next to return.

### Live evidence
- **Decision journal:** every recommendation and your decision (followed / ignored / modified), scored later. This is how we judge the LLM layer, which can't be backtested honestly.
- **Paper portfolio** running alongside the real one: "what if I had followed the agent 100%."
- **Benchmark portfolio:** the same contributions put into an MSCI World ETF, so the comparison is like for like.
- Be realistic: at a few dozen decisions a year, it takes **years** to separate skill from luck. Early on the journal is a discipline tool, not proof.

### Success and kill criteria (Proposed)
Reviewed every 12 months:

| Result (paper portfolio vs benchmark, after fees, tax **and running cost**) | Action |
|---|---|
| Ahead | Keep the alpha-seeker layers, consider expanding. |
| Roughly level (within ±1%/yr) | Keep running, but no cost increases. |
| Behind for 2 reviews in a row | Switch off picks and timing. Keep the co-pilot (tax, contributions, risk) and cut costs to match. |

## 7. Architecture (personal AWS account, lean)

**Cost principle (Proposed):** nothing runs or costs money when idle. The **total running cost** (AWS + data vendor + LLM) target is **≤ 0.5% of portfolio value per year** (≈ €375/yr today), tracked in the dashboard and enforced with AWS Budgets alarms.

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
    E[Scalable CSV export]
  end
  subgraph AWS
    EB[EventBridge Scheduler] --> JOB[Job Lambdas<br/>container image]
    EB -.weekly / on demand.-> FG[Fargate task<br/>universe scoring, backtests]
    A & B & C & V --> JOB & FG
    JOB & FG --> S3[(S3 data lake<br/>Parquet + DuckDB)]
    S3 --> LLM[Analyst step<br/>Bedrock Claude]
    JOB & FG --> DB[(Aurora Serverless v2 Postgres<br/>auto-pause to zero)]
    LLM --> DB
    API[HTTP API + Lambda<br/>Python FastAPI] --> DB
    WEB[React dashboard<br/>S3 + CloudFront] --> API
    DB --> SES[SES email]
  end
  D & E --> WEB
  U((You)) -->|Cognito login + MFA| WEB
```

- **Jobs:** EventBridge Scheduler → Lambda for daily/weekly jobs. Fargate only for heavy runs (universe scoring, backtests), started on schedule or on demand, never always-on. Step Functions only if job chains outgrow simple Lambda calls.
- **Data lake:** S3 + Parquet, queried with DuckDB inside the jobs (Athena optional).
- **App state:** Aurora Serverless v2 Postgres with auto-pause, so it costs ~nothing between uses. (Fallback if cold starts annoy you: SQLite/DuckDB file on S3 for v1.)
- **LLM:** Amazon Bedrock (Claude). One analyst step with role-specific prompts (news, earnings, filings) and a final synthesis, rather than separate always-on agents. Prompt caching, a per-month token cap, and only holdings/watchlist/top candidates.
- **Backend:** Python (FastAPI on Lambda) behind API Gateway HTTP API.
- **Frontend:** React + TypeScript, hosted on S3 + CloudFront.
- **Auth:** Cognito, single user, MFA. No public unauthenticated endpoints.
- **Email:** Amazon SES.
- **IaC:** AWS CDK in TypeScript, deployed to your **personal** AWS account, eu-central-1 (Frankfurt).

## 8. Data sources (to confirm in Phase 0)
- **Simply Wall St:** export only. Cross-check and import, not the primary feed.
- **Market + fundamentals + earnings + transcripts + news:** paid vendor with global coverage. Candidates: Financial Modeling Prep, EODHD, Finnhub, Polygon.
- **Vendor criteria, in priority order:**
  1. Price fits the cost budget (§7).
  2. Xetra/gettex coverage + ISIN mapping.
  3. Fundamentals history, ideally **point-in-time**.
  4. **Delisted companies** included (survivorship-bias-free).
  5. Earnings transcripts and news.
  6. Licence allows personal use.
- A cheaper vendor for live data + a one-off or separate source for backtest history is allowed if it's cheaper overall.
- **Filings:** SEC EDGAR (free, official) for US companies.
- **Tradability:** official venue instrument lists (gettex, Xetra).

## 9. Dashboard screens
MVP screens ship first. The rest follow the phases.

| # | Screen | Phase |
|---|---|---|
| 1 | **Overview:** value, after-tax P&L, vs benchmark, drawdown, alerts, **running cost vs budget** | 1 |
| 2 | **Holdings:** per position: tax if sold, risk/concentration; snowflake, trend, news verdict and thesis health added as layers land | 1 → 3 |
| 3 | **Monthly plan:** contribution allocation + suggested trims, with tax | 1 |
| 4 | **Uploads & settings:** Scalable and Simply Wall St imports, tradability overrides, alert settings | 1 |
| 5 | **Ticker deep-dive:** full analyst report | 2–3 |
| 6 | **Journal:** recommendations vs your decisions vs outcomes, plus paper and benchmark portfolios | 2 |
| 7 | **Ideas:** full-universe screener + "strong but falling" watchlist with buy triggers | 4 |

## 10. Phases

| Phase | Scope | You get |
|---|---|---|
| 0 | Data feasibility: vendor comparison against §8 criteria and cost budget, tradability list, sample exports parsed | Confirmed data plan, cost estimate, universe size |
| 1 | **Co-pilot.** Lean AWS foundation, portfolio + tax engine (reconciled with Scalable), monthly contribution plan, risk view, dashboard MVP | Your real portfolio after tax vs benchmark, and where to put next month's cash |
| 2 | Fundamentals + trend for holdings/watchlist, "Analyze ticker X", decision journal + paper and benchmark portfolios start | Scores and reports for what you own and follow; evidence starts accumulating |
| 3 | LLM analyst step, daily email alerts, weekly briefing | Alerts and briefings |
| 4 | Full-universe ingestion and screener, backtest (with bias-free data), recommendations | New ideas, with evidence |
| 5 | 12-month review against kill criteria, tuning from journal data | Keep, expand, or slim down |

**Stop point:** Phases 1–2 already deliver most of the value that doesn't depend on beating the market. If time runs short, stopping there is still a success.

## 11. Decisions log
| # | Decision | Status |
|---|---|---|
| 1 | Dashboard: React + TypeScript, built properly; MVP screens first | Decided (MVP split Proposed) |
| 2 | Universe: market cap ≥ €1B, tradable on Scalable, global, stocks + ETFs | Decided |
| 3 | No options/leverage in v1 | Decided |
| 4 | Alerts via email (SES) | Decided |
| 5 | No church tax | Decided |
| 6 | Simply Wall St: export only | Decided |
| 7 | Hosting: personal AWS account. ~~Performance over cost~~ → lean, scale-to-zero | **Proposed change** |
| 8 | Data vendor | Open – Phase 0 |
| 9 | Exact snowflake scoring formula | Open – Phase 2 |
| 10 | Total running cost ≤ 0.5% of portfolio/yr | **Proposed** |
| 11 | Horizon: weeks–months (v0.2) vs months–years. Shorter means more turnover and earlier tax | **Open** – decide before Phase 2 |
| 12 | Universe rollout: staged, full universe weekly from Phase 4 | **Proposed** |
| 13 | Backtest only counts if data is survivorship-bias-free and point-in-time | **Proposed** |
| 14 | Annual review with kill criteria (§6) | **Proposed** |

## 12. Needed from you before Phase 0
- Sample **Scalable transaction CSV** (amounts can be anonymised) and one **Scalable tax statement** for reconciliation.
- Sample **Simply Wall St export** (portfolio or screener).
- Approve or change the **Proposed** items in §11, especially #7 and #10.
- Approval to subscribe to the chosen data vendor once compared.
- Personal **AWS account** + CLI profile name, region eu-central-1. Bedrock model access to Claude enabled in that account.

*Disclaimer: this is a decision-support tool, not financial advice. All decisions stay with you.*
