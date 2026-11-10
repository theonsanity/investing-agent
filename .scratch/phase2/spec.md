# Phase 2: SWS data, a weekly best-30 watchlist, and loose ends

Status: tasks 1 and 2 done and deployed (2026-11-10); task 3 fixed and committed, not deployed; task 4 is the user's.
Task 2 decisions: rule C, fill order by `rank`, nothing leaves the app watchlist until Done.
Built as `/sws/watchlist`, `/sws/watchlist.csv`, `/sws/watchlist/imported` (`scoring.py`);
tests in `backend/tests/api/test_sws_watchlist.py`. Merged into `main`.

## Where things stand

### Done and live (deployed, pushed: commit 858c780)
- The rules app: 12 rules, roles from the score, valuation signal, live checks, Scores, Ideas, Rules tab.
- "SWS Ideas portfolio" reminder (`scoring.py`, `/sws/ideas`, `/sws/ideas.csv`, `/sws/ideas/imported`):
  exports weekly changes to the ideas list as an SWS trade file and reminds on Today and Ideas.
  **This targets the 4️⃣ Ideas portfolio, which the user will delete** (SWS plan allows 3
  portfolios; its export comes out empty). Task 2 below repoints it.

### Built and tested locally, committed (not pushed), NOT deployed
The user said "not yet" to deploying. Do not deploy or push until the user asks.
Files in that commit:
- `backend/src/investing_agent/sws_export.py` (new): parses SWS portfolio holdings CSVs,
  matches rows to ISINs by company name (`words`, `_same`, `_overlap`, `match`), `load`,
  `rank_bonus`, `view` (SWS next to the analysts).
- `backend/src/investing_agent/store.py`: new table `sws_snapshot` (isin, pulled_on, symbol,
  company, data JSON). Created by `metadata.create_all` at startup (aws.py, dev.py).
- `backend/src/investing_agent/inputs.py`: `POST /inputs/sws/export` (multi-file), and
  `sws_export` summary in `GET /inputs`. For held tickers it also writes `sws_values` rows
  (discount, growth, health, future score, profitable), which the rules and signals use.
- `backend/src/investing_agent/app.py`: `/review` positions get `sws`, `analyst_discount_pct`,
  `disagree`.
- `backend/src/investing_agent/scoring.py`: `/scores` rows get the same plus `rank`,
  `rank_bonus`, `rank_source`.
- `backend/tests/api/test_sws_export.py` (new, 3 tests).
- Frontend: `api.ts` types, `screens/SecondOpinion.tsx` (new), Scores (`Analyze.tsx`: Rank,
  SWS, Below fair value columns + legend), Holdings tooltip with both views and ⚠, Inputs
  "Simply Wall St export" upload section.
- Verified: 144 tests pass, mypy clean, local app works with the user's real exports
  (`~/Downloads/holdings-2026-11-10*.csv`; 82 of 82 companies matched against production names).

## Tasks

### 1. Ship the SWS export features (only when the user says "deploy and push")
- `cd infra && npm run build:lambda && npm run build:web`
- `npx cdk deploy --profile account-891377052501 --require-approval never`
- Commit on `rules-agent` with a message in the repo's style, push.
- After deploy, tell the user to upload the three SWS CSVs once on Inputs.
- Done when: `/inputs` shows `sws_export.companies` > 0 in production after the user's upload.

### 2. Repoint the weekly SWS reminder at 3️⃣ Watchlist (needs the user's decision first)
The user wants 3️⃣ Watchlist (max 30 holdings in SWS) to hold "the best 30" and be updated
weekly from the ideas list. Open questions put to the user, unanswered:
- A: mirror the app watchlist only; B: rebuild best 30 weekly from scratch;
  C (recommended): watched stocks stay while they qualify, failing ones leave, empty slots
  fill from the ideas.
- Qualify = quality gate passed, universe score (`instruments.total`) ≥ 21, trend not down.
  Fill order: total desc, trend (up > sideways), market cap; max 6 per sector.
  Consider using the new `rank` (score + SWS valuation bonus) for ordering.
- Who confirms: suggested that nothing leaves the app watchlist until the user presses Done.
- The current 30 (both the app watchlist and SWS 3️⃣ Watchlist) were picked by hand with this
  rule plus an AI tilt (Teradyne, SAP, Adobe replaced Tapestry, New Oriental, Yum China).
  Seed the "already in SWS" state with these 30 so the first reminder is empty.
- Replace the Ideas-portfolio wording in `Ideas.tsx` (`SwsSync`, `SwsReminder`) and `Today.tsx`.
- Prices in the trade file: SWS seems to read prices in the listing's currency (mostly USD for
  US listings). Today the file writes EUR closes, so export the listing currency instead.
- Done when: a weekly file of 1-share buys/sells for 3️⃣ Watchlist downloads from Ideas, the
  reminder clears on Done, tests cover keep / drop / fill, and the user has confirmed the rule.

### 3. Scores screen times out in production (user said "not now"; ask before doing)
`/scores` hits the API Lambda's 29 s limit when newly watched stocks have no stored price history:
`StoredMarket._get` fetches each missing series from Yahoo during the request.
Fix: include the watchlist in the nightly `refresh-market` job (`app.py`) and fetch closes for
watched ISINs in `refresh-fundamentals` (`scoring.py`). Retrying `/scores` also fills the cache.

### 4. Delete the 4️⃣ Ideas portfolio in SWS (the user said it will be removed; confirm who does it)

## How to work here
- Backend: `cd backend && uv run pytest -q && uv run mypy src tests`. Local dev: `.claude/launch.json`
  (api on 8000 with pgserver in `backend/.data`, web on 5173).
- Production data via the RDS Data API (`aws rds-data execute-statement`, region eu-central-1,
  profile `account-891377052501`; cluster and secret ARNs are in the API Lambda's environment).
  Aurora auto-pauses: retry on `DatabaseResumingException`.
- Jobs: invoke the Jobs Lambda with `{"jobs": ["refresh-fundamentals"]}` etc.
- Never enter credentials; the live app is behind Cognito with MFA (the user's).
- Scalable's CSV is the only source of truth for what is held. Ignore share counts in SWS files.

## Simply Wall St (browser) gotchas, if you drive it in Chrome
- 3 portfolios max on the user's plan; 30 holdings max per portfolio. The 1️⃣/2️⃣ portfolios use
  holdings mode; 3️⃣ Watchlist and 4️⃣ use transaction mode (1-share dummy buys).
- "Edit all holdings" saves the whole list from a possibly stale copy and has reverted edits.
  Prefer per-row "Remove holding" (confirm button text is "Remove <TICKER>"), and transactions
  via Add transaction → "Click here" → Import file (CSV: ISIN, Transaction type, Date DD/MM/YYYY,
  Shares, Price). SWS maps ISINs to its own listing and expects the price in that listing's currency.
- Portfolio pages can show stale data for a while after a save; reload before judging.
- Portfolio ids: 1️⃣ A-M `7b63d75a-17c4-4def-a6cf-e5dc56397cc6`, 2️⃣ M-Z
  `b655f123-0760-4a7f-9fb7-9f5e127d1505`, 3️⃣ Watchlist `cff47a19-9eda-47e4-bfb3-10f7f4921cbf`,
  4️⃣ Ideas `231528cf-c86e-4a2c-bfa4-47834737c7d3`.
- Investment framing: present research and rule checks, never personalised buy advice.
