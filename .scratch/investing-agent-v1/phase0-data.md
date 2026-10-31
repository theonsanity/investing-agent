# Phase 0: Data feasibility (findings, 2026-10-31)

Status: done (2026-10-31)

## 1. Your Scalable data

**Transaction CSV** (`ScalableCapital-Broker-Transactions.csv`, kept outside the repo)
- 1,192 rows, 2022-04-13 → 2026-10-30. Semicolon-separated, German decimal comma, all amounts in EUR.
- 97 ISINs traded, 60 open positions. Holdings rebuild with no negative positions.
- Each sale row carries the tax Scalable withheld (`tax` column). This allows per-sale reconciliation.
- Importer must handle:
  - **Security transfers (94 rows, 5–6 Dec 2025):** the custody move from Baader Bank to Scalable Capital Bank. These rows net to zero per ISIN and must **keep the original lots**, not reset cost to the transfer price.
  - **Corporate actions (16 rows):** splits (NVIDIA CDR, BYD, SPDR ACWI IMI 1:25, CrowdStrike 1:4, Amphenol 1:2), ISIN changes (Super Micro, MicroVision), and BYD bonus shares (two positive rows, no negative).
  - Cash rows (deposits, withdrawals, PRIME+ fee €4.99/month, interest, tax refunds) are not tax events except interest.

**Tax certificates**

| Year | Bank | Capital income (Z.7) | of which stock gains (Z.8) | Allowance used | KapESt | Soli | Foreign tax credited |
|---|---|---|---|---|---|---|---|
| 2022 | Baader | 10.09 | – | – | 2.53 | 0.10 | – |
| 2023 | Baader | *not provided (sent by post)* | | | | | |
| 2024 | Baader | *not provided* | | | | | |
| 2025 | Baader | 3,878.47 | 3,668.99 | **2,000.00** | 459.39 | 25.24 | 10.28 |
| 2025 | Scalable Capital Bank | 3.26 | 0.00 | 0.00 | 0.36 | 0.01 | 0.46 |

### What this changes
1. **Sparerpauschbetrag is €2,000, not €1,000.** 2,000 was used at Baader in 2025, so this is a joint allowance. The engine's hard-coded €1,000 must become configuration, and so must the split of the allowance between banks.
2. **Two banks in 2025.** Each bank keeps its own loss pots and its own share of the allowance. Reconciliation has to be done per bank, per year.
3. **Banks compute tax per transaction**, not once a year. Baader's 2025 numbers don't match a single yearly calculation to the cent: (3,878.47 − 2,000) × 25% − 10.28 foreign tax = 459.34 vs 459.39 certified. Expect a few cents of difference, or replay tax per event.
4. **Foreign withholding tax is credited** (10.28 in 2025), so the engine needs the Quellensteuer credit.
5. The 2022 certificate lists a second Baader account number (2291683). Its transactions may not be in this CSV.

### Reconciliation with the 2025 certificates (importer slice, 2026-10-31)
Through the API, with income limited to each bank's custody period (Baader until 2025-12-05, Scalable Capital Bank from 2025-12-06):

| | Ours | Certificate | Gap |
|---|---|---|---|
| Baader: stock gains (line 8) | 3,664.99 | 3,668.99 | €4.00 (0.1%) |
| Baader: all capital income (line 7) | 3,852.68 | 3,878.47 | €25.79 |
| Scalable Bank: all capital income | −95.05 (stock loss −98.10 carried) | 3.26 | losses carried, not shown on the certificate |

Per sale, our gains match the gain implied by Scalable's withheld tax almost to the cent (gain = tax ÷ 26.375%, once the allowance is used up).

The remaining ~€22 in non-stock income is probably foreign withholding tax on dividends. It isn't fully visible in the CSV, so it's tracked together with the withholding-tax credit work. 2022 shows a similar small gap (€1.93 vs €10.09).

## 2. Data vendors

Criteria order from the concept (§8): price within budget → Xetra/ISIN → earnings within minutes → fundamentals history (ideally as known at the time) → delisted companies → transcripts/news → personal licence.

| | **EODHD** | **FMP** | **Finnhub** | **Massive (ex-Polygon)** |
|---|---|---|---|---|
| Plan that fits | Fundamentals €49.99/mo yearly (€59.99 monthly); All-in-one €83.33/mo yearly | Ultimate ~$149/mo (global + transcripts); Premium ~$59 is US/UK/CA only | $50/mo **per market**; transcripts not in base plans; All-in-one ~$1,000/mo | from $29/mo |
| ≈ per year | **€600** (Fundamentals) | ≈ €1,650 | ≫ budget for global | – |
| Global incl. XETRA | Yes (`XETRA`) | Only top tier | Per market | **No, US focus** → out |
| Fundamentals history | US from 1985, non-US from 2000 | Yes | Yes | – |
| Delisted companies | Yes (`delisted=1`) | Partly | ? | – |
| Fundamentals as known at the time | Not stated (assume no) | Not stated (assume no) | No | – |
| Earnings calendar | Yes (Fundamentals plan) | Yes | Yes | – |
| Transcripts | Not stated | Top tier | Separate add-on | – |
| Personal licence | Yes (personal plans) | Yes | Yes | – |

Prices are from EODHD's own pricing page and third-party listings for the others; FMP and Finnhub need confirming on their sites before buying.

### Free sources that fill gaps
- **SEC EDGAR 8-K (Item 2.02):** US companies file their earnings press release here within minutes of publishing. Most of your holdings are US-listed, so this gives the **fast post-earnings email for free**: the LLM reads the press release. Transcripts can follow later or be skipped.
- **gettex / Xetra instrument lists:** tradability by ISIN (not yet fetched).

### Decision (2026-10-31): start with free sources only
Your 60 open positions: 42 US ISINs, 6 IE (ETFs), 3 KY, 2 CA, 2 CN, and one each NL, DK, FR, DE, SE. Most stocks file with the SEC.

| Need | Free source | Limits |
|---|---|---|
| Prices, global incl. XETRA (`.DE`) | Yahoo Finance via `yfinance` | Unofficial; can break or rate-limit; personal use only |
| Prices, backup | Stooq EOD downloads | End of day only |
| FX EUR rates | ECB reference rates | Daily, official |
| US fundamentals, full history | SEC EDGAR XBRL `companyfacts` API | US filers only (≈ 45 of your 54 stocks). Values are as filed, so close to "as known at the time", and delisted companies are included |
| Non-US fundamentals | `yfinance` | ~4 years, current values only |
| Fast US earnings | SEC EDGAR 8-K Item 2.02 (press release) | US filers only |
| Earnings calendar | Finnhub free tier; `yfinance` as backup | Free-tier limits; verify coverage |
| Company news | Finnhub free tier `company-news`; Google News RSS | Mostly US |
| Tradability | gettex / Xetra instrument lists | – |

Everything goes behind the market-data gateway interface, so a paid vendor can replace any row later without touching the rest. Data cost: €0, so the whole cost cap is left for AWS and Claude.

**Gaps accepted for now:** no call transcripts; non-US fundamentals are thin; prices for delisted companies are missing, so backtests stay "indicative only"; `yfinance` can break without notice.

### Test on your 60 holdings (2026-10-31)

| Check | Result |
|---|---|
| ISIN → ticker (OpenFIGI, free, no key) | **60 / 60** mapped |
| Current price (Yahoo) | **58 / 60**. Missing: SK Hynix GDR, NVIDIA CDR. Both are depositary receipts and need a manual mapping to the underlying (000660.KS, NVDA) with a ratio. |
| Price in EUR directly from Xetra (`.DE`) | 44 / 60. The rest use the US listing + ECB FX. |
| All 6 ETFs priced on Xetra | Yes (SEC0, SPYI, XAIX, QDVE, SXR8, BNXG) |
| Earnings date (Yahoo) | 51 / 54 stocks. Missing: SK Hynix GDR, NVIDIA CDR, 2CRSI. **Catch:** right after a report, Yahoo still shows the *last* date until the next one is announced, so it can't be the only calendar source. |
| SEC EDGAR filer | **48 / 54** stocks. Not SEC filers: Tencent, China Construction Bank, Rheinmetall, 2CRSI, Bambuser, NVIDIA CDR (but NVDA itself is). The User-Agent carries the owner's contact email (approved 2026-10-31); this belongs in configuration. |
| SEC fundamentals history | Back to 2009–2011 for long-listed companies (start of XBRL), or since IPO (e.g. Reddit 2024). |
| **Earnings speed (8-K Item 2.02)** | Sterling, Reddit, Western Digital, Amazon, Alphabet: filed **1–16 minutes after the US close** (20:01–20:16 UTC). Meets the 15–30 minute target. |
| Foreign private issuers | Nebius (and likely the KY/CN ADRs) report on **6-K, not 8-K**. The earnings watcher must also watch 6-K, which has no item code, so it needs a text check. |

Added to the free stack: **OpenFIGI** for ISIN → ticker mapping.

### Verdict
The free stack covers the Phase 1–3 needs for your portfolio: 58/60 prices, all ETFs, 48/54 stocks with official fundamentals and fast earnings press releases. Gaps to handle in code:
- a manual mapping list for depositary receipts (SK Hynix GDR, NVIDIA CDR)
- a second earnings calendar source besides Yahoo
- 6-K handling for foreign issuers
- Yahoo-only fundamentals for the 6 non-SEC stocks

### Earlier option (not chosen): paid
**EODHD Fundamentals (~€600/yr) + SEC EDGAR for fast US earnings.** It's the only option with global coverage that fits the cost cap.
- **Trade-off 1:** no earnings call transcripts. The post-earnings email relies on the press release; the transcript follow-up becomes US-only via other free sources, or is dropped.
- **Trade-off 2:** no vendor in budget offers fundamentals as known at the time. Per decision #13, backtests will be labelled "indicative only".
- **Budget tension:** €600 of the €750 hard cap goes to data, leaving ~€150/yr for AWS and Claude. Either accept a tight AWS/LLM budget or raise the cap.

## 3. Tradability and universe

**Sources (free, official)**
- **Xetra:** daily "All tradable instruments" CSV from Deutsche Börse (`t7-xetr-allTradableInstruments.csv`, semicolon-separated, includes ISIN and instrument type). On 2026-10-31: 5,542 active instruments, of which 1,754 shares, 3,193 ETFs, 389 ETNs and 206 ETCs.
- **gettex:** no instrument list is published. Instead, gettex offers delayed **pre-trade quote files** every 15 minutes (MUNC + MUND, gzip CSV: ISIN, time, currency, bid, size, ask, size). Each file is large (~200 MB compressed). One snapshot pair is enough to list what's quoted (≈ 900,000 ISINs, mostly certificates; 19,378 non-German ISINs). Download sequentially, because parallel downloads get HTTP 429.

**Your holdings**

| | Count |
|---|---|
| On gettex | **59 / 60** |
| On Xetra | 44 / 60 |
| On neither | 1: MicroVision's new ISIN (US5949604038) after the August 2026 corporate action |

So **gettex is the venue that matters** for you. Xetra adds the instrument type (share / ETF / ETN) that gettex's quote files lack.

**Universe size (≥ €1B market cap)**
- Worldwide, about 5,600 listed companies are worth over $1B (BestBrokers / CompaniesMarketCap, Sept 2025), 1,909 of them in the US.
- 1,686 of Xetra's 1,754 shares are also on gettex, and gettex quotes far more foreign shares on top.
- **Estimate: about 4,000–5,000 tradable companies.** The exact count needs a market cap per ISIN, which comes with the universe ingestion in Phase 4. The 2-snapshot gettex download already gives the ISIN list.

## Phase 0 outcome
- **Data plan:** free stack (Yahoo Finance, OpenFIGI, SEC EDGAR, ECB, Finnhub free, Xetra list, gettex quote files), all behind the market-data gateway. €0 per year.
- **Your data:** CSV import is feasible; corporate actions, the Dec 2025 custody transfer, the €2,000 allowance and the two banks in 2025 are understood.
- **Universe:** about 4,000–5,000 companies; gettex covers 59 of your 60 holdings.
- **Carried into Phase 1:**
  - CSV importer (corporate actions, transfers, cash rows)
  - configurable allowance, rates and fees
  - foreign withholding credit
  - reconciliation against the 2025 certificates
  - manual ticker mapping for depositary receipts
  - SEC contact email in settings
