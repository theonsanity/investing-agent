"""Pre-trade check (spec §6): simulate the trade, rerun the rules, compare.

A breach the trade creates or worsens → BLOCK; a warning → WARN; otherwise PASS.
"BLOCK" is advice: the app cannot stop a trade in Scalable.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Literal

from investing_agent.book import Book, Line, Position, Trade
from investing_agent.roles import LABELS
from investing_agent.inputs import Role, Thresholds, thresholds
from investing_agent.rules import (SELL_RATINGS, SEVERITY, Finding, Review, eur, evaluate)

Verdict = Literal["PASS", "WARN", "BLOCK"]
Side = Literal["buy", "sell"]
# Rules compared before and after the trade. R4, R8–R12 are judged on the trade itself.
COMPARED = frozenset({"R1", "R2", "R3", "R5", "R6", "R7"})
SEARCH_STEPS = 32


@dataclass(frozen=True)
class Check:
    verdict: Verdict
    fired: tuple[Finding, ...]
    position_value: Decimal  # after the trade, EUR
    weight: Decimal  # % of the portfolio after the trade
    role: Role | None
    signal: str | None  # buy_zone, fair, expensive, unknown; None for ETFs
    falling: bool
    theme: str | None
    theme_pct: Decimal | None
    max_pass: Decimal | None  # largest buy (EUR) or sale (shares) that would PASS
    after: Review


def _price(position: Position) -> Line | None:
    """The line a trade goes through: the one with the most shares and a price."""
    priced = [line for line in position.lines if line.price]
    return max(priced, key=lambda line: line.shares) if priced else None


def simulate(book: Book, side: Side, ticker: str, size: Decimal) -> Book:
    """`size` is EUR for a buy, shares for a sell."""
    held = book.position(ticker)
    others = tuple(p for p in book.positions if p.ticker != ticker)
    if side == "buy":
        if held is None:
            new = Position(ticker, ticker, ticker in book.lookthrough,
                           (Line(ticker, size, Decimal(1)),), size)
        else:
            line = _price(held)
            if line is None or line.price is None:
                raise ValueError(f"{ticker} has no recent price to size the buy")
            new = replace(held, lines=tuple(
                replace(x, shares=x.shares + size / line.price) if x == line else x
                for x in held.lines), cost=None if held.cost is None else held.cost + size)
        trade = Trade(book.as_of, ticker, "buy", size)
        return replace(book, positions=tuple(sorted((*others, new), key=lambda p: p.ticker)),
                       trades=(*book.trades, trade))
    if held is None:
        raise ValueError(f"{ticker} is not held")
    line = _price(held)
    if line is None or line.price is None:
        raise ValueError(f"{ticker} has no recent price")
    if size > line.shares:
        raise ValueError(f"only {line.shares.normalize():f} shares of {ticker} are held")
    shares = sum((x.shares for x in held.lines), Decimal(0))
    left = tuple(replace(x, shares=x.shares - size) if x == line else x for x in held.lines)
    left = tuple(x for x in left if x.shares > 0)
    trade = Trade(book.as_of, ticker, "sell", size * line.price, emptied=not left)
    positions = others if not left else (*others, replace(
        held, lines=left, cost=None if held.cost is None else held.cost * (1 - size / shares)))
    return replace(book, positions=tuple(sorted(positions, key=lambda p: p.ticker)),
                   trades=(*book.trades, trade))


def _trade_rules(book: Book, before: Review, side: Side, ticker: str, size: Decimal,
                 limits: Thresholds) -> list[Finding]:
    found = []
    today = book.as_of
    cooloff = timedelta(days=limits.cooloff_days)
    held = book.position(ticker)
    mine = [t for t in book.trades if t.ticker == ticker]
    if side == "sell":
        last_buy = max((t.on for t in mine if t.side == "buy"), default=None)
        if last_buy and today - last_buy <= cooloff:
            found.append(Finding("R10", "WARN", ticker,
                                 f"Bought {ticker} on {last_buy}, under {limits.cooloff_days} "
                                 f"days ago: write down what broke the thesis before selling"))
        return found

    rating = book.rating_on(ticker, today)
    if rating and rating.rating in SELL_RATINGS:
        found.append(Finding("R9", "BREACH", ticker,
                             f"{ticker} is rated {rating.rating} (since {rating.updated}): "
                             f"no buying"))
    exits = [t.on for t in mine if t.side == "sell" and t.emptied]
    if exits and today - max(exits) <= cooloff:
        found.append(Finding("R10", "WARN", ticker,
                             f"Sold all {ticker} on {max(exits)}, under {limits.cooloff_days} "
                             f"days ago: write down what changed before buying back"))
    etf = held.etf if held else ticker in book.lookthrough
    role = "ETF" if etf else book.role(ticker)
    stocks = sum(1 for p in book.positions if not p.etf)
    if held is None and role != "ETF" and stocks >= limits.max_stocks:
        found.append(Finding("R4", "WARN", ticker,
                             f"{stocks} single stocks already (max {limits.max_stocks}): pair "
                             f"this buy with a sale of another stock", Decimal(stocks + 1),
                             Decimal(limits.max_stocks), "count"))
    if role != "ETF":
        if role is None:
            found.append(Finding("R11", "WARN", ticker,
                                 f"No company data to give {ticker} a role: its tranche size "
                                 f"is unknown"))
        elif held is None:
            largest = limits.roles[role].max_eur
            if largest is not None and size > largest * limits.tranche_fraction:
                first = largest * limits.tranche_fraction
                found.append(Finding("R11", "WARN", ticker,
                                     f"New position: first tranche ≤ {eur(first)} (⅓ of the "
                                     f"{LABELS[role]} max {eur(largest)})", size, first, "EUR"))
        else:
            opened = max((t.on for t in mine if t.side == "sell" and t.emptied), default=None)
            buys = [t.on for t in mine if t.side == "buy" and (opened is None or t.on > opened)]
            if len(buys) == 1:
                reported = [d for d in book.earnings.get(ticker, ()) if buys[0] < d <= today]
                if not reported:
                    upcoming = [d for d in book.earnings.get(ticker, ()) if d > today]
                    when = f" ({min(upcoming)})" if upcoming else ""
                    found.append(Finding("R11", "WARN", ticker,
                                         f"Second tranche of {ticker} only after its next "
                                         f"earnings report{when}"))
            value = held.value
            if (value is not None and held.cost is not None and value < held.cost
                    and role == "Speculative"):
                found.append(Finding("R11", "BREACH", ticker,
                                     f"{ticker} is Speculative and below cost: no averaging down"))
        sig = book.signals.get(ticker)
        if sig is not None and sig.zone == "expensive":
            found.append(Finding("R11", "WARN", ticker,
                                 f"Valuation signal: {ticker} trades above fair value "
                                 f"({abs(sig.discount_pct or 0):.0f}% over): wait for a better "
                                 f"price"))
        if sig is not None and sig.falling:
            found.append(Finding("R11", "WARN", ticker,
                                 f"Valuation signal: {ticker}'s trend is down: wait for it to "
                                 f"turn before adding"))
    if before.brake_since is not None and role not in limits.drawdown_brake.allowed_roles:
        allowed = ", ".join(LABELS[b] for b in limits.drawdown_brake.allowed_roles)
        found.append(Finding("R12", "BREACH", ticker,
                             f"Drawdown brake is on: new money only into {allowed}"))
    return found


def _fired(book: Book, before: Review, side: Side, ticker: str, size: Decimal,
           limits: Thresholds) -> tuple[list[Finding], Review]:
    after = evaluate(simulate(book, side, ticker, size), limits)
    earlier = {f.key: f for f in before.findings if f.rule in COMPARED}
    # A sale's proceeds stay as cash: other holdings' shares only look bigger because the
    # total leaves out cash, so a sale is judged on the stock sold alone.
    fired = [f for f in after.findings if f.rule in COMPARED and f.status != "OK"
             and (side == "buy" or f.subject == ticker)
             and (f.key not in earlier or f.worse_than(earlier[f.key]))]
    return fired + _trade_rules(book, before, side, ticker, size, limits), after


def _verdict(fired: list[Finding]) -> Verdict:
    worst = max((SEVERITY[f.status] for f in fired), default=0)
    return "BLOCK" if worst == 2 else "WARN" if worst == 1 else "PASS"


def _largest_pass(book: Book, before: Review, side: Side, ticker: str, upper: Decimal,
                  limits: Thresholds, unit: Decimal) -> Decimal | None:
    def passes(size: Decimal) -> bool:
        return _verdict(_fired(book, before, side, ticker, size, limits)[0]) == "PASS"

    low = unit
    if upper < low or not passes(low):
        return None
    if passes(upper):
        return upper
    high = upper
    for _ in range(SEARCH_STEPS):
        middle = (low + high) / 2
        if passes(middle):
            low = middle
        else:
            high = middle
        if high - low < unit:
            break
    found = (low / unit).to_integral_value(ROUND_DOWN) * unit
    return found + unit if found + unit <= upper and passes(found + unit) else found


def check(book: Book, side: Side, ticker: str, size: Decimal,
          limits: Thresholds | None = None) -> Check:
    limits = limits or thresholds()
    before = evaluate(book, limits)
    fired, after = _fired(book, before, side, ticker, size, limits)
    if side == "buy":
        upper = max(size, after.total)
        unit = Decimal(10)
    else:
        held = book.position(ticker)
        line = _price(held) if held else None
        upper = line.shares if line else Decimal(0)
        unit = Decimal(1) if upper >= 1 else upper
    largest = _largest_pass(book, before, side, ticker, upper, limits, unit) if unit else None
    position = after.book.position(ticker)
    value = position.value if position and position.value is not None else Decimal(0)
    profile = book.profiles.get(ticker)
    theme = profile.theme if profile else None
    return Check(_verdict(fired), tuple(fired), value, after.weights.get(ticker, Decimal(0)),
                 book.role(ticker) or ("ETF" if ticker in book.lookthrough else None),
                 sig.zone if (sig := book.signals.get(ticker)) else None,
                 bool(sig and sig.falling), theme,
                 after.themes.get(theme) if theme else None, largest, after)
