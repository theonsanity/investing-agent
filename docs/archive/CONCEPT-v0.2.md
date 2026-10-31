# Investing Agent – Concept v0.2

## 1. Goal
A personal investment guide that watches the whole portfolio (~€75k, plus €500–1k per month), reads the market the way a diligent analyst would, and proposes concrete actions. **You make every decision.** The agent never places trades.

Horizon: weeks to months. Success is measured in EUR, **after fees and German tax**, against an honest benchmark (MSCI World and S&P 500, both in EUR).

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

- **Layer 1 – Fundamentals.** A gate and a score. We compute our own snowflake-style 5-axis score from raw data for the full universe. Simply Wall St exports are imported as a cross-check and shown side by side. Weak fundamentals rule a stock out, however good its story.
- **Layer 2 – Momentum/trend.** Decides *timing*. Strong fundamentals in a downtrend go on the watchlist with a "buy when trend turns" trigger, so we don't catch a falling knife.
- **Layer 3 – Narrative.** The LLM reads news, earnings reports, transcripts and filings, and answers "what changed, and does it break the thesis?"

### Belief we will test, not assume
> "Strong snowflake stocks that drop come back soon."

Quality companies do recover more often than weak ones, but "soon" can mean years, and some turn into value traps. The backtest will measure how often, and how fast, high-quality dip buys actually recovered. The rule then gets tuned to the data.

## 3. Universe
- **Rule:** every company with **market cap ≥ €1B equivalent** that is **tradable on Scalable Capital**. Global, not US-only.
- **Instruments:** single stocks and ETFs. **No options, leverage or derivatives in v1.**
- **Tradability check:** Scalable has no public instrument list. Plan: build the list from the official tradable-instrument lists of the venues Scalable routes to (gettex, Xetra), keyed by ISIN. Verified in Phase 0, with a manual override list in the dashboard.
- **US ↔ Frankfurt mapping:** via ISIN. Signals are computed on the primary listing (deepest history and liquidity). Prices and P&L are shown for the listing you actually hold, in EUR.
- **Scale:** several thousand companies. Fundamentals and trend are scored for all of them nightly. The expensive LLM deep analysis runs only on holdings, watchlist and the top-ranked candidates.

## 4. What the agent does

| Cadence | Output |
|---|---|
| **Daily** | News and earnings scan of holdings and watchlist. Email alerts only when something matters: earnings beat or miss, guidance change, sharp move, thesis-breaking news. |
| **Weekly** | Email briefing + dashboard: portfolio health, what changed per holding, top new candidates, risks. |
| **Monthly** | Contribution plan: where the next €500–1k should go (tax-free rebalancing via new cash), plus trim/sell suggestions with the tax impact of each. |
| **On demand** | "Analyze ticker X": full one-page report with snowflake, trend, narrative, bull/bear case and verdict. |

Every recommendation includes: action, conviction, reasons, the risk that would invalidate it, and **after-tax impact** for sells.

## 5. Portfolio & tax engine
- Import Scalable Capital transaction CSV exports (upload in the dashboard).
- Import Simply Wall St exports (upload in the dashboard) for snowflake cross-checks.
- FIFO lot tracking, realized/unrealized P&L in EUR, including FX effects.
- German tax model: 25% Abgeltungsteuer + 5.5% Soli (= 26.375%), **no church tax**, €1,000 Sparerpauschbetrag, separate **Aktienverlusttopf** vs general loss pot, 30% Teilfreistellung for equity ETFs, Vorabpauschale.
- Fees: Scalable PRIME+ model (order fees configurable in case the plan changes).
- "What if I sell this?" calculator: shows the tax due and the net proceeds before you decide.
- Risk view: position and sector concentration (e.g. how much of the portfolio is really one AI bet), correlation, and drawdown from peak with alert bands at -15% and -25%.

## 6. Proving it works
- **Backtest** the rules-based layers (fundamentals + trend) on 10–15+ years of data, in EUR, with fees and tax.
- **Decision journal:** every recommendation and your decision (followed / ignored / modified) is logged and scored later. This is how we judge the LLM layer, which can't be backtested honestly.
- **Paper portfolio** running alongside the real one: "what if I had followed the agent 100%."

## 7. Architecture (personal AWS account, performance first)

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
    EB[EventBridge schedules] --> ING[Ingestion jobs<br/>Step Functions + Lambda / Fargate]
    A & B & C & V --> ING
    ING --> S3[(S3 data lake<br/>Parquet)]
    S3 --> SC[Scoring engine<br/>fundamentals + trend]
    S3 --> LLM[Analyst agents<br/>Bedrock Claude]
    SC --> DB[(RDS Postgres<br/>portfolio, scores, journal)]
    LLM --> DB
    API[API Gateway + Lambda<br/>Python FastAPI] --> DB
    WEB[React dashboard<br/>S3 + CloudFront] --> API
    DB --> SES[SES email alerts]
  end
  D & E --> WEB
  U((You)) -->|Cognito login| WEB
```

- **Pipelines:** EventBridge schedules → Step Functions orchestrating Lambda (short jobs) and Fargate (heavy universe-wide scoring and backtests).
- **Data lake:** S3 + Parquet, queried with DuckDB/Athena.
- **App state:** RDS Postgres (portfolio, lots, scores, recommendations, journal).
- **LLM:** Amazon Bedrock (Claude) with specialist agents: news analyst, earnings analyst, filings reader, portfolio strategist. A final step combines their views.
- **Backend:** Python (FastAPI on Lambda) for API, data and scoring.
- **Frontend:** React + TypeScript, built properly: snowflake radar charts, price/trend charts, tables, upload flows. Hosted on S3 + CloudFront.
- **Auth:** Cognito, single user, MFA. No public unauthenticated endpoints.
- **Email:** Amazon SES.
- **IaC:** AWS CDK in TypeScript, deployed to your **personal** AWS account (not the company sandbox).

## 8. Data sources (to confirm in Phase 0)
- **Simply Wall St:** export only (confirmed). Used as cross-check and import, not as the primary data feed.
- **Market + fundamentals + earnings + transcripts + news:** paid vendor with global coverage. Candidates: Financial Modeling Prep, EODHD, Finnhub, Polygon. Criteria: global fundamentals history, Xetra/gettex coverage, earnings transcripts, news, ISIN mapping, licence for personal use.
- **Filings:** SEC EDGAR (free, official) for US companies.
- **Tradability:** official venue instrument lists (gettex, Xetra).

## 9. Dashboard screens
1. **Overview:** value, after-tax P&L, vs benchmark, drawdown, alerts.
2. **Holdings:** per position: snowflake, trend status, latest news verdict, thesis health, tax if sold.
3. **Ideas:** screener over the full universe, ranked by composite score, plus the "strong but falling" watchlist with buy triggers.
4. **Ticker deep-dive:** full analyst report.
5. **Monthly plan:** contribution allocation + suggested trims, with tax.
6. **Journal:** recommendations vs your decisions vs outcomes.
7. **Uploads & settings:** Scalable and Simply Wall St imports, tradability overrides, alert settings.

## 10. Phases
| Phase | Scope | You get |
|---|---|---|
| 0 | Data feasibility: vendor comparison, Scalable tradability list, sample exports parsed | Confirmed data plan + universe size |
| 1 | AWS foundation (CDK, Cognito, Postgres, S3), portfolio + tax engine, dashboard skeleton | Your real portfolio, after-tax, vs benchmark |
| 2 | Universe ingestion, fundamental scoring, trend, screener | Snowflake-style scores for holdings and universe |
| 3 | LLM analysts: news, earnings, filings + daily email alerts + weekly briefing | Daily alerts and weekly briefing |
| 4 | Recommendations, monthly plan, backtest, journal, paper portfolio | Actionable guidance with evidence |
| 5 | Hardening, tuning from journal data | Evolving system |

## 11. Decisions log
| # | Decision | Status |
|---|---|---|
| 1 | Dashboard: React + TypeScript, built properly | Decided |
| 2 | Universe: market cap ≥ €1B, tradable on Scalable, global, stocks + ETFs | Decided |
| 3 | No options/leverage in v1 | Decided |
| 4 | Alerts via email (SES) | Decided |
| 5 | No church tax | Decided |
| 6 | Simply Wall St: export only | Decided |
| 7 | Hosting: personal AWS account, performance over cost | Decided |
| 8 | Data vendor | Open – Phase 0 |
| 9 | Exact snowflake scoring formula | Open – Phase 2 |

## 12. Needed from you before Phase 0
- Sample **Scalable transaction CSV** (amounts can be anonymised).
- Sample **Simply Wall St export** (portfolio or screener).
- Approval to subscribe to the chosen data vendor once compared.
- Personal **AWS account** + CLI profile name, and the region (proposal: eu-central-1 Frankfurt). Bedrock model access to Claude enabled in that account.

*Disclaimer: this is a decision-support tool, not financial advice. All decisions stay with you.*
