---
name: Investing Agent
description: A private portfolio set like tonight's market page of a financial daily.
colors:
  newsprint-ground: "#eceeec"
  black-ink: "#121416"
  grey-ink: "#474c52"
  hairline-rule: "#c3c7c5"
  heavy-rule: "#121416"
  row-shade: "#e2e5e3"
  business-orange: "#f08a24"
  business-orange-hover: "#f6a24f"
  minus-red: "#b3261e"
  plus-green: "#146c2e"
  recheck-amber: "#f5d27a"
  recheck-amber-ink: "#5a3d00"
  focus-blue: "#1d4ed8"
  night-ground: "#16191c"
  night-ink: "#e6e8e7"
  night-grey-ink: "#a9afb5"
  night-rule: "#383e44"
  night-shade: "#1f2327"
  night-orange: "#f59e3b"
  night-orange-hover: "#f8b56a"
  night-minus-red: "#ff7a6e"
  night-plus-green: "#5cc98f"
  night-recheck-amber: "#6b4e0f"
  night-recheck-amber-ink: "#ffe3a3"
  night-focus-blue: "#8ab4ff"
typography:
  nameplate:
    fontFamily: "'Source Serif 4 Variable', 'Iowan Old Style', Georgia, serif"
    fontSize: "30px"
    fontWeight: 600
    lineHeight: 1
    letterSpacing: "0.08em"
    fontFeature: "font-variant-caps: all-small-caps"
  headline:
    fontFamily: "'Source Serif 4 Variable', 'Iowan Old Style', Georgia, serif"
    fontSize: "46px"
    fontWeight: 600
    lineHeight: 1.06
    letterSpacing: "-0.02em"
  deck:
    fontFamily: "'Source Serif 4 Variable', 'Iowan Old Style', Georgia, serif"
    fontSize: "19px"
    fontWeight: 400
    lineHeight: 1.45
  title:
    fontFamily: "'Source Serif 4 Variable', 'Iowan Old Style', Georgia, serif"
    fontSize: "22px"
    fontWeight: 600
    lineHeight: 1.2
  figure:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"
    fontSize: "22px"
    fontWeight: 600
    lineHeight: 1.1
    fontFeature: "tabular-nums"
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.45
    fontFeature: "tabular-nums"
  note:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.45
  column-head:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"
    fontSize: "11px"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "0.08em"
rounded:
  none: "0px"
  sm: "3px"
spacing:
  step: "8px"
  cell: "7px 10px"
  gutter: "40px"
  page: "1280px"
components:
  button-primary:
    backgroundColor: "{colors.business-orange}"
    textColor: "{colors.black-ink}"
    typography: "{typography.note}"
    rounded: "{rounded.sm}"
    padding: "7px 14px"
  button-primary-hover:
    backgroundColor: "{colors.business-orange-hover}"
    textColor: "{colors.black-ink}"
  button-primary-disabled:
    backgroundColor: "{colors.hairline-rule}"
    textColor: "{colors.grey-ink}"
  input-underline:
    backgroundColor: "transparent"
    textColor: "{colors.black-ink}"
    typography: "{typography.body}"
    rounded: "{rounded.none}"
    padding: "6px 2px"
  tag-recheck:
    backgroundColor: "{colors.recheck-amber}"
    textColor: "{colors.recheck-amber-ink}"
    rounded: "{rounded.sm}"
    padding: "1px 7px"
  table-cell:
    textColor: "{colors.black-ink}"
    typography: "{typography.body}"
    padding: "{spacing.cell}"
  nav-section-tab:
    textColor: "{colors.grey-ink}"
    padding: "8px 12px 10px"
---

# Design System: Investing Agent

## Overview

**Creative North Star: "The Kursteil"**

The portfolio is set like the evening market page of a German financial daily. Each screen opens on a verdict written as a headline, and every figure that backs it up sits in a ruled, tabular column. The world is cool grey newsprint, black ink and hairline rules, with a heavy double rule under the masthead. Depth comes from rules and type weight, never from cards, panels or shadows.

It is dense on purpose. It is a single reader's evening paper, read on a laptop after the US close, and it lays out tables the way a market page does: hairline row dividers, letterspaced uppercase column heads, right-aligned tabular numbers. Colour is held back so that it carries meaning. Orange means "you can press this". Red, green and amber are reserved for minus, plus and re-check.

The night edition (`prefers-color-scheme: dark`) keeps the same grammar on a charcoal ground. Only the token values change; layout, rules and type stay the same.

**Key Characteristics:**
- Serif headline and deck are written from the data each evening; sans with tabular figures for every number.
- Ruled sections replace cards: a 2px ink rule opens each section, 1px hairlines divide rows.
- One action colour (business-paper orange), on controls only.
- State colour only where the number means something: minus red, plus green, re-check amber.
- Flat, square, paper-like; no shadows and almost no radius.

## Colors

A cool newsprint palette in near-monochrome ink. One warm action colour and three semantic state colours are the only hues.

### Primary
- **Business-Paper Orange** (`business-orange`; night `night-orange`): fills buttons, underlines links (2px, offset 3px) and colours the text selection. It appears on things you press and nowhere else. Text on it is always black ink (`--action-ink`), in both editions. Hover lightens it (`business-orange-hover`).

### Tertiary (state colours)
- **Minus Red** (`minus-red`; night `night-minus-red`): negative figures, crossed limits, stale-data warnings in the edition line, error states, the over-limit sector bar and the "Over limit" tag.
- **Plus Green** (`plus-green`; night `night-plus-green`): positive figures only.
- **Re-check Amber** (`recheck-amber` with `recheck-amber-ink`; night pair inverted to a dark amber ground with pale ink): the "Re-check" tag on holdings that trade far below their peak.
- **Focus Blue** (`focus-blue`; night `night-focus-blue`): keyboard focus rings and focused input underlines. It is a utility colour, not a brand colour.

### Neutral
- **Cool Newsprint** (`newsprint-ground`; night `night-ground`): the page. It is a cool grey, not cream.
- **Black Ink** (`black-ink`; night `night-ink`): body text, headlines and figures. It also serves as the heavy rule (`heavy-rule`): masthead double rule, section-opening rules, table-head underline, active nav tab.
- **Grey Ink** (`grey-ink`; night `night-grey-ink`): decks, notes, column heads, counts, ISINs, dt labels, inactive nav.
- **Hairline Rule** (`hairline-rule`; night `night-rule`): row dividers, the figures-column left rule, column dividers in split layouts, disabled button fill.
- **Row Shade** (`row-shade`; night `night-shade`): table-row hover and the drag-over state of the upload drop zone. This is the only tonal surface change.

### Named Rules
**The One Action Colour Rule.** Orange appears only on things you press: buttons, link underlines and selection. Never use it to decorate a figure, heading or rule.

**The Meaning-Only Colour Rule.** Red, green and amber appear only when a number or row carries that meaning. A column is never tinted for variety.

**The Night Edition Rule.** Dark mode swaps token values and nothing else. A new screen must work by referencing the custom properties, never literal hex values.

## Typography

**Display Font:** Source Serif 4 Variable, self-hosted via `@fontsource-variable/source-serif-4` (fallback Iowan Old Style, Georgia, serif)
**Body / Data Font:** the system sans stack (-apple-system, BlinkMacSystemFont, Helvetica Neue, Arial), with tabular figures on by default from `:root`

**Character:** A sturdy transitional serif carries the editorial voice (nameplate, headline, deck, section heads). A plain sans carries every number in aligned tabular figures, as a stock table does.

### Hierarchy
- **Nameplate** (600, 30px, line-height 1, all-small-caps, +0.08em): "Investing Agent" in the masthead only.
- **Headline** (600, 46px, 1.06, -0.02em, balanced wrap, max 32ch): the data-written verdict leading Overview and Plan.
- **Deck** (400 serif, 19px, 1.45, grey ink, max 60ch, pretty wrap): one or two sentences under the headline that name the numbers behind it.
- **Title** (600 serif, 22px, 1.2): section heads such as "Limits crossed" or "Holdings".
- **Figure** (600 sans, 22px, 1.1, right-aligned): values in the figures column.
- **Body** (400 sans, 15px, 1.45): table cells and form values.
- **Note** (sans, 13–14px, grey ink, max 75ch): section notes, counts, edition line, field labels, sub-figures (12px).
- **Column head** (600 sans, 11px, uppercase, +0.08em, grey ink): table headers. This is the market-page column-head convention. It belongs inside tables only and must not be reused as a label above a section heading.

### Named Rules
**The Two Voices Rule.** Serif is for words that make a statement (nameplate, headline, deck, section titles). Sans with tabular figures is for everything you read as data. Numbers never appear in the serif except inside a headline or deck sentence.

**The Written Headline Rule.** A screen's lead headline is a sentence generated from the data, naming the most serious issue first. The deck names the numbers. It is never a static page title.

## Layout

A centred page column (max 1280px, 40px side padding) on a desktop-first canvas: body min-width is 1024px, so there is no mobile reflow. Content rhythm is built on an 8px step. Sections are separated by 36px, and main padding is 28px top and 80px bottom.

- **Masthead:** a three-track grid (nameplate | flexible gap | edition line), baseline-aligned, closed by a 4px double ink rule. Section nav sits directly beneath it.
- **Lead:** a 2fr | 1fr grid with a 40px gap. The headline and deck sit on the left. The figures column sits on the right behind a 1px hairline, with 24px inset.
- **Split sections:** 1fr | 1fr or 3fr | 2fr with a 40px gap. The second column is separated by a 1px hairline with 40px inset.
- **Forms:** a flex row with a 24px gap, aligned to the baseline end, or a three-column settings grid (min 200px per column, gaps 20px by 32px).
- Primary actions sit at row ends or under the form they submit.

## Elevation & Depth

Flat. There are no shadows anywhere. Hierarchy comes from rule weight and type weight: a 4px double rule closes the masthead, a 2px ink rule opens each section, a 1px ink rule sits under table heads and opens the figures column, and 1px hairlines divide rows. The only tonal change is the row-shade fill on hover and drag-over.

### Named Rules
**The Rules-Not-Boxes Rule.** Group content with horizontal rules and vertical hairlines, never with cards, panels, borders on all four sides or shadows. The upload drop zone (1px dashed ink border) is the single boxed exception, because it is a target you drop onto.

## Shapes

Square paper. Inputs, tables, sections and the figures column have no radius. A 3px radius softens only small pressable or label pieces: buttons and tags. Sort indicators are CSS border triangles, not icons. Data bars are flat 8px ink strips. The sector bar's limit marker is a 1px dashed grey-ink vertical line.

## Components

### Buttons
Compact, unadorned, and the only warm thing on the page.
- **Shape:** slightly softened corners (3px).
- **Primary:** orange fill, black ink text, 600 13px sans, 7px by 14px padding, no border.
- **Hover / Focus:** hover lightens to the hover orange. Focus shows a 2px focus-blue outline offset by 2px.
- **Disabled:** hairline-grey fill with grey ink and a not-allowed cursor. Busy state swaps the label (for example "Working…").
- **Link button:** text with a 2px orange underline (offset 3px) at 13px. It is used for "go elsewhere" actions at row ends, such as "See this month's plan".

### Tags
- **Re-check:** amber fill, dark amber ink, 600 12px, 1px by 7px padding, 3px radius. Sits in a table's last column.
- **Over limit:** the same shape in minus red.

### Inputs / Fields
- **Style:** underline only. Transparent background, 1px ink bottom rule, 15px sans with tabular figures, 6px by 2px padding, no radius.
- **Focus:** the underline thickens to 2px focus blue (padding compensates so the text does not move). There is no outline.
- **Label:** a stacked grey 13px label above the control with a 4px gap.

### Navigation
- **Section tabs:** 500 14px sans, grey ink, 8px by 12px padding (10px bottom), no background.
- **Hover:** text darkens to ink. **Active** (`aria-current="page"`): ink text with a 3px ink underline sitting just above the masthead's double rule.
- **Edition line:** right-aligned 13px grey text (date, last upload). Staleness shows as a 600-weight minus-red link to Uploads.

### Ruled Table (signature)
- **Head:** column-head type with a 1px ink bottom rule. Sortable heads are bare buttons followed by a border-triangle `aria-sort` indicator.
- **Rows:** 7px by 10px cells, 1px hairline bottom, baseline alignment, row-shade on hover.
- **Numbers:** right-aligned, no wrap, tabular. Minus values in red and plus values in green. Identifiers (ISIN) are 12px grey ink after the name.

### Section Head
A 2px ink top rule with 10px padding. The serif title sits left and a grey 13px count sits right ("1 warning", "60 positions · €70,596"), baseline-aligned. An optional grey note (max 75ch) follows.

### Lead: Headline, Deck and Figures (signature)
The data-written serif headline and deck sit beside a definition-list figures column. Each figure row has a grey 13px label on the left and a 22px 600 sans figure on the right, divided by hairlines and opened by a 1px ink rule. An optional 12px sub-line (for example "excl. 2 unpriced") sits under the figure.

### States
Loading text is grey ink with a 1.4s opacity pulse, which is disabled under reduced motion. Empty and error states are a grey or red sentence with 24px vertical padding and a hairline below. There are no illustrations or icons.

## Do's and Don'ts

### Do:
- **Do** open every screen with either a data-written headline and deck or a section head with a 2px ink rule.
- **Do** put every number in the sans with tabular figures, right-aligned in its column.
- **Do** reference the custom properties (`--ink`, `--rule`, `--action` and so on) so the night edition comes for free.
- **Do** separate columns with a 1px hairline and 40px gutters, and rows with 1px hairlines.
- **Do** colour a figure red or green only when its sign is the point. Use amber only for re-check.

### Don't:
- **Don't** use orange on anything that cannot be pressed.
- **Don't** build KPI-card grids, panels with all-round borders, or shadowed surfaces. This world refuses the admin-dashboard look.
- **Don't** set figures in the serif, or set section titles in the sans.
- **Don't** shift to a cream or warm paper ground. The newsprint is cool grey.
- **Don't** add letterspaced uppercase labels above headings. Uppercase is reserved for table column heads.
- **Don't** add icon glyphs. Sort carets and bars are drawn with CSS.
