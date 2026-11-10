"""The screener's universe (Phase 4): every stock of €1B or more tradable on Scalable's
venues, worked through in time-boxed batches. Each batch first classifies new ISINs (once),
then re-checks market caps (monthly), then scores the eligible stocks (weekly)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Protocol

MIN_CAP = Decimal("1e9")  # EUR
CAP_EVERY = timedelta(days=28)
SCORE_EVERY = timedelta(days=6)
BUDGET = 13 * 60  # seconds per batch: the jobs Lambda stops at 15 minutes
CLASSIFY_BATCH = 100
GIVE_UP = 100  # empty answers in a row mean an outage or rate limit (longest real gap: 27 stocks)
CANDIDATE_TOTAL = 22  # a clear opportunity: this score or more, quality gate passed, trend up
CANDIDATES = 5
# The watchlist kept as the 3️⃣ Watchlist portfolio in Simply Wall St (max 30 holdings there)
SWS_WATCHLIST = 30
SWS_WATCH_TOTAL = 21  # qualifies: quality gate passed, this score or more, trend not down
SWS_SECTOR_MAX = 6  # new names fill a slot only while their sector has fewer than this


class Venues(Protocol):
    def tradable(self) -> set[str] | None:
        """ISINs of shares tradable on gettex or Xetra; None if the lists couldn't be read."""
        ...
