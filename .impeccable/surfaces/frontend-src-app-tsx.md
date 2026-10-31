---
version: 1
slug: "frontend-src-app-tsx"
primary_target: "frontend/src/App.tsx"
related_targets: []
---

# Surface: Investing Agent web app (all Phase 1 screens)

Mode: Operate. Desktop-first (MacBook), used daily in the evening after the US close.
Audience/job: the single investor checks what needs attention, how the portfolio stands after tax, how their habits perform, and where next month's cash goes. Data from the FastAPI backend.
Screens: Overview, Holdings, Trading audit, Monthly plan, Tax, Uploads & settings.
Constraints: no trading; warnings never block; English UI with German tax terms; dense, not sparse; must not look like a generic SaaS dashboard.

## Open items (finish review, 2026-10-31)

- Tax: per-bank custody split (Baader until 2025-12-05, Scalable Capital Bank after) waits on custody dates being stored as settings; the API already supports since/until.
- Holdings: "Plan target" tag on the plan's ETF row not added (needs the plan's target on the Holdings screen).

## Direction contract

THESIS: The portfolio set like tonight's market page of a German financial daily: the evening's verdict is written as a headline, and every figure lives in a ruled, tabular column. Refuses the KPI-card-grid admin dashboard.

OWN-WORLD: Cool newsprint grey ground (not cream), black ink, hairline grey rules, a heavy double rule under the masthead. Source Serif 4 (self-hosted) for headlines and the masthead, in place of the first-named Charter: Charter is only a macOS system face, and the craft floor asks for a sourced, self-hosted display face; Source Serif 4 is the same sturdy transitional family; system sans with tabular figures for every number; letterspaced uppercase column heads. One action colour, business-paper orange, only on things you press. State colours only for meaning: minus red, plus green, amber for "re-check".

STORY: The investor sees in one line what tonight's issue is, scans the ruled sections that back it up, and acts (review, plan, upload) without hunting.

FIRST VIEWPORT: Masthead bar with standard top navigation and the edition line (date, last upload, staleness). Below, a three-column lead: the generated headline and deck across two columns, a figures column (value, from peak, tax this year, ETF share) on the right. Then ruled sections: limits crossed, re-check list, data gaps. Primary actions sit at row ends.

FORM: Kursteil (financial daily market pages), position 1 of 7 on the ordered list, chosen by the user as the pick card. seed:0aecfca60cba1205. Signature move: the headline written from the data each evening, with a deck naming the numbers.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
