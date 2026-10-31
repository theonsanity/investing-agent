# Spec: Investing Agent v1

Status: ready-for-agent

Source: `docs/CONCEPT.md` v0.4 (decisions from the grilling session on 2026-10-31).

## Problem Statement

I manage a ~€75k portfolio at Scalable Capital and add €500–1k a month. About 84% is in single stocks, 16% in ETFs. I trade the single stocks actively: I act when a stock moves ±10%, and around earnings reports. The ETFs I only add to.

I'm not sure my approach is working. I don't know whether my ±10% trades and earnings trades beat simply holding, or beat putting the money into an MSCI World ETF, once fees and German tax are counted. I react to price moves without quickly knowing *why* a stock moved or whether the reason for owning it still holds. I miss earnings dates or see results late. I don't see how concentrated my portfolio really is. Before selling, I can't easily see the tax I'd pay and what I'd net. My monthly cash goes wherever feels right, not where it helps the portfolio most.

I want an analyst that watches my whole portfolio, explains what's happening, suggests concrete actions with their after-tax impact, and proves over time whether its suggestions (and my own decisions) actually make more money than the benchmark. I make every decision; it never trades.

## Solution

A personal, single-user web app on my own AWS account, used mostly from my MacBook, with email notifications.

The agent has two jobs, weighted equally:

1. **Co-pilot.** Accurate holdings, after-tax P&L and tax-if-sold under German rules; a monthly plan for new cash; concentration and drawdown warnings; an audit of my past trading.
2. **Alpha seeker.** Fundamentals ("snowflake") score + trend + an LLM reading news, earnings and filings, producing alerts and buy/hold/trim/sell suggestions. It has to prove it beats MSCI World after fees, tax and its own running cost, or its picks are switched off at the annual review.

Success is after-tax return against MSCI World (EUR), subject to a drawdown limit (warning at −15%, hard limit at −25% from peak). Running cost targets ≤ 0.5% of portfolio value a year, with a hard cap of 1%.

Delivered in phases. Phase 1 must be useful on its own:

| Phase | Delivers |
|---|---|
| 0 | Data feasibility: vendor chosen, tradable universe built, sample exports parsed |
| 1 | Co-pilot: portfolio + tax engine, trading audit, monthly plan, risk view, plain ±10% email alerts, dashboard MVP |
| 2 | Fundamentals + trend for holdings/watchlist, "Analyze ticker X", decision journal, paper and benchmark portfolios |
| 3 | Context-rich price alerts, pre-earnings and post-earnings emails, weekly briefing (the daily-use milestone) |
| 4 | Full-universe screener, backtests of belief #1 and #2, recommendations |
| 5 | Annual review against kill criteria, tuning |

## User Stories

### Importing data
1. As the investor, I want to upload my Scalable Capital transaction CSV in the dashboard, so that the agent knows my real holdings without me typing anything.
2. As the investor, I want to upload my full transaction history once, so that the agent can rebuild every lot since I opened the account.
3. As the investor, I want repeated uploads with overlapping date ranges to be de-duplicated, so that I can just export "everything" each time without creating double trades.
4. As the investor, I want the upload to report what it found (new trades, duplicates skipped, rows it couldn't parse), so that I can trust the import.
5. As the investor, I want unparseable rows shown with the reason, so that I can fix or override them instead of silently losing data.
6. As the investor, I want to upload Scalable's tax statements, so that the agent can reconcile its tax figures against what Scalable actually withheld.
7. As the investor, I want to upload Simply Wall St exports, so that I can see their snowflake next to the agent's own score.
8. As the investor, I want a "holdings last updated X days ago" banner when my last upload is older than 7 days, so that I don't act on stale positions.
9. As the investor, I want alert emails to carry a staleness note when holdings are older than 7 days, so that I know the alert may refer to a position I already changed.
10. As the investor, I want dividends, fees, taxes withheld, savings-plan executions, deposits and withdrawals in the CSV handled correctly, so that P&L and cash are right.

### Portfolio and P&L
11. As the investor, I want to see total portfolio value in EUR, so that I know where I stand.
12. As the investor, I want realized and unrealized P&L per position and in total, in EUR and after tax, so that I see what I actually keep.
13. As the investor, I want FX effects separated from price effects for non-EUR stocks, so that I understand whether I made money on the company or on the currency.
14. As the investor, I want prices shown for the listing I actually hold (e.g. gettex/Xetra) in EUR, so that numbers match my Scalable app.
15. As the investor, I want performance against MSCI World and S&P 500 (both in EUR), so that I know whether I'm beating a simple ETF.
16. As the investor, I want the benchmark comparison to use the same contribution dates and amounts as my real deposits, so that the comparison is like for like.
17. As the investor, I want to see drawdown from the portfolio's peak, so that I know how deep I am in a bad stretch.

### Tax
18. As the investor, I want lots tracked FIFO per security, so that tax matches German rules.
19. As the investor, I want tax calculated at 25% Abgeltungsteuer + 5.5% Soli (26.375%) with no church tax, so that numbers match my situation.
20. As the investor, I want the €1,000 Sparerpauschbetrag tracked for the calendar year, including how much is left, so that I can use it fully.
21. As the investor, I want stock losses kept in the Aktienverlusttopf and other losses in the general pot, so that offsets follow the rules.
22. As the investor, I want the 30% Teilfreistellung applied to equity ETFs, so that ETF tax is correct.
23. As the investor, I want the Vorabpauschale estimated for my ETFs, so that I'm not surprised in January.
24. As the investor, I want a "what if I sell this?" calculator for any position and quantity, showing tax due, fees and net proceeds, so that I know the real cost before deciding.
25. As the investor, I want the agent's yearly tax figures reconciled against Scalable's statements, with differences flagged, so that I know when the model is wrong.
26. As the investor, I want order fees configurable (Scalable PRIME+ by default), so that the model stays right if my plan changes.

### Trading audit
27. As the investor, I want every past trade replayed and compared against (a) what holding the position would have given and (b) what the same money in the MSCI World ETF would have given, after fees and tax, so that I learn whether my trading helps.
28. As the investor, I want past trades grouped by trigger type (sold after +10%, bought after −10%, around earnings, other), so that I see which of my habits make money and which cost money.
29. As the investor, I want to tag or correct the trigger type of a past trade, so that the audit reflects what I actually did.
30. As the investor, I want the audit to show the total cost of my trading (fees + tax paid earlier than necessary), so that I see the drag in euros.
31. As the investor, I want the audit result kept as a baseline, so that the agent's later suggestions are measured against my own track record.

### Risk and concentration
32. As the investor, I want to see each position's weight, so that I see where my money really sits.
33. As the investor, I want sector and theme concentration (e.g. how much is really one AI bet), so that I see hidden clustering.
34. As the investor, I want correlation between my holdings, so that I know which positions move together.
35. As the investor, I want warnings (never blocks) when a position exceeds a limit I set (default 10%), so that I notice concentration.
36. As the investor, I want warnings when a sector or theme exceeds a limit I set (default 35%), so that one theme can't sink the portfolio.
37. As the investor, I want an optional minimum ETF-core setting, so that I can set it once the audit shows my risk.
38. As the investor, I want a portfolio drawdown warning at −15% and a hard limit at −25% (configurable), so that a bad stretch is visible early.
39. As the investor, I want the agent to switch to defensive suggestions when the −25% limit is hit (trim weakest scores, favour the ETF core with new cash), so that I don't dig the hole deeper.
40. As the investor, I want a thesis-check alert when a single position is −20% from its peak since purchase (configurable), so that I re-examine losers deliberately.

### Monthly plan
41. As the investor, I want a monthly plan for my next €500–1k, so that new cash goes where it helps most.
42. As the investor, I want the plan to suggest the split between ETFs and single stocks, with reasons based on concentration, drawdown status and my audit, so that I don't have to guess.
43. As the investor, I want the plan to name which ETFs and stocks to add to, so that it's actionable.
44. As the investor, I want the plan to prefer rebalancing with new cash over selling, so that I avoid unnecessary tax.
45. As the investor, I want trim/sell suggestions in the plan to show their tax impact, so that I can judge them.
46. As the investor, I want to override the plan's split and picks, so that the final decision is mine.

### Price alerts
47. As the investor, I want an email when a holding or watchlist stock moves ±10% (Phase 1: plain alert), so that I'm covered from week one.
48. As the investor, I want the ±10% threshold configurable per stock, so that volatile stocks don't spam me.
49. As the investor, I want to choose the reference for the move (previous close, or my entry price), so that alerts match how I think.
50. As the investor, I want price alerts (Phase 3) to explain *why* the stock moved (company news, earnings, sector or whole-market move), so that I don't react to noise.
51. As the investor, I want each price alert to say whether the thesis still holds and suggest hold / add / trim / sell with the tax impact, so that I can decide quickly.
52. As the investor, I want alerts only when something matters, so that I keep reading them.

### Earnings
53. As the investor, I want an earnings calendar for my holdings and watchlist, so that I know what's coming.
54. As the investor, I want an email 2 days before each earnings date, so that I'm prepared.
55. As the investor, I want the pre-earnings email to show date and time in CET and whether it's before the US open or after the close, so that I know when to watch.
56. As the investor, I want the pre-earnings email to show consensus EPS and revenue and last quarter's result, so that I know the bar.
57. As the investor, I want the pre-earnings email to list the 2–3 metrics or guidance points that matter most for this company's thesis, so that I know what to look for.
58. As the investor, I want the pre-earnings email to show my position size, unrealized P&L and tax-if-sold-now, so that I know what's at stake.
59. As the investor, I want the pre-earnings email to show the stock's typical move on past earnings days, so that I can size my expectations.
60. As the investor, I want companies reporting in the same week grouped into one pre-earnings email, so that I don't get flooded.
61. As the investor, I want a post-earnings email within ~15–30 minutes of the release during gettex trading hours, so that I can act the same day or evening.
62. As the investor, I want the post-earnings email to compare results and guidance against consensus and state beat or miss, so that I see the outcome at a glance.
63. As the investor, I want every miss classified as temporary (one-off, timing, FX), guidance cut, or thesis-breaking, so that I don't sell a strong company on noise.
64. As the investor, I want the post-earnings email to include the price reaction and a suggested action with tax, so that I can act.
65. As the investor, I want a deeper follow-up email once the earnings call transcript is available, so that I get management's commentary too.
66. As the investor, I want "buy the overreaction" suggestions on temporary misses only once the backtest has shown that pattern pays, so that I'm not acting on an untested belief.

### Analysis and scoring
67. As the investor, I want a 5-axis fundamentals score (value, growth, past performance, health, dividends) for each holding and watchlist stock, so that I see quality at a glance.
68. As the investor, I want the agent's score shown next to the Simply Wall St snowflake, so that I can spot disagreements.
69. As the investor, I want weak fundamentals to rule a stock out of buy suggestions regardless of story, so that I don't buy hype.
70. As the investor, I want a trend/momentum status for each stock, so that I don't buy into a falling knife.
71. As the investor, I want strong-fundamentals stocks in a downtrend put on a watchlist with a "buy when trend turns" trigger, so that I'm told when timing improves.
72. As the investor, I want an on-demand "Analyze ticker X" report with score, trend, narrative, bull and bear case and a verdict, so that I can evaluate any idea in one page.
73. As the investor, I want to add and remove stocks from my watchlist, so that the agent watches what I'm interested in.
74. As the investor, I want a weekly briefing email and dashboard view covering portfolio health, what changed per holding, risks and (from Phase 4) top new candidates, so that I get the big picture once a week.

### Recommendations
75. As the investor, I want every recommendation to state action, conviction, reasons and the risk that would invalidate it, so that I can judge it.
76. As the investor, I want every recommendation to show its cost of trading (fees + tax realized now + upside given up by selling a winner early), so that I see the true hurdle.
77. As the investor, I want "do nothing" to be the default and trades only suggested when they clear fees, tax and a safety margin, so that the agent doesn't churn my portfolio.
78. As the investor, I want a holding horizon of weeks to months supported without a minimum holding period, so that the agent fits how I trade.

### Universe and screener (Phase 4)
79. As the investor, I want the universe to be every company with market cap ≥ €1B tradable on Scalable, globally, plus ETFs, so that I see all realistic options.
80. As the investor, I want tradability built from gettex/Xetra instrument lists keyed by ISIN, with a manual override list, so that I'm never shown something I can't buy.
81. As the investor, I want US and Frankfurt listings mapped via ISIN, so that signals use the primary listing and P&L uses mine.
82. As the investor, I want a screener over the universe ranked by composite score, so that I find new candidates.
83. As the investor, I want the universe scored weekly, so that costs stay within budget.

### Evidence and accountability
84. As the investor, I want every recommendation logged in a decision journal, so that it can be scored later.
85. As the investor, I want my uploaded trades automatically matched to the recommendation they answer (same stock and direction, within ~5 trading days), so that I don't have to log by hand.
86. As the investor, I want unmatched trades logged as my own ideas, so that I can compare my ideas against the agent's.
87. As the investor, I want to mark a recommendation "ignored" or "modified" with one click and an optional note, so that the journal is complete.
88. As the investor, I want a paper portfolio that follows the agent 100%, so that I see what following it would have given.
89. As the investor, I want a benchmark portfolio with my exact contributions in MSCI World, so that all three (real, paper, benchmark) are comparable.
90. As the investor, I want backtests of belief #1 (quality dips recover) and belief #2 (quality stocks with a temporary earnings miss recover), so that rules are tuned to evidence.
91. As the investor, I want backtests marked "indicative only" unless the data includes delisted companies and uses fundamentals as known at the time, so that I'm not fooled by bias.
92. As the investor, I want backtests to report turnover, tax drag and max drawdown next to return, so that I see the full picture.
93. As the investor, I want a 12-month review comparing paper vs benchmark after fees, tax and running cost, applying the kill criteria, so that the alpha seeker earns its keep or gets switched off.

### Cost
94. As the investor, I want running cost (AWS + data vendor + LLM) shown on the overview against the 0.5% target and 1% cap, so that I see what the tool costs me.
95. As the investor, I want an alarm when cost approaches the target and the cap, so that it can't drift.
96. As the investor, I want the LLM capped by a monthly token budget, so that a news-heavy month can't blow the budget.

### Access and security
97. As the investor, I want a single-user login with MFA, so that nobody else sees my finances.
98. As the investor, I want no unauthenticated endpoints, so that my data isn't exposed.
99. As the investor, I want everything in my personal AWS account in eu-central-1, so that the data stays mine and in the EU.

### GUI
100. As the investor, I want a desktop web app with an overview, holdings, monthly plan, uploads & settings, ticker deep-dive, journal and ideas screens, so that I can work comfortably from my MacBook.
101. As the investor, I want snowflake radar charts and price/trend charts, so that I can read stocks visually.
102. As the investor, I want every alert email to link to the relevant screen, so that I can go from alert to detail in one click.
103. As the investor, I want all thresholds (alert %, concentration limits, drawdown bands, fees) editable in settings, so that I can tune the agent.

## Implementation Decisions

### Modules
- **Transaction import.** Parses Scalable CSV and tax statements into normalized transactions; de-duplicates; reports parse errors. Interface: upload → import result (new, duplicate, rejected with reasons).
- **Tax engine (deep module).** Pure, no I/O. Given normalized transactions, prices and FX rates, it produces lots (FIFO), realized/unrealized P&L in EUR, loss pots, Sparerpauschbetrag usage, Teilfreistellung, Vorabpauschale estimate, and a "sell X of Y at price P" simulation (tax, fees, net). Fees and rates are configuration. This is the only module with its own test seam.
- **Portfolio service.** Holdings, valuation, P&L, drawdown, concentration, correlation, staleness. Uses the tax engine.
- **Benchmark & paper portfolios.** Replays my contribution dates into the benchmark; replays recommendations into the paper portfolio.
- **Trading audit.** Replays history per trade against hold and benchmark counterfactuals, grouped by trigger type.
- **Market data gateway.** One interface over the chosen vendor: prices, FX, fundamentals, earnings calendar and results, consensus, transcripts, news, instrument metadata (ISIN, listings). The vendor is chosen in Phase 0; the rest of the system depends only on this interface.
- **Universe & tradability.** Builds the tradable set from gettex/Xetra lists by ISIN, plus manual overrides; maps listings.
- **Scoring.** 5-axis fundamentals score and trend status. Exact formula decided in Phase 2.
- **LLM analyst.** One interface: given a structured context (company, event, fundamentals, my position), it returns a structured verdict (what changed, thesis status, miss classification, suggested action, reasons, invalidation risk). Role-specific prompts (news, earnings, filings) plus a synthesis step. Enforces the monthly token cap.
- **Recommendation engine.** Combines score, trend, analyst verdict, portfolio limits and cost of trading; applies the "do nothing unless it clears the hurdle" rule; produces recommendations and the monthly plan.
- **Alerting.** Price alerts, pre-earnings, post-earnings, follow-up, weekly briefing. Decides *when* and *what* to send; delegates delivery to the email sender.
- **Journal.** Stores recommendations and decisions; auto-matches imported trades; supports manual marking.
- **Backtester.** Runs belief #1 and #2 and rule variants on historical data; labels results by data quality.
- **Cost tracker.** Reads AWS cost, vendor cost (config) and LLM usage; compares against target and cap.
- **API.** Python FastAPI, the only entry for the GUI.
- **Web app.** React + TypeScript, desktop-first.

### External dependencies behind interfaces
Market data, LLM, email sender and clock are each an interface with a production implementation (vendor API, Bedrock Claude, SES, system clock) and a fake. No module calls a vendor SDK directly except its adapter.

### Architecture
- AWS CDK (TypeScript), personal account, eu-central-1.
- EventBridge Scheduler → Lambda (container image) for daily/weekly jobs and the earnings poller. Fargate only for universe scoring and backtests, never always-on. Step Functions only if job chains outgrow simple invocations.
- S3 + Parquet data lake, queried with DuckDB.
- Aurora Serverless v2 Postgres with auto-pause for app state (portfolio, lots, scores, recommendations, journal, settings).
- API Gateway HTTP API + Lambda for the backend; S3 + CloudFront for the web app.
- Cognito, single user, MFA.
- SES for email.
- AWS Budgets alarms at 0.5% and 1% of portfolio value per year.

### Specific behaviours
- **Earnings poller:** driven by the earnings calendar; around expected release times for holdings and watchlist it polls the market data gateway until results appear, then runs the analyst and sends the post-earnings email. Target: email within 15–30 min of release, during gettex hours. A transcript poller sends the follow-up when the transcript appears.
- **Pre-earnings email:** sent 2 calendar days before the earnings date; same-week reports combined.
- **Journal auto-match:** same ISIN and direction, within ~5 trading days after the recommendation; otherwise "own idea".
- **Staleness:** last upload > 7 days → banner + note in emails.
- **Cost of trading** on every recommendation: fees + tax realized now + upside given up by selling early.
- **Defensive mode** when the portfolio is at or beyond the drawdown hard limit.

### Data vendor criteria (Phase 0)
Fits the cost budget; Xetra/gettex coverage and ISIN mapping; earnings results available within minutes of release; fundamentals history, ideally as known at each date; delisted companies included; transcripts and news; licence allows personal use. A separate historical source for backtests is allowed if cheaper overall.

### Open decisions
- Data vendor (Phase 0).
- Exact snowflake scoring formula (Phase 2).

## Testing Decisions

### What makes a good test
- Tests exercise external behaviour only: what the API returns, what emails the fake sender recorded, what the tax engine outputs for given inputs. No assertions on internal calls, table layouts or private functions.
- Tests read as scenarios in domain language: "given these Scalable transactions and this earnings result at 22:05 CET, the investor gets an email by 22:30 saying 'temporary miss, hold'".
- Time is controlled through the fake clock; nothing sleeps or depends on the real date.
- External services are faked at their interfaces, never mocked deeper inside.

### Seam A: backend application boundary (primary)
- Tests call the HTTP API and the scheduled-job entry points in-process.
- Fakes: market data gateway, LLM analyst (fixed structured responses), email sender (records messages), clock.
- Real Postgres (container) and real DuckDB/Parquet.
- Covers: import and de-duplication, holdings and P&L, staleness, trading audit, concentration and drawdown warnings, monthly plan, price alerts, pre-/post-earnings emails and timing, journal matching, paper/benchmark portfolios, cost tracking.

### Seam B: tax engine interface
- Table-driven tests: transactions + prices + FX in → tax figures out.
- Cases: FIFO across partial sells; Aktienverlusttopf vs general pot; Sparerpauschbetrag usage and reset per year; Teilfreistellung; Vorabpauschale; FX gains on non-EUR stocks; dividends with withholding tax; fees.
- Reconciliation cases built from real (anonymised) Scalable tax statements as golden files.

### Not tested at first
- The web app has no own seam initially; its data is covered through seam A. One or two Playwright smoke tests may be added in Phase 3.
- CDK infrastructure is checked by synth/snapshot only, not behaviour tests.
- LLM prompt quality is judged through the decision journal, not unit tests.

### Prior art
None: the repository has no code yet. The first seam A and seam B tests set the pattern for the rest.

## Out of Scope
- Placing trades or any connection to Scalable that can act on the account.
- Options, leverage and derivatives.
- Mobile app, PWA and push notifications (email only for now).
- Pre-earnings positioning suggestions (trading *ahead* of a report).
- Multiple users or sharing.
- Church tax; tax rules outside Germany.
- Simply Wall St as a live data feed (export import only).
- Nightly full-universe scoring (weekly only).
- Personalised financial advice: this is a decision-support tool; all decisions stay with the investor.

## Further Notes
- Phase 1 is a valid stopping point: the co-pilot and trading audit deliver value even if the alpha seeker never beats the benchmark.
- Kill criteria at each 12-month review (paper vs benchmark, after fees, tax and running cost): ahead → keep/expand; within ±1%/yr → keep, no cost increases; behind two reviews in a row → switch off picks and timing, keep the co-pilot, cut costs.
- Belief #1: "strong snowflake stocks that drop come back". Belief #2: "quality stocks with a temporary earnings miss recover". Both tested before trusted.
- Needed from the investor before Phase 0: sample Scalable transaction CSV and tax statement, sample Simply Wall St export, AWS account + CLI profile with Bedrock Claude access in eu-central-1, approval to subscribe to the chosen vendor.
- `docs/CONCEPT.md` v0.4 is the product overview and matches this spec.
