# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

React + TypeScript (Vite) web app, desktop-first, talking to the project's FastAPI backend (`backend/`). Decided in `docs/CONCEPT.md` §11 #1. Hosting later on S3 + CloudFront with Cognito login (personal AWS, eu-central-1).

## Users

One person: a private investor in Germany who manages their own portfolio at Scalable Capital (about €69k, roughly 80% single stocks and 20% ETFs, plus €500–1k of new cash a month). They trade actively and event-driven: on ±10% price moves and around earnings reports. They use the app daily on a MacBook, mostly in the evening after the US close, alongside email alerts.

## Product Purpose

A personal portfolio rules agent. It checks the portfolio against 12 fixed rules (sizing, theme and country concentration, sell discipline, drawdown brake), checks a trade before it is placed (PASS / WARN / BLOCK), and emails as soon as a price move breaks a rule. Numbers and verdicts are computed in code from the user's own data; nothing is estimated. **The user makes every decision; the app never places trades.**

## Positioning

It is built on the user's own data and rules: their full Scalable transaction history, their tax certificates, their limits. It judges their past decisions honestly (including "your selling costs you money") rather than flattering them, and it has to prove its own suggestions beat the benchmark or switch them off.

## Operating Context

- Data in: Scalable Capital CSV exports uploaded after trading or weekly; tax certificates for reconciliation; free market data (Yahoo Finance, OpenFIGI, SEC EDGAR, ECB).
- Rhythm: daily price alerts by email, earnings emails (Phase 3), a weekly briefing, a monthly contribution plan.
- Decisions happen in the Scalable app; this app is where the user checks, compares and decides.

## Capabilities and Constraints

Screens: Today, Holdings, Check a trade, Inputs. Backend endpoints: `/review`, `/check`, `/inputs/*`, `/imports/scalable`, `/performance`, `/settings`, `/status`, `/tax/{year}`, and the jobs `live-check`, `evening-check`, `refresh-market`, `snapshot`.

- All money in EUR. "Block" is advice: the app cannot stop a trade in Scalable.
- Simply Wall St has no API: its numbers are entered by hand and go stale after 45 days.
- Single user; no sharing, no public endpoints.
- Every output ends with "Rule check against your own framework — not financial advice."

## Brand Commitments

No name, logo or brand yet. UI language: English; German tax terms (Sparerpauschbetrag, Teilfreistellung, Aktienverlusttopf) keep their German names.

## Evidence on Hand

The user's real transaction history (1,192 rows, 2022–2026, outside the repo), 2022 and 2025 tax certificates, and outputs of the trading audit, risk view and monthly plan run on that data. No other users, testimonials or performance claims exist; none may be invented.

## Product Principles

1. Honest over flattering: show what the numbers say about the user's own decisions, including bad news.
2. After tax, in euros: every figure that matters for a decision includes fees and German tax.
3. Rules, never orders: verdicts inform; the user decides and trades elsewhere.
4. Explain every number: a suggestion always comes with its reason and the risk that would invalidate it.
5. Cheap and calm: an email only when a rule breaks or clears, and a live check that lets the database sleep.

## Accessibility & Inclusion

No specific requirement beyond a solid WCAG AA baseline; used on a laptop screen, often in the evening.
