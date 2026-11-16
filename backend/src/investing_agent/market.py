"""Market-data gateway: the only way the rest of the system sees prices and events.

A production adapter and the test fake implement this protocol.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Protocol

Series = list[Decimal | None]


@dataclass(frozen=True)
class EarningsEvent:
    when: datetime  # UTC, naive
    eps_estimate: Decimal | None
    eps_reported: Decimal | None  # None until reported


@dataclass(frozen=True)
class DividendEvent:
    """A dividend: you must hold the stock before `ex_date` to receive it."""
    ex_date: date
    pay_date: date | None  # announced payment date; unknown for most past dividends
    amount: Decimal | None  # per share, in `currency`; for an announced one, the last paid
    currency: str | None


@dataclass(frozen=True)
class Listing:
    """What an ISIN is, from an identifier lookup: only stocks enter the universe."""
    name: str
    stock: bool
    tickers: tuple[str, ...]  # how the market data source finds it again


@dataclass(frozen=True)
class Release:
    """A company's earnings press release, e.g. the exhibit of an SEC 8-K (Item 2.02)."""
    published: datetime  # UTC, naive
    source: str  # e.g. "SEC 8-K"
    url: str
    text: str


@dataclass(frozen=True)
class NewsItem:
    published: datetime
    title: str
    publisher: str
    summary: str  # one value per year in Fundamentals.years, oldest first


@dataclass(frozen=True)
class Fundamentals:
    """What the scoring needs about one company. Statement figures are in the reporting
    currency; prices, targets and dividends per share in the trading currency. Ratios
    that would mix the two come precomputed from the source (pe, peg, ev_ebitda)."""

    name: str
    sector: str | None
    years: list[int]
    annual: dict[str, Series] = field(default_factory=dict)
    # revenue, eps, net_income, operating_income, ebitda, interest_expense, total_debt,
    # cash, current_assets, current_liabilities, equity, invested_capital, shares,
    # free_cash_flow, operating_cash_flow, dividends_paid (positive amounts)
    price: Decimal | None = None
    pe: Decimal | None = None
    pe_history: Series = field(default_factory=list)  # year-end P/E, oldest first
    peg: Decimal | None = None
    ev_ebitda: Decimal | None = None
    target_price: Decimal | None = None
    revenue_growth_next: Decimal | None = None  # fraction, analysts' next fiscal year
    eps_growth_next: Decimal | None = None
    dividend_yield: Decimal | None = None  # fraction
    dividends_per_share: dict[int, Decimal] = field(default_factory=dict)  # calendar year
    revenue_estimate_quarter: Decimal | None = None  # analysts, the quarter being reported next
    industry: str | None = None  # e.g. "Semiconductors", as Yahoo names it
    country: str | None = None  # headquarters, e.g. "United States"

    def series(self, metric: str) -> Series:
        return self.annual.get(metric) or [None] * len(self.years)


class MarketData(Protocol):
    def daily_closes(self, isin: str, start: date, end: date) -> dict[date, Decimal]:
        """Closing prices in EUR for trading days in [start, end]; empty if unknown."""
        ...

    def earnings_dates(self, isin: str) -> list[date]:
        """Past report dates, as far back as the source goes."""
        ...

    def sector(self, isin: str) -> str | None:
        """Sector name for a single stock; None if unknown."""
        ...

    def fundamentals(self, isin: str) -> Fundamentals | None:
        """Annual statements, estimates and ratios for a company; None for ETFs/unknown."""
        ...

    def news(self, isin: str) -> list[NewsItem]:
        """Recent headlines about the company, newest first; empty if none."""
        ...

    def earnings_events(self, isin: str) -> list[EarningsEvent]:
        """Past and announced earnings reports with estimates, oldest first."""
        ...

    def dividends(self, isin: str) -> list[DividendEvent]:
        """The last year's dividends and the next announced one, oldest first."""
        ...

    def earnings_release(self, isin: str, since: datetime) -> Release | None:
        """The earnings press release published since `since` (UTC), if any."""
        ...

    def describe(self, isins: Sequence[str]) -> dict[str, Listing]:
        """What each ISIN is; ISINs the lookup failed for are missing (try again later)."""
        ...

    def remember(self, isin: str, tickers: tuple[str, ...]) -> None:
        """Tickers an earlier describe() found, so they aren't looked up again."""
        ...

    def market_cap(self, isin: str) -> Decimal | None:
        """Market capitalisation in EUR."""
        ...

    def live_prices(self, isins: Sequence[str]) -> dict[str, Decimal]:
        """Latest traded price in EUR per ISIN, during market hours; missing ones left out."""
        ...

    def forget(self, isin: str) -> None:
        """Drop what is cached for this ISIN (the universe passes thousands through)."""
        ...

    def per_eur(self, currency: str) -> Decimal | None:
        """The latest ECB rate: units of `currency` per euro; None if unavailable."""
        ...


def close_on_or_before(closes: dict[date, Decimal], day: date,
                       max_age: timedelta = timedelta(days=7)) -> Decimal | None:
    """The last known close at `day`, so weekends and holidays fall back to Friday.
    None when the newest close is older than `max_age` (series stopped or has a gap)."""
    known = [d for d in closes if day - max_age <= d <= day]
    return closes[max(known)] if known else None
