"""The book: everything the 12 rules read, as one plain value.

Built from the database each evening (and on each screen load), saved as a snapshot for the
live check, and re-priced from live quotes without touching the database.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

import sqlalchemy as sa
from pydantic import TypeAdapter
from sqlalchemy.dialects.postgresql import insert

from investing_agent import risk, scalable, scores, tax
from investing_agent.inputs import Profile, Role, Thresholds, thresholds
from investing_agent.roles import Signal, auto_profile, propose, signal
from investing_agent.market import Fundamentals, MarketData, close_on_or_before
from investing_agent.store import (lookthrough, position_tickers, profiles, ratings, roles_table,
                                   rule_state, sws_values)

RECENT = timedelta(days=7)  # a close older than this counts as missing
PORTFOLIO = "PORTFOLIO"  # rule_state ticker for portfolio-wide state (R12)


@dataclass(frozen=True)
class Sws:
    pulled_on: date
    discount_pct: Decimal
    growth_pct: Decimal
    weekly_vol_pct: Decimal | None = None
    health_score: int | None = None
    future_score: int | None = None
    profitable: bool | None = None
    source: Literal["SWS", "Yahoo"] = "SWS"  # entered by hand, or estimated from Yahoo


def weekly_vol(closes: Mapping[date, Decimal]) -> Decimal | None:
    """Standard deviation of week-on-week returns over the closes given, in %: the measure
    SWS calls weekly volatility. Each week is its last close."""
    weekly: dict[tuple[int, int], Decimal] = {}
    for day in sorted(closes):
        weekly[day.isocalendar()[:2]] = closes[day]
    prices = list(weekly.values())
    returns = [b / a - 1 for a, b in zip(prices, prices[1:]) if a]
    if len(returns) < 20:
        return None
    mean = sum(returns, Decimal(0)) / len(returns)
    variance = sum(((r - mean) ** 2 for r in returns), Decimal(0)) / (len(returns) - 1)
    return variance.sqrt() * 100


def estimate(company: Fundamentals | None, closes: Mapping[date, Decimal],
             as_of: date) -> Sws | None:
    """Bucket inputs from Yahoo, for stocks without SWS numbers: the discount to the analysts'
    mean target price (SWS uses its own DCF fair value), next year's forecast earnings growth
    (revenue growth when there is none), the health category of the score, and the latest
    net income. None without a target price or a growth forecast."""
    if company is None or not company.price or not company.target_price:
        return None
    growth = company.eps_growth_next if company.eps_growth_next is not None \
        else company.revenue_growth_next
    if growth is None:
        return None
    net_income = [v for v in company.series("net_income") if v is not None]
    return Sws(as_of, (company.target_price - company.price) / company.target_price * 100,
               growth * 100, weekly_vol(closes), scores.score(company).axis("health"),
               None, net_income[-1] > 0 if net_income else None, "Yahoo")


@dataclass(frozen=True)
class Line:
    """One ISIN inside a logical position (NVIDIA: the share and the CDR)."""
    isin: str
    shares: Decimal
    price: Decimal | None  # EUR; None when no recent price


@dataclass(frozen=True)
class Position:
    ticker: str
    name: str
    etf: bool
    lines: tuple[Line, ...]
    cost: Decimal | None  # moving-average cost of the shares held, EUR, fees included

    @property
    def value(self) -> Decimal | None:
        if any(line.price is None for line in self.lines):
            return None
        return sum((line.shares * line.price for line in self.lines if line.price is not None),
                   Decimal(0))

    @property
    def return_pct(self) -> Decimal | None:
        value = self.value
        if value is None or not self.cost:
            return None
        return (value / self.cost - 1) * 100


@dataclass(frozen=True)
class Trade:
    on: date
    ticker: str
    side: Literal["buy", "sell"]
    amount: Decimal  # EUR, shares × price
    emptied: bool = False  # a sell that closed the position


@dataclass(frozen=True)
class RatingNote:
    updated: date
    rating: str
    note: str


@dataclass(frozen=True)
class Book:
    as_of: date
    positions: tuple[Position, ...]
    profiles: dict[str, Profile] = field(default_factory=dict)
    lookthrough: dict[str, dict[str, Decimal]] = field(default_factory=dict)
    sws: dict[str, Sws] = field(default_factory=dict)  # latest pull per ticker
    ratings: dict[str, tuple[RatingNote, ...]] = field(default_factory=dict)  # oldest first
    trades: tuple[Trade, ...] = ()
    earnings: dict[str, tuple[date, ...]] = field(default_factory=dict)
    first_flagged: dict[str, date] = field(default_factory=dict)  # R3
    review_due: dict[str, date] = field(default_factory=dict)  # R8
    brake_since: date | None = None  # R12
    drawdown: Decimal | None = None  # % below the performance peak, ≤ 0
    priced_at: str | None = None  # when the prices were taken, for messages
    roles: dict[str, Role] = field(default_factory=dict)  # in force (override, stored, or proposed)
    proposed: dict[str, Role] = field(default_factory=dict)  # what this week's data points to
    overridden: tuple[str, ...] = ()  # tickers whose role you set by hand
    signals: dict[str, Signal] = field(default_factory=dict)
    cash: Decimal = Decimal(0)  # broker cash from the export; shown, not in any rule

    def role(self, ticker: str) -> Role | None:
        found = self.roles.get(ticker)
        if found is None and (held := self.position(ticker)) is not None and held.etf:
            return "ETF"
        return found

    @property
    def total(self) -> Decimal:
        """Shares × price of every priced position; cash is not part of it. Every rule's
        share is of this."""
        return sum((v for p in self.positions if (v := p.value) is not None), Decimal(0))

    def position(self, ticker: str) -> Position | None:
        return next((p for p in self.positions if p.ticker == ticker), None)

    def rating_on(self, ticker: str, day: date) -> RatingNote | None:
        found = None
        for entry in self.ratings.get(ticker, ()):
            if entry.updated <= day:
                found = entry
        return found

    def repriced(self, prices: Mapping[str, Decimal], priced_at: str) -> Book:
        """The same book at live prices. A drawdown moves with the portfolio's value: no money
        flows during a trading day, so the performance index scales with it."""
        before = self.total + self.cash  # the drawdown is of the account, cash included
        positions = tuple(replace(p, lines=tuple(
            replace(line, price=prices.get(line.isin, line.price)) for line in p.lines))
            for p in self.positions)
        moved = replace(self, positions=positions, priced_at=priced_at)
        if self.drawdown is not None and before > 0:
            level = (1 + self.drawdown / 100) * (moved.total + moved.cash) / before
            moved = replace(moved, drawdown=min((level - 1) * 100, Decimal(0)))
        return moved


_JSON = TypeAdapter(Book)


def to_json(book: Book) -> bytes:
    return _JSON.dump_json(book)


def from_json(data: bytes) -> Book:
    return _JSON.validate_json(data)


def load(engine: sa.Engine, market: MarketData, rows: list[scalable.BrokerRow],
         as_of: date, limits: Thresholds | None = None,
         cash: risk.CashAnchor | None = None) -> Book:
    limits = limits or thresholds()
    with engine.connect() as db:
        mapped: dict[str, str] = {r.isin: r.ticker
                                  for r in db.execute(sa.select(position_tickers))}
        profile_rows = {r.ticker: Profile(theme=r.theme, sub=r.sub, country=r.country,
                                          speculative=r.speculative,
                                          scalable_tag=r.scalable_tag)
                        for r in db.execute(sa.select(profiles))}
        weights: dict[str, dict[str, Decimal]] = {}
        for r in db.execute(sa.select(lookthrough)):
            weights.setdefault(r.ticker, {})[r.theme] = Decimal(r.weight)
        latest: dict[str, Sws] = {}
        for r in db.execute(sa.select(sws_values).order_by(sws_values.c.pulled_on)):
            latest[r.ticker] = Sws(r.pulled_on, Decimal(r.discount_pct), Decimal(r.growth_pct),
                                   None if r.weekly_vol_pct is None else Decimal(r.weekly_vol_pct),
                                   r.health_score, r.future_score, r.profitable)
        notes: dict[str, list[RatingNote]] = {}
        for r in db.execute(sa.select(ratings).order_by(ratings.c.updated)):
            notes.setdefault(r.ticker, []).append(RatingNote(r.updated, r.rating, r.note))
        state = db.execute(sa.select(rule_state)).all()
        stored_roles = {r.ticker: r for r in db.execute(sa.select(roles_table))}

    def ticker(isin: str) -> str:
        return mapped.get(isin, isin)

    try:
        average = tax.average_cost(scalable.tax_transactions(rows))
    except ValueError:  # e.g. a sell without its buy in the export: cost unknown
        average = {}
    grouped: dict[str, list[tuple[scalable.Holding, Decimal | None]]] = {}
    for h in scalable.holdings(rows, as_of):
        close = close_on_or_before(market.daily_closes(h.isin, as_of - RECENT, as_of), as_of)
        grouped.setdefault(ticker(h.isin), []).append((h, close))
    positions = []
    for name, held in grouped.items():
        costs = [average.get(h.isin) for h, _ in held]
        cost = (None if any(c is None for c in costs) else
                sum((h.quantity * c for (h, _), c in zip(held, costs) if c is not None),
                    Decimal(0)))
        positions.append(Position(
            name, held[0][0].name, held[0][0].asset is tax.AssetClass.EQUITY_ETF,
            tuple(Line(h.isin, h.quantity, close) for h, close in held), cost))

    # Company data and score per stock, from the listing with data (NVIDIA's CDR has none).
    companies: dict[str, tuple[str, Fundamentals]] = {}
    for p in positions:
        for line in sorted(p.lines, key=lambda x: x.shares, reverse=True):
            if not p.etf and (company := market.fundamentals(line.isin)) is not None:
                companies[p.ticker] = (line.isin, company)
                break
    proposed: dict[str, Role] = {}
    trends: dict[str, str | None] = {}
    for p in positions:
        found_company = companies.get(p.ticker)
        company = found_company[1] if found_company else None
        if p.ticker not in profile_rows and found_company is not None:
            auto = auto_profile(company, found_company[0])
            if auto is not None:
                profile_rows[p.ticker] = auto
        score = None
        if company is not None:
            others = [c for t, (_, c) in companies.items() if t != p.ticker]
            score = scores.score(company, scores.Peers.of(company, others))
        role = propose(p.etf, profile_rows.get(p.ticker), company, score, limits)
        if role is not None:
            proposed[p.ticker] = role
        isin = found_company[0] if found_company else p.lines[0].isin
        trends[p.ticker] = scores.trend(market.daily_closes(isin, as_of - timedelta(days=400),
                                                            as_of))
    in_force: dict[str, Role] = {}
    overridden = []
    for p in positions:
        row = stored_roles.get(p.ticker)
        if row is not None and row.override:
            in_force[p.ticker] = row.override
            overridden.append(p.ticker)
        elif row is not None and row.role:
            in_force[p.ticker] = row.role
        elif p.ticker in proposed:
            in_force[p.ticker] = proposed[p.ticker]

    # Stocks without SWS numbers get Yahoo estimates; SWS numbers without a weekly
    # volatility get it from a year of closes (spec R1).
    for p in positions:
        if p.etf:
            continue
        # The listing with the most shares first; NVIDIA's CDR has no analyst data, its share does.
        lines = sorted(p.lines, key=lambda x: x.shares, reverse=True)
        closes = {line.isin: market.daily_closes(line.isin, as_of - timedelta(days=365), as_of)
                  for line in lines}
        entered = latest.get(p.ticker)
        if entered is None:
            for line in lines:
                found = estimate(market.fundamentals(line.isin), closes[line.isin], as_of)
                if found is not None:
                    latest[p.ticker] = found
                    break
        elif entered.weekly_vol_pct is None:
            vol = next((v for line in lines if (v := weekly_vol(closes[line.isin])) is not None),
                       None)
            latest[p.ticker] = replace(entered, weekly_vol_pct=vol)

    earnings = {p.ticker: tuple(sorted({d for line in p.lines
                                        for d in market.earnings_dates(line.isin)}))
                for p in positions if not p.etf}
    return Book(
        as_of=as_of, positions=tuple(sorted(positions, key=lambda p: p.ticker)),
        profiles=profile_rows, lookthrough=weights, sws=latest,
        ratings={t: tuple(n) for t, n in notes.items()},
        trades=_trades(rows, ticker, as_of), earnings=earnings,
        first_flagged={r.ticker: r.first_flagged for r in state
                       if r.rule_id == "R3" and r.first_flagged},
        review_due={r.ticker: r.review_due for r in state if r.rule_id == "R8" and r.review_due},
        brake_since=next((r.first_flagged for r in state
                          if r.rule_id == "R12" and r.ticker == PORTFOLIO), None),
        drawdown=risk.drawdown(rows, market, as_of, cash),
        cash=risk.cash_balance(rows, as_of, cash),
        priced_at=f"closing prices of {as_of.isoformat()}",
        roles=in_force, proposed=proposed, overridden=tuple(overridden),
        signals={p.ticker: signal(latest[p.ticker].discount_pct if p.ticker in latest else None,
                                  trends.get(p.ticker), limits)
                 for p in positions if not p.etf})


def _trades(rows: list[scalable.BrokerRow], ticker: Callable[[str], str],
            as_of: date) -> tuple[Trade, ...]:
    held: dict[str, Decimal] = {}
    trades = []
    for row in scalable.without_round_trip_transfers(rows):
        if row.on > as_of or row.type not in scalable.POSITION_TYPES:
            continue
        name = ticker(row.isin)
        held[name] = held.get(name, Decimal(0)) + row.share_change
        if row.type in ("Buy", "Sell"):
            trades.append(Trade(row.on, name, "buy" if row.type == "Buy" else "sell",
                                row.shares * row.price,
                                emptied=row.type == "Sell" and held[name] <= 0))
    return tuple(trades)


def save_state(engine: sa.Engine, first_flagged: Mapping[str, date],
               review_due: Mapping[str, date], brake_since: date | None) -> None:
    """Replace the dates rules carry between runs."""
    values = ([{"rule_id": "R3", "ticker": t, "first_flagged": d, "review_due": None}
               for t, d in first_flagged.items()]
              + [{"rule_id": "R8", "ticker": t, "first_flagged": None, "review_due": d}
                 for t, d in review_due.items()]
              + ([{"rule_id": "R12", "ticker": PORTFOLIO, "first_flagged": brake_since,
                   "review_due": None}] if brake_since else []))
    with engine.begin() as db:
        db.execute(sa.delete(rule_state))
        if values:
            db.execute(sa.insert(rule_state).values(values))


def save_roles(engine: sa.Engine, book: Book, limits: Thresholds | None = None) -> dict[str, str]:
    """The weekly role update, after fresh scores: a different role takes over only after
    role_change_weeks scorings in a row. Returns the roles that changed."""
    from investing_agent.roles import next_role

    limits = limits or thresholds()
    changed = {}
    with engine.begin() as db:
        stored = {r.ticker: r for r in db.execute(sa.select(roles_table))}
        for p in book.positions:
            if p.etf:
                continue
            row = stored.get(p.ticker)
            role, pending, streak = next_role(
                row.role if row else None, row.pending if row else None,
                row.streak if row else 0, book.proposed.get(p.ticker), limits)
            if row is not None and row.role and role != row.role:
                changed[p.ticker] = f"{row.role} → {role}"
            values = {"role": role, "pending": pending, "streak": streak}
            db.execute(insert(roles_table).values(ticker=p.ticker, override=None, **values)
                       .on_conflict_do_update(index_elements=["ticker"], set_=values))
    return changed


def set_override(engine: sa.Engine, ticker: str, role: Role | None) -> None:
    with engine.begin() as db:
        db.execute(insert(roles_table).values(ticker=ticker, role=None, pending=None, streak=0,
                                              override=role)
                   .on_conflict_do_update(index_elements=["ticker"], set_={"override": role}))
