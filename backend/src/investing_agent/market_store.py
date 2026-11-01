"""Market data kept in Postgres. Screens read only from here; the source (Yahoo and friends)
is asked once per instrument and then by the refresh job, never while a screen waits."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from investing_agent.market import Fundamentals, MarketData
from investing_agent.store import market_closes, market_fundamentals, market_info

OVERLAP = timedelta(days=7)  # re-fetch the last week on refresh: late corrections, splits
BATCH = 250  # rows per insert: the RDS Data API caps a statement at 65,536 characters


class StoredMarket:
    def __init__(self, engine: sa.Engine, source: MarketData,
                 history_start: date = date(2021, 1, 1)) -> None:
        self.engine, self.source, self.history_start = engine, source, history_start

    def daily_closes(self, isin: str, start: date, end: date) -> dict[date, Decimal]:
        self._ensure(isin)
        with self.engine.connect() as db:
            rows = db.execute(sa.select(market_closes.c.on, market_closes.c.close)
                              .where(market_closes.c.isin == isin,
                                     market_closes.c.on.between(start, end)))
            return {on: Decimal(close) for on, close in rows}

    def earnings_dates(self, isin: str) -> list[date]:
        info = self._ensure(isin)
        return [date.fromisoformat(d) for d in info.earnings.split(",") if d]

    def sector(self, isin: str) -> str | None:
        sector: str | None = self._ensure(isin).sector
        return sector

    def fundamentals(self, isin: str) -> Fundamentals | None:
        with self.engine.connect() as db:
            stored = db.execute(sa.select(market_fundamentals.c.data)
                                .where(market_fundamentals.c.isin == isin)).scalar()
        if stored is None:
            return self._fetch_fundamentals(isin)
        return _from_json(stored)

    def refresh_fundamentals(self, isins: Iterable[str]) -> None:
        """Weekly: statements change quarterly, estimates more often but slowly."""
        for isin in sorted(set(isins)):
            self._fetch_fundamentals(isin)

    def _fetch_fundamentals(self, isin: str) -> Fundamentals | None:
        found = self.source.fundamentals(isin)
        data = json.dumps(None if found is None else dataclasses.asdict(found), default=str)
        with self.engine.begin() as db:
            db.execute(insert(market_fundamentals).values(isin=isin, data=data)
                       .on_conflict_do_update(index_elements=["isin"], set_={"data": data}))
        return found

    def refresh(self, isins: Iterable[str]) -> None:
        """Fetch what is new since the last stored close, plus a week of overlap."""
        for isin in sorted(set(isins)):
            with self.engine.connect() as db:
                last = db.execute(sa.select(sa.func.max(market_closes.c.on))
                                  .where(market_closes.c.isin == isin)).scalar()
            self._fetch(isin, (last - OVERLAP) if last else self.history_start)

    def _ensure(self, isin: str) -> sa.Row[tuple[str, str | None, str]]:
        for _ in range(2):
            with self.engine.connect() as db:
                info = db.execute(sa.select(market_info).where(market_info.c.isin == isin)).first()
            if info is not None:
                return info
            self._fetch(isin, self.history_start)
        raise RuntimeError(f"market data for {isin} could not be stored")

    def _fetch(self, isin: str, start: date) -> None:
        closes = self.source.daily_closes(isin, start, date.max)
        earnings = ",".join(d.isoformat() for d in self.source.earnings_dates(isin))
        sector = self.source.sector(isin)
        with self.engine.begin() as db:
            rows = [{"isin": isin, "on": on, "close": close} for on, close in closes.items()]
            for start_at in range(0, len(rows), BATCH):
                statement = insert(market_closes).values(rows[start_at:start_at + BATCH])
                db.execute(statement.on_conflict_do_update(
                    index_elements=["isin", "on"], set_={"close": statement.excluded.close}))
            values = {"isin": isin, "sector": sector, "earnings": earnings}
            db.execute(insert(market_info).values(**values).on_conflict_do_update(
                index_elements=["isin"], set_={"sector": sector, "earnings": earnings}))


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
    )
