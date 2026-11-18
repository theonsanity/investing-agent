"""The 12 portfolio rules (spec §4): pure functions of a Book, thresholds from rules.yaml.

Every rule reports WARN or BREACH findings; a rule with no finding is OK. Missing input
makes the affected rule WARN "data missing", never a guess.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from investing_agent.book import PORTFOLIO, Book, Position
from investing_agent.inputs import Role, Thresholds, thresholds
from investing_agent.roles import LABELS

Status = Literal["OK", "WARN", "BREACH"]
SEVERITY: dict[str, int] = {"OK": 0, "WARN": 1, "BREACH": 2}
SELL_RATINGS = ("Sell", "Strong Sell", "Avoid")
# Rules a price move alone can break: the live check runs only these.
PRICE_RULES = frozenset({"R1", "R2", "R5", "R6", "R7", "R8", "R12"})
RULE_NAMES = {
    "R1": "Volatility-adjusted size", "R2": "Single-name cap", "R3": "Minimum size",
    "R4": "Max position count", "R5": "Theme cap", "R6": "Sub-theme cap", "R7": "Country cap",
    "R8": "Thesis review", "R9": "No buying Sell-rated names", "R10": "30-day cool-off",
    "R11": "Build in thirds", "R12": "Drawdown brake",
}
FOOTER = "Rule check against your own framework — not financial advice."
OPTIONS_NOTE = "Options your own rules point to — you decide, nothing is traded for you."
MISSING = "data missing"


@dataclass(frozen=True)
class Finding:
    rule: str
    status: Status
    subject: str  # a ticker, theme, country, PORTFOLIO, or "data missing: …"
    message: str  # what it means and what to do
    measured: Decimal | None = None
    threshold: Decimal | None = None
    unit: Literal["%", "EUR", "count"] = "%"
    higher_is_worse: bool = True
    options: tuple[str, ...] = ()  # concrete next steps to consider, in the framework's terms

    @property
    def key(self) -> str:
        return f"{self.rule}:{self.subject}"

    def worse_than(self, other: Finding) -> bool:
        """Same rule and subject, but more severe or further past the line."""
        if SEVERITY[self.status] != SEVERITY[other.status]:
            return SEVERITY[self.status] > SEVERITY[other.status]
        if self.measured is None or other.measured is None:
            return False
        change = self.measured - other.measured
        return change > Decimal("0.005") if self.higher_is_worse else change < Decimal("-0.005")


@dataclass(frozen=True)
class Allocation:
    role: str
    value: Decimal
    pct: Decimal
    min_pct: Decimal | None
    max_pct: Decimal | None
    drift: bool  # outside its range


@dataclass(frozen=True)
class Review:
    book: Book
    total: Decimal
    findings: tuple[Finding, ...]
    roles: dict[str, Role | None]
    weights: dict[str, Decimal]  # ticker → % of the portfolio
    themes: dict[str, Decimal]  # %, ETFs by look-through
    subthemes: dict[str, Decimal]
    countries: dict[str, Decimal]
    allocation: tuple[Allocation, ...]
    stale_sws: tuple[str, ...]
    first_flagged: dict[str, date]  # state to carry to the next run
    review_due: dict[str, date]
    brake_since: date | None

    def status_of(self, ticker: str) -> Status:
        worst: Status = "OK"
        for f in self.findings:
            if f.subject == ticker and SEVERITY[f.status] > SEVERITY[worst]:
                worst = f.status
        return worst


def explain(t: Thresholds) -> dict[str, str]:
    """Each rule in plain words, with today's thresholds from rules.yaml."""
    v = t.volatility_multipliers
    review = t.thesis_review
    allowed = " and ".join(LABELS[x] for x in t.drawdown_brake.allowed_roles)
    return {
        "R1": f"Each role has a largest position size (Compounder "
              f"€{t.roles['Compounder'].max_eur:,.0f}, Growth €{t.roles['Growth'].max_eur:,.0f}, "
              f"Cyclical €{t.roles['Cyclical'].max_eur:,.0f}, Speculative "
              f"€{t.roles['Speculative'].max_eur:,.0f}). Jumpy stocks get less: up to "
              f"{v[0].max_weekly_vol}% weekly volatility the full size, up to "
              f"{v[1].max_weekly_vol}% {v[1].mult:.0%}, above that {v[-1].mult:.0%}. A warning "
              f"when a position is more than {t.vol_tolerance_pct}% over its size.",
        "R2": f"No single stock should be too big. Over {t.single_name.warn_pct}% of the "
              f"portfolio: no new money. Over {t.single_name.breach_pct}%: trim back to "
              f"{t.single_name.trim_to_pct}%. NVIDIA's share and CDR count together.",
        "R3": f"A stock under €{t.min_position_eur:,.0f} is too small to matter: build it up or "
              f"sell it within {t.min_position_grace_days} days. Speculative stocks and ETFs are "
              f"exempt.",
        "R4": f"At most {t.max_stocks} single stocks. Above that, buying a new stock means "
              f"selling another first.",
        "R5": f"No theme (for example ai_infra) over {t.theme_cap.breach_pct}% of the portfolio; "
              f"a warning from {t.theme_cap.warn_pct}%. ETFs count by their look-through weights.",
        "R6": f"No sub-theme (for example memory) over {t.subtheme_cap.breach_pct}%; a warning "
              f"from {t.subtheme_cap.warn_pct}%.",
        "R7": f"No single country outside the US over {t.country_cap.breach_pct}%; a warning from "
              f"{t.country_cap.warn_pct}%.",
        "R8": f"When a stock is {abs(review.review_pct)}% below what you paid, write a thesis "
              f"review (a rating note) within {review.review_days} days. At "
              f"{abs(review.exit_pct)}% down without a note from the last "
              f"{review.note_max_age_days} days, exit unless fresh SWS numbers make the case. "
              f"Speculative stocks exit at {abs(review.spec_exit_pct)}% down.",
        "R9": "Never buy a stock you rated Sell, Strong Sell or Avoid. Past buys are checked "
              "against the rating you had that day.",
        "R10": f"Wait {t.cooloff_days} days: no selling within {t.cooloff_days} days of a buy, "
               f"and no buying back within {t.cooloff_days} days of selling out, unless you "
               f"write down what broke the thesis.",
        "R11": f"Build a new position in thirds: the first buy at most "
               f"{t.tranche_fraction:.0%} of its role's largest size, the second only after an "
               f"earnings report. Adding to a stock below cost is blocked while it is "
               f"Speculative. Adding while the valuation signal says expensive, or the trend is "
               f"falling, gets a warning.",
        "R12": f"If the portfolio falls {abs(t.drawdown_brake.trigger_pct)}% below its peak, new "
               f"money goes only into {allowed} until it is back within "
               f"{abs(t.drawdown_brake.release_pct)}% of the peak.",
    }


def eur(value: Decimal) -> str:
    return f"€{value:,.0f}"


def pct(value: Decimal) -> str:
    return f"{value:.1f}%"


def _shares_for(p: Position, amount: Decimal) -> str:
    """'≈ 3 shares' for an amount in EUR at today's price, or '' when unknown."""
    held = sum((line.shares for line in p.lines), Decimal(0))
    value = p.value
    if not held or not value:
        return ""
    n = amount / (value / held)
    return f" (≈ {n:,.0f} share{'' if round(n) == 1 else 's'})" if n >= 1 else f" (≈ {n:.2f} shares)"


@dataclass
class _Context:
    book: Book
    limits: Thresholds
    total: Decimal
    roles: dict[str, Role | None]
    weights: dict[str, Decimal]
    first_flagged: dict[str, date] = field(default_factory=dict)
    review_due: dict[str, date] = field(default_factory=dict)
    brake_since: date | None = None

    @property
    def stocks(self) -> list[Position]:
        return [p for p in self.book.positions if not p.etf]

    def missing(self, rule: str, what: str, tickers: list[str]) -> list[Finding]:
        if not tickers:
            return []
        return [Finding(rule, "WARN", f"{MISSING}: {what.lower()}",
                        f"{what} missing for {', '.join(sorted(tickers))}: rule {rule} skips them")]


def _r1(c: _Context) -> list[Finding]:
    found, no_sws, no_vol = [], [], []
    for p in c.stocks:
        role, value = c.roles[p.ticker], p.value
        if value is None:
            continue
        if role is None:
            no_sws.append(p.ticker)
            continue
        largest = c.limits.roles[role].max_eur
        if largest is None:
            continue
        sws = c.book.sws.get(p.ticker)
        vol = sws.weekly_vol_pct if sws else None
        if vol is None:
            no_vol.append(p.ticker)
            continue
        mult = next(s.mult for s in c.limits.volatility_multipliers if vol <= s.max_weekly_vol)
        allowed = largest * mult * (1 + c.limits.vol_tolerance_pct / 100)
        if value > allowed:
            found.append(Finding(
                "R1", "WARN", p.ticker,
                f"{p.ticker} {eur(value)} is above its size for {LABELS[role]} at "
                f"{pct(vol)} weekly volatility ({eur(largest * mult)} + "
                f"{c.limits.vol_tolerance_pct:.0f}%): no new money",
                value, allowed, "EUR",
                options=(f"Hold it and skip new buys of {p.ticker} until it is back under "
                         f"{eur(allowed)}",
                         f"Or trim about {eur(value - largest * mult)}"
                         f"{_shares_for(p, value - largest * mult)} to its normal size of "
                         f"{eur(largest * mult)}",
                         "Re-check after a fresh SWS export: lower volatility raises the size")))
    return (found + c.missing("R1", "A role (company data to score)", no_sws)
            + c.missing("R1", "Weekly volatility", no_vol))


def _r2(c: _Context) -> list[Finding]:
    rule, found = c.limits.single_name, []
    for p in c.stocks:
        weight = c.weights.get(p.ticker)
        if weight is None or p.value is None:
            continue
        if weight > rule.breach_pct:
            trim = p.value - c.total * rule.trim_to_pct / 100
            found.append(Finding("R2", "BREACH", p.ticker,
                                 f"{p.ticker} is {pct(weight)} of the portfolio: trim "
                                 f"{eur(trim)} to get back to {rule.trim_to_pct:.0f}%",
                                 weight, rule.breach_pct,
                                 options=(f"Trim {p.ticker} by about {eur(trim)}"
                                          f"{_shares_for(p, trim)} to get back to "
                                          f"{rule.trim_to_pct:.0f}%",
                                          f"Or add new money elsewhere until {p.ticker} is under "
                                          f"{rule.breach_pct:.0f}% — no sale needed",
                                          "Run the sale through Check a trade first: R10 flags "
                                          "selling soon after a buy")))
        elif weight > rule.warn_pct:
            found.append(Finding("R2", "WARN", p.ticker,
                                 f"{p.ticker} is {pct(weight)} of the portfolio: no new money",
                                 weight, rule.warn_pct,
                                 options=(f"Hold {p.ticker}, but put new money elsewhere",
                                          f"At {rule.breach_pct:.0f}% the rule asks for a trim "
                                          f"back to {rule.trim_to_pct:.0f}%")))
    unpriced = [p.ticker for p in c.book.positions if p.value is None]
    return found + c.missing("R2", "A recent price", unpriced)


def _r3_options(p: Position, floor: Decimal) -> tuple[str, ...]:
    gap = floor - (p.value or Decimal(0))
    return (f"Build it: add about {eur(gap)}{_shares_for(p, gap)} to reach {eur(floor)}",
            f"Or exit {p.ticker} ({eur(p.value or Decimal(0))}) if you no longer want to own it",
            "Or mark it Speculative in Holdings if that is what it is: small is fine there")


def _r3(c: _Context) -> list[Finding]:
    found, limits = [], c.limits
    for p in c.stocks:
        if p.value is None or p.value >= limits.min_position_eur:
            continue
        if c.roles[p.ticker] == "Speculative":
            continue
        since = c.book.first_flagged.get(p.ticker, c.book.as_of)
        c.first_flagged[p.ticker] = since
        deadline = since + timedelta(days=limits.min_position_grace_days)
        if c.book.as_of >= deadline:
            found.append(Finding("R3", "BREACH", p.ticker,
                                 f"{p.ticker} {eur(p.value)} has been under "
                                 f"{eur(limits.min_position_eur)} since {since}: build or exit now",
                                 p.value, limits.min_position_eur, "EUR", higher_is_worse=False,
                                 options=_r3_options(p, limits.min_position_eur)))
        else:
            found.append(Finding("R3", "WARN", p.ticker,
                                 f"{p.ticker} {eur(p.value)} is under "
                                 f"{eur(limits.min_position_eur)}: build or exit by {deadline}",
                                 p.value, limits.min_position_eur, "EUR", higher_is_worse=False,
                                 options=_r3_options(p, limits.min_position_eur)))
    return found


def _r4(c: _Context) -> list[Finding]:
    count = len(c.stocks)
    if count <= c.limits.max_stocks:
        return []
    return [Finding("R4", "BREACH", PORTFOLIO,
                    f"{count} single stocks, more than {c.limits.max_stocks}: a new stock "
                    f"needs a sale of another", Decimal(count), Decimal(c.limits.max_stocks),
                    "count",
                    options=(f"Exit {count - c.limits.max_stocks} of your smallest or weakest "
                             f"stocks (see R3 and the scores in Holdings)",
                             "Before buying a new stock, pick the one it replaces"))]


def _exposure(c: _Context, rule: str, kind: Literal["theme", "sub", "country"]
              ) -> tuple[dict[str, Decimal], list[Finding]]:
    values: dict[str, Decimal] = {}
    unmapped = []
    for p in c.book.positions:
        if p.value is None:
            continue
        if p.etf:
            if kind == "theme":
                for theme, weight in c.book.lookthrough.get(p.ticker, {}).items():
                    values[theme] = values.get(theme, Decimal(0)) + p.value * weight
            continue
        profile = c.book.profiles.get(p.ticker)
        if profile is None:
            unmapped.append(p.ticker)
            continue
        key = getattr(profile, kind)
        values[key] = values.get(key, Decimal(0)) + p.value
    shares = {k: v / c.total * 100 for k, v in values.items()} if c.total else {}
    band = {"theme": c.limits.theme_cap, "sub": c.limits.subtheme_cap,
            "country": c.limits.country_cap}[kind]
    skip = c.limits.country_cap.exclude if kind == "country" else []
    label = {"theme": "theme", "sub": "sub-theme", "country": "country"}[kind]
    found = []
    for key, share in sorted(shares.items(), key=lambda item: -item[1]):
        if key in skip:
            continue
        if share > band.breach_pct:
            found.append(Finding(rule, "BREACH", key,
                                 f"The {label} {key} is {pct(share)} of the portfolio, over "
                                 f"{band.breach_pct:.0f}%: no new money into it",
                                 share, band.breach_pct,
                                 options=(f"Stop adding to {key}: new money goes to other "
                                          f"{label}s",
                                          f"Or trim about {eur((share - band.breach_pct) * c.total / 100)} "
                                          f"from its largest positions to get under "
                                          f"{band.breach_pct:.0f}%",
                                          "Count ETFs too: their look-through weight adds to it")))
        elif share > band.warn_pct:
            found.append(Finding(rule, "WARN", key,
                                 f"The {label} {key} is {pct(share)} of the portfolio, near the "
                                 f"{band.breach_pct:.0f}% cap", share, band.warn_pct,
                                 options=(f"Prefer other {label}s for new money",
                                          f"About {eur((band.breach_pct - share) * c.total / 100)} "
                                          f"of room left before the cap")))
    return shares, found + c.missing(rule, "A theme map entry", unmapped)


def _r8_options(p: Position, exit_pct: Decimal) -> tuple[str, ...]:
    return (f"Write a rating note on {p.ticker}: is the reason you bought it still true?",
            f"If it broke: consider exiting ({eur(p.value or Decimal(0))}) rather than waiting "
            f"for {abs(exit_pct):.0f}% down",
            "If it holds: say why in the note; no action needed beyond that")


def _r8(c: _Context) -> list[Finding]:
    rule, found, no_cost = c.limits.thesis_review, [], []
    today = c.book.as_of
    for p in c.stocks:
        if p.value is None:
            continue
        change = p.return_pct
        if change is None:
            no_cost.append(p.ticker)
            continue
        if change > rule.review_pct:
            continue
        notes = [n for n in c.book.ratings.get(p.ticker, ()) if n.note.strip()]
        fresh = any(n.updated >= today - timedelta(days=rule.note_max_age_days) for n in notes)
        due = c.book.review_due.get(p.ticker, today + timedelta(days=rule.review_days))
        c.review_due[p.ticker] = due
        if c.roles[p.ticker] == "Speculative" and change <= rule.spec_exit_pct:
            found.append(Finding("R8", "BREACH", p.ticker,
                                 f"Speculative {p.ticker} is {pct(change)} against cost: exit",
                                 change, rule.spec_exit_pct, higher_is_worse=False,
                                 options=(f"Exit {p.ticker} ({eur(p.value)}): the rule for "
                                          f"Speculative stocks has no review step",
                                          "Note what went wrong in Ratings, for the next "
                                          "speculative pick")))
        elif change <= rule.exit_pct and not fresh:
            found.append(Finding("R8", "BREACH", p.ticker,
                                 f"{p.ticker} is {pct(change)} against cost with no thesis note "
                                 f"in {rule.note_max_age_days} days: exit unless a fresh SWS "
                                 f"case holds", change, rule.exit_pct, higher_is_worse=False,
                                 options=(f"Exit {p.ticker} ({eur(p.value)}) if the reason you "
                                          f"bought it no longer holds",
                                          "Or pull fresh SWS numbers and write a rating note "
                                          "that makes the case to keep it",
                                          "Don't add to it while it is under review (R11)")))
        elif any(n.updated >= due - timedelta(days=rule.review_days) for n in notes):
            continue  # the written review is done
        elif today > due:
            found.append(Finding("R8", "BREACH", p.ticker,
                                 f"{p.ticker} is {pct(change)} against cost and its thesis "
                                 f"review was due {due}: write it now (a rating note)",
                                 change, rule.review_pct, higher_is_worse=False,
                                 options=_r8_options(p, rule.exit_pct)))
        else:
            found.append(Finding("R8", "WARN", p.ticker,
                                 f"{p.ticker} is {pct(change)} against cost: write a thesis "
                                 f"review (a rating note) by {due}",
                                 change, rule.review_pct, higher_is_worse=False,
                                 options=_r8_options(p, rule.exit_pct)))
    return found + c.missing("R8", "Cost basis", no_cost)


def _days(n: int) -> str:
    return f"{n} day{'' if n == 1 else 's'}"


def _recent(c: _Context, on: date) -> bool:
    return on >= c.book.as_of - timedelta(days=c.limits.history_days)


def _r9(c: _Context) -> list[Finding]:
    found = []
    for t in c.book.trades:
        if t.side != "buy" or not _recent(c, t.on):
            continue
        rating = c.book.rating_on(t.ticker, t.on)
        if rating is not None and rating.rating in SELL_RATINGS:
            found.append(Finding("R9", "BREACH", f"{t.ticker} {t.on}",
                                 f"Bought {t.ticker} on {t.on} while it was rated "
                                 f"{rating.rating} (since {rating.updated})",
                                 options=(f"Decide whether to keep {t.ticker}: update its rating "
                                          f"if your view changed, or plan the exit",
                                          "Check a trade before the next buy catches this")))
    return found


def _r10(c: _Context) -> list[Finding]:
    found, days = [], timedelta(days=c.limits.cooloff_days)
    trades = c.book.trades
    for i, later in enumerate(trades):
        if not _recent(c, later.on):
            continue
        for earlier in trades[:i]:
            if earlier.ticker != later.ticker or later.on - earlier.on > days:
                continue
            if later.side == "sell" and earlier.side == "buy":
                found.append(Finding("R10", "WARN", f"{later.ticker} {later.on}",
                                     f"Sold {later.ticker} on {later.on}, "
                                     f"{_days((later.on - earlier.on).days)} after buying it "
                                     f"on {earlier.on}",
                                     options=("Nothing to undo: note in Ratings what made you "
                                              "sell so early",)))
                break
            if later.side == "buy" and earlier.side == "sell" and earlier.emptied:
                found.append(Finding("R10", "WARN", f"{later.ticker} {later.on}",
                                     f"Bought {later.ticker} back on {later.on}, "
                                     f"{_days((later.on - earlier.on).days)} after selling all "
                                     f"of it on {earlier.on}",
                                     options=("Write down what changed since you sold (a rating "
                                              "note), so the rebuy has a reason",)))
                break
    return found


def _r12(c: _Context) -> list[Finding]:
    brake, drawdown = c.limits.drawdown_brake, c.book.drawdown
    if drawdown is None:
        c.brake_since = c.book.brake_since
        return [Finding("R12", "WARN", f"{MISSING}: prices",
                        "No price history to measure the drawdown")]
    since = c.book.brake_since
    if drawdown <= brake.trigger_pct:
        since = since or c.book.as_of
    elif since is not None and drawdown >= brake.release_pct:
        since = None
    c.brake_since = since
    if since is None:
        return []
    allowed = ", ".join(LABELS[b] for b in brake.allowed_roles)
    return [Finding("R12", "BREACH", PORTFOLIO,
                    f"The portfolio is {pct(drawdown)} below its peak (brake on since {since}): "
                    f"new money only into {allowed} until it is back above "
                    f"{brake.release_pct:.0f}%", drawdown, brake.trigger_pct,
                    higher_is_worse=False,
                    options=(f"Put new money only into {allowed} for now",
                             "Hold the rest: the brake asks for no selling, only for no new "
                             "risk",
                             "Review the Speculative and Cyclical positions' theses"))]


def evaluate(book: Book, limits: Thresholds | None = None) -> Review:
    limits = limits or thresholds()
    total = book.total
    roles = {p.ticker: book.role(p.ticker) for p in book.positions}
    weights = {p.ticker: v / total * 100 for p in book.positions
               if (v := p.value) is not None and total}
    c = _Context(book, limits, total, roles, weights)
    themes, r5 = _exposure(c, "R5", "theme")
    subthemes, r6 = _exposure(c, "R6", "sub")
    countries, r7 = _exposure(c, "R7", "country")
    findings = [*_r1(c), *_r2(c), *_r3(c), *_r4(c), *r5, *r6, *r7, *_r8(c), *_r9(c),
                *_r10(c), *_r12(c)]

    by_role: dict[str, Decimal] = {}
    for p in book.positions:
        if (value := p.value) is not None:
            name: str = roles[p.ticker] or "Unclassified"
            by_role[name] = by_role.get(name, Decimal(0)) + value
    allocation = []
    for name in [*limits.roles, "Unclassified"]:
        value = by_role.get(name, Decimal(0))
        if name == "Unclassified" and not value:
            continue
        share = value / total * 100 if total else Decimal(0)
        band = limits.roles.get(name)  # type: ignore[call-overload]
        low, high = (band.min_pct, band.max_pct) if band else (None, None)
        allocation.append(Allocation(name, value, share, low, high,
                                     (low is not None and share < low)
                                     or (high is not None and share > high)))
    stale_after = timedelta(days=limits.sws_stale_days)
    stale = tuple(sorted(p.ticker for p in book.positions if (s := book.sws.get(p.ticker))
                         and s.source == "SWS" and book.as_of - s.pulled_on > stale_after))
    return Review(book, total, tuple(findings), roles, weights, themes, subthemes, countries,
                  tuple(allocation), stale, c.first_flagged, c.review_due, c.brake_since)
