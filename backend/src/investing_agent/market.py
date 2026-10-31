"""Market-data gateway: the only way the rest of the system sees prices and events.

A production adapter and the test fake implement this protocol.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Protocol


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


def close_on_or_before(closes: dict[date, Decimal], day: date,
                       max_age: timedelta = timedelta(days=7)) -> Decimal | None:
    """The last known close at `day`, so weekends and holidays fall back to Friday.
    None when the newest close is older than `max_age` (series stopped or has a gap)."""
    known = [d for d in closes if day - max_age <= d <= day]
    return closes[max(known)] if known else None
