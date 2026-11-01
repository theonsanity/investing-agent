"""Market data kept in Postgres. Screens read only from here; the source (Yahoo and friends)
is asked once per instrument and then by the refresh jobs, never while a screen waits.

Reads go through an in-memory copy of all stored instruments, loaded in a few queries and
kept for CACHE_FOR: through the RDS Data API every query is a network round trip, and a
screen like the risk view asks for hundreds of price series.
"""

from __future__ import annotations

import dataclasses
import json
import time
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from investing_agent.market import (EarningsEvent, Fundamentals, Listing, MarketData, NewsItem,
                                    Release)
from investing_agent.store import market_events, market_fundamentals, market_series

OVERLAP = timedelta(days=7)  # re-fetch the last week on refresh: late corrections, splits
CACHE_FOR = 600.0  # seconds; the refresh jobs run in another process
PAGE = 20  # instruments per query: a Data API response is capped at 1 MB


@dataclasses.dataclass
class _Series:
    closes: dict[date, Decimal]
    sector: str | None
    earnings: list[date]
    events: list[EarningsEvent] = dataclasses.field(default_factory=list)


class StoredMarket:
    def __init__(self, engine: sa.Engine, source: MarketData,
                 history_start: date = date(2021, 1, 1)) -> None:
        self.engine, self.source, self.history_start = engine, source, history_start
        self._series: dict[str, _Series] = {}
        self._fundamentals: dict[str, Fundamentals | None] = {}
        self._loaded_at = -CACHE_FOR

    # Reads -----------------------------------------------------------------------------

    def daily_closes(self, isin: str, start: date, end: date) -> dict[date, Decimal]:
        return {d: p for d, p in self._get(isin).closes.items() if start <= d <= end}

    def earnings_dates(self, isin: str) -> list[date]:
        return self._get(isin).earnings

    def sector(self, isin: str) -> str | None:
        return self._get(isin).sector

    def earnings_events(self, isin: str) -> list[EarningsEvent]:
        return self._get(isin).events

    def news(self, isin: str) -> list[NewsItem]:
        """Headlines are read fresh from the source: they only matter on the day."""
        return self.source.news(isin)

    def earnings_release(self, isin: str, since: datetime) -> Release | None:
        """Read fresh from the source, like headlines."""
        return self.source.earnings_release(isin, since)

    # The universe is stored by the app itself (instruments table), not cached here.
    def describe(self, isins: Sequence[str]) -> dict[str, Listing]:
        return self.source.describe(isins)

    def remember(self, isin: str, tickers: tuple[str, ...]) -> None:
        self.source.remember(isin, tickers)

    def market_cap(self, isin: str) -> Decimal | None:
        return self.source.market_cap(isin)

    def forget(self, isin: str) -> None:
        self.source.forget(isin)

    def fundamentals(self, isin: str) -> Fundamentals | None:
        self._load()
        if isin not in self._fundamentals:
            return self._fetch_fundamentals(isin)
        return self._fundamentals[isin]

    def _get(self, isin: str) -> _Series:
        self._load()
        if isin not in self._series:
            self._fetch(isin, self.history_start)
        return self._series[isin]

    def _load(self) -> None:
        if time.monotonic() - self._loaded_at < CACHE_FOR:
            return
        with self.engine.connect() as db:
            isins = [i for (i,) in db.execute(sa.select(market_series.c.isin))]
            companies = [i for (i,) in db.execute(sa.select(market_fundamentals.c.isin))]
            series: dict[str, _Series] = {}
            for page in _pages(isins):
                for row in db.execute(sa.select(market_series)
                                      .where(market_series.c.isin.in_(page))):
                    series[row.isin] = _series_from_row(row.closes, row.sector, row.earnings)
            for page in _pages(isins):
                for isin, events in db.execute(sa.select(market_events)
                                               .where(market_events.c.isin.in_(page))):
                    if isin in series:
                        series[isin].events = _events_from_json(events)
            fundamentals: dict[str, Fundamentals | None] = {}
            for page in _pages(companies):
                for isin, data in db.execute(sa.select(market_fundamentals)
                                             .where(market_fundamentals.c.isin.in_(page))):
                    fundamentals[isin] = _from_json(data)
        self._series, self._fundamentals = series, fundamentals
        self._loaded_at = time.monotonic()

    # Writes (refresh jobs, and the first look at a new instrument) ----------------------

    def refresh(self, isins: Iterable[str]) -> None:
        """Fetch what is new since the last stored close, plus a week of overlap."""
        self._load()
        for isin in sorted(set(isins)):
            known = self._series.get(isin)
            last = max(known.closes) if known and known.closes else None
            self._fetch(isin, (last - OVERLAP) if last else self.history_start)

    def refresh_fundamentals(self, isins: Iterable[str]) -> None:
        """Weekly: statements change quarterly, estimates more often but slowly."""
        for isin in sorted(set(isins)):
            self._fetch_fundamentals(isin)

    def _fetch(self, isin: str, start: date) -> None:
        closes = dict(self._series[isin].closes) if isin in self._series else {}
        closes.update(self.source.daily_closes(isin, start, date.max))
        entry = _Series(closes, self.source.sector(isin), self.source.earnings_dates(isin),
                        self.source.earnings_events(isin))
        values = {"closes": json.dumps({d.isoformat(): str(p) for d, p in sorted(closes.items())}),
                  "sector": entry.sector,
                  "earnings": ",".join(d.isoformat() for d in entry.earnings)}
        with self.engine.begin() as db:
            db.execute(insert(market_series).values(isin=isin, **values)
                       .on_conflict_do_update(index_elements=["isin"], set_=values))
            events = json.dumps([{"when": e.when.isoformat(), "eps_estimate": e.eps_estimate,
                                  "eps_reported": e.eps_reported} for e in entry.events],
                                default=str)
            db.execute(insert(market_events).values(isin=isin, events=events)
                       .on_conflict_do_update(index_elements=["isin"], set_={"events": events}))
        self._series[isin] = entry

    def _fetch_fundamentals(self, isin: str) -> Fundamentals | None:
        found = self.source.fundamentals(isin)
        data = json.dumps(None if found is None else dataclasses.asdict(found), default=str)
        with self.engine.begin() as db:
            db.execute(insert(market_fundamentals).values(isin=isin, data=data)
                       .on_conflict_do_update(index_elements=["isin"], set_={"data": data}))
        self._fundamentals[isin] = found
        return found


def _pages(items: list[str]) -> list[list[str]]:
    return [items[i:i + PAGE] for i in range(0, len(items), PAGE)]


def _series_from_row(closes: str, sector: str | None, earnings: str) -> _Series:
    return _Series({date.fromisoformat(d): Decimal(p) for d, p in json.loads(closes).items()},
                   sector, [date.fromisoformat(d) for d in earnings.split(",") if d])


def _events_from_json(text: str) -> list[EarningsEvent]:
    def number(value: str | None) -> Decimal | None:
        return None if value is None else Decimal(value)

    return [EarningsEvent(datetime.fromisoformat(e["when"]), number(e["eps_estimate"]),
                          number(e["eps_reported"])) for e in json.loads(text)]


def _from_json(text: str) -> Fundamentals | None:
    raw: dict[str, Any] | None = json.loads(text)
    if raw is None:
        return None

    def number(value: str | None) -> Decimal | None:
        return None if value is None else Decimal(value)

    return Fundamentals(
        name=raw["name"], sector=raw["sector"], years=raw["years"],
        annual={k: [number(v) for v in vs] for k, vs in raw["annual"].items()},
        price=number(raw["price"]), pe=number(raw["pe"]),
        pe_history=[number(v) for v in raw["pe_history"]], peg=number(raw["peg"]),
        ev_ebitda=number(raw["ev_ebitda"]), target_price=number(raw["target_price"]),
        revenue_growth_next=number(raw["revenue_growth_next"]),
        eps_growth_next=number(raw["eps_growth_next"]),
        dividend_yield=number(raw["dividend_yield"]),
        dividends_per_share={int(y): Decimal(v) for y, v in raw["dividends_per_share"].items()},
        revenue_estimate_quarter=number(raw.get("revenue_estimate_quarter")),
    )
