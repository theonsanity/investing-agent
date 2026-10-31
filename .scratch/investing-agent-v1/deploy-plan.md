# Deployment plan: AWS account 891377052501 (eu-central-1)

Status: deployed 2026-11-01 — https://d12ghawc7agp60.cloudfront.net/ (stack InvestingAgent, user pool eu-central-1_RTOj6nWjC)

Deploy notes: the SES identity for the alert address already existed and is referenced, not created; the Data API caps statements at 65,536 characters, so price rows are written in batches of 250. Smoke test passed: jobs Lambda ran refresh-market and price-alerts through the Data API; the API answers 401 without a token.

## 1. What I found (read-only checks, 2026-10-31)

| Check | Result |
|---|---|
| Local profile | `account-891377052501` → IAM user `o.demir`, **AdministratorAccess** |
| CDK | Bootstrapped in eu-central-1 (`CDKToolkit` stack exists); CDK CLI 2.156 on this Mac (warns that Node 20 is end-of-life) |
| Existing stacks | FinOps Tagging Accelerator, tag enforcement, poc-tracker (3 stacks), FinOps-Janitor-PoC, FOCUS / Cloud Intelligence Dashboards, ScrumSense |
| Organization | **Member of an AWS Organization** (management account 758715959923) |
| Tag rule | Config rule `FinOpsAccelerator-required-tags`: every resource needs **CostCentre, Environment, Team, Project**; the remediator notifies `o.demir@reply.de` and auto-tags |
| Budget | "PoC Spending": USD 5 per **day** |
| Spend Oct 2026 | USD 5.46 |
| SES | Sandbox (can only send to verified addresses, which is fine for one user) |
| Databases | None |
| Docker | Not installed. The plan avoids it (zip-packaged Lambdas built with `uv`) |

⚠️ **The concept says "personal AWS account (not the company sandbox)" (decision #7).** This account sits in an organization with Storm Reply FinOps tooling and sends compliance mails to your work address. Your full transaction history and tax data would live here, and the org's admins could in principle see it. Please confirm this is the account you want (§6, decision A).

### Update 2026-11-01
Between 23:34 and 00:00 Berlin time on 31 Oct, almost every other stack in the account was deleted (not by this project; all its checks were read-only): CDKToolkit, tag enforcement, FinOps janitor, poc-tracker, CID dashboards. Only ScrumSense-v1 remains. So:
- **CDK must be bootstrapped again** (`cdk bootstrap`) before the first deploy.
- The tag rule is gone, but the stack keeps the four tags anyway (they cost nothing and make cost reports clean).

## 2. Target architecture

```
                    you (MacBook)
                         │  HTTPS, Cognito login + MFA
                         ▼
               CloudFront (one domain)
                ├── /*      → S3 bucket (React app, private, OAC)
                └── /api/*  → API Gateway HTTP API ──JWT check (Cognito)──► Lambda "api"
                                                                         (FastAPI via Mangum)
   EventBridge Scheduler                                                      │
    ├── 22:30 CET Mon–Fri → Lambda "jobs": refresh prices, then price alerts ─┤
    └── Sun 03:00        → Lambda "jobs": refresh sectors / earnings dates    │
                                                                              ▼
                                                   Aurora Serverless v2 PostgreSQL
                                                   (auto-pause to 0 ACU, RDS Data API,
                                                    no VPC/NAT needed by Lambdas)
   Lambda "jobs" ──► Amazon SES ──► your inbox
   Secrets Manager: DB credentials · SEC contact email (config)
   AWS Budgets: alarms at €30 and €60 per month (0.5% / 1% of the portfolio per year)
```

Why these choices:
- **No NAT gateway.** Lambdas need the internet (Yahoo, OpenFIGI, SEC, ECB). Putting them in a VPC to reach a normal database would need a NAT gateway at about €35 a month, more than the whole budget. The RDS Data API lets Lambdas outside a VPC talk to Aurora over HTTPS with IAM. The database has no public endpoint.
- **Auto-pause to zero.** Aurora Serverless v2 pauses after inactivity and costs only storage while paused. The first request after a pause waits roughly 15 seconds while it resumes.
- **Prices stored in Postgres, refreshed by a nightly job.** Today the first load fetches about 100 price histories and takes 3–5 minutes. API Gateway cuts requests at 30 seconds, so screens must read stored prices. The nightly job does the slow fetching (Lambda allows 15 minutes). This also solves the slow-first-load problem locally.
- **One CloudFront domain** for app and API, so no CORS. The default `*.cloudfront.net` name for now; your own domain later if you want.
- **Zip Lambdas, no Docker.** `uv pip install --python-platform aarch64-manylinux2014` builds Linux ARM wheels on the Mac. numpy, pandas and yfinance fit the 250 MB limit, with a layer if needed.

## 3. Estimated running cost (per month)

| Item | Estimate |
|---|---|
| Aurora Serverless v2: storage (~1 GB) + ~1–2 h/day active at 0.5 ACU | €3–6 |
| Lambda, API Gateway, Scheduler, CloudFront, S3 | ~€0 (free tier / cents) |
| Secrets Manager (2 secrets) | €0.80 |
| SES (≈30 mails) | ~€0 |
| Cognito (1 user, no advanced security) | €0 |
| **Total** | **≈ €5–8 per month**, well inside the €30 target |

## 4. Code changes needed before deploying (TDD as before)

1. **Price store:** tables for daily closes, tickers, earnings dates and sectors. A `StoredMarket` reads from Postgres; a `refresh_market_data` job fills them from `YahooMarket`. Seam A tests with the fake market.
2. **Configuration from the environment:** database (Data API ARNs or local URL), SEC contact email, alert recipient. No more hard-coded local paths.
3. **Lambda entry points:** `api` (Mangum around `create_app`) and `jobs` (refresh, then price alerts).
4. **SES sender** implementing `EmailSender`.
5. **Data API engine:** SQLAlchemy over the Data API (`sqlalchemy-aurora-data-api`). A short spike first, because the upsert (`ON CONFLICT … RETURNING`) and numeric types must work through it. **Fallback if it doesn't:** Lambdas in a VPC with VPC endpoints for AWS services only, plus the nightly fetch moved to a small job outside the VPC that writes through the Data API.
6. **Frontend login:** Cognito Hosted UI (authorization code + PKCE). The ID token goes on every `/api` call; logout and token refresh are included.
7. **Infrastructure:** a new `infra/` folder, CDK in TypeScript (decided). One stack, `InvestingAgent`, tagged `CostCentre / Environment / Team / Project` to satisfy the tag rule.

## 5. Rollout steps

| # | Step | You see |
|---|---|---|
| 0 | Budget alarms first (€30, €60) to your email | Nothing changes yet |
| 1 | Code changes 1–5 locally, tests green, local app on stored prices | Local app loads in seconds |
| 2 | `cdk deploy` the stack (I run it after your OK; shows a change set first) | CloudFront URL |
| 3 | Create your Cognito user with MFA (you set the password and TOTP yourself) | You can log in |
| 4 | Verify your email in SES (you click the link AWS sends) | Alerts can reach you |
| 5 | Upload your Scalable CSV in the deployed app, set the allowance to €2,000 | Your portfolio online |
| 6 | Run the refresh job once manually, then check the next scheduled alert run | First real alert email |
| 7 | Check Cost Explorer after a week against the estimate | Confirmed cost |

**Rollback:** `cdk destroy` removes everything except the database snapshot and the S3 bucket, which are kept by default so your data isn't lost by accident.

**What I will not do without your OK:** run `cdk deploy`/`destroy`, create users, or change anything in the account outside this stack (no changes to the FinOps / tag stacks, budgets other than the new ones, SES account settings).

## 6. Decisions needed from you

| # | Decision | My recommendation |
|---|---|---|
| A | Use 891377052501 (org member, Reply tooling) for private financial data, or a separate personal account | Your call. If it's yours to use privately, fine; otherwise a new personal account takes 10 minutes |
| B | Values for the required tags | `CostCentre=personal`, `Environment=prod`, `Team=o.demir`, `Project=investing-agent` |
| C | Alert email address (SES-verified) | demironur004@gmail.com. Sending *from* a Gmail address via SES may land in spam because of Gmail's DMARC; sending from an SES-verified domain avoids that if you have one |
| D | Data API approach (no NAT) vs a VPC with a NAT gateway (+€35/month) | Data API |
| E | Upgrade Node to 22 for CDK (Node 20 is end-of-life) | Yes, via nvm, only for this project |
