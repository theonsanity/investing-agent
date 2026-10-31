# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

React + TypeScript (Vite) web app, desktop-first, talking to the project's FastAPI backend (`backend/`). Decided in `docs/CONCEPT.md` §11 #1. Hosting later on S3 + CloudFront with Cognito login (personal AWS, eu-central-1).

## Users

One person: a private investor in Germany who manages their own portfolio at Scalable Capital (about €69k, roughly 80% single stocks and 20% ETFs, plus €500–1k of new cash a month). They trade actively and event-driven: on ±10% price moves and around earnings reports. They use the app daily on a MacBook, mostly in the evening after the US close, alongside email alerts.

## Product Purpose

A personal investment co-pilot and analyst. It shows the real portfolio after German tax, measures the user's own trading habits against simply holding or buying an MSCI World ETF, warns about concentration and drawdowns, suggests where next month's cash should go, and (in later phases) scores stocks and reads news and earnings. Success means after-tax return against MSCI World (EUR) within a drawdown limit, with running costs counted. **The user makes every decision; the app never places trades.**

## Positioning

It is built on the user's own data and rules: their full Scalable transaction history, their tax certificates, their limits. It judges their past decisions honestly (including "your selling costs you money") rather than flattering them, and it has to prove its own suggestions beat the benchmark or switch them off.

## Operating Context

- Data in: Scalable Capital CSV exports uploaded after trading or weekly; tax certificates for reconciliation; free market data (Yahoo Finance, OpenFIGI, SEC EDGAR, ECB).
- Rhythm: daily price alerts by email, earnings emails (Phase 3), a weekly briefing, a monthly contribution plan.
- Decisions happen in the Scalable app; this app is where the user checks, compares and decides.

## Capabilities and Constraints

Backend endpoints available now: `/imports/scalable`, `/holdings`, `/tax/{year}` (optionally per bank period), `/settings`, `/audit`, `/risk`, `/plan?amount=`, `/alerts/{isin}`, `/status`, `/jobs/price-alerts`.

- German tax: 26.375% (KapESt + Soli), no church tax, €2,000 joint Sparerpauschbetrag, Aktienverlusttopf vs general loss pot, 30% Teilfreistellung for equity ETFs.
- All money in EUR. Warnings never block anything; "do nothing" is the default action.
- Single user; no sharing, no public endpoints.
- Undecided: charts library; when themes (e.g. "AI bet") and correlation arrive; fundamentals scoring formula (Phase 2).

## Brand Commitments

No name, logo or brand yet. UI language: English; German tax terms (Sparerpauschbetrag, Teilfreistellung, Aktienverlusttopf) keep their German names.

## Evidence on Hand

The user's real transaction history (1,192 rows, 2022–2026, outside the repo), 2022 and 2025 tax certificates, and outputs of the trading audit, risk view and monthly plan run on that data. No other users, testimonials or performance claims exist; none may be invented.

## Product Principles

1. Honest over flattering: show what the numbers say about the user's own decisions, including bad news.
2. After tax, in euros: every figure that matters for a decision includes fees and German tax.
3. Suggest, never act: warnings and plans inform; the user decides and trades elsewhere.
4. Explain every number: a suggestion always comes with its reason and the risk that would invalidate it.
5. Cheap and calm: no noise, no alert floods, no running cost the returns can't justify.

## Accessibility & Inclusion

No specific requirement beyond a solid WCAG AA baseline; used on a laptop screen, often in the evening.
