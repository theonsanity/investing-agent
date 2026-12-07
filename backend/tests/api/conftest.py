"""Seam A: the backend application boundary, called in-process.

Real Postgres (embedded via pgserver, no Docker needed); external services faked.
"""

import tempfile
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pgserver
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from investing_agent.app import create_app
from collections.abc import Sequence

from investing_agent.live import MemoryBlobs
from investing_agent.mail import Email

from investing_agent.market import (DividendEvent, EarningsEvent, Fundamentals, Listing, NewsItem,
                                    Release)
from investing_agent.store import metadata


@pytest.fixture(scope="session")
def engine() -> Iterator[sa.Engine]:
    server = pgserver.get_server(tempfile.mkdtemp(), cleanup_mode="stop")  # type: ignore[attr-defined]
    uri = server.get_uri().replace("postgresql://", "postgresql+psycopg://")
    yield sa.create_engine(uri)


class FakeMarket:
    """Prices and earnings dates set by each test."""

    def __init__(self) -> None:
        self.closes: dict[str, dict[date, Decimal]] = {}
        self.earnings: dict[str, list[date]] = {}
        self.sectors: dict[str, str] = {}
        self.companies: dict[str, Fundamentals] = {}
        self.headlines: dict[str, list[NewsItem]] = {}
        self.events: dict[str, list[EarningsEvent]] = {}
        self.dividend_events: dict[str, list[DividendEvent]] = {}
        self.releases: dict[str, Release] = {}
        self.listings: dict[str, Listing] = {}
        self.caps: dict[str, Decimal] = {}
        self.described: list[str] = []
        self.remembered: dict[str, tuple[str, ...]] = {}
        self.price_requests = 0
        self.live: dict[str, Decimal] = {}
        self.fx: dict[str, Decimal] = {}

    def set_closes(self, isin: str, closes: dict[str, str]) -> None:
        self.closes[isin] = {date.fromisoformat(d): Decimal(p) for d, p in closes.items()}

    def daily_closes(self, isin: str, start: date, end: date) -> dict[date, Decimal]:
        self.price_requests += 1
        return {d: p for d, p in self.closes.get(isin, {}).items() if start <= d <= end}

    def earnings_dates(self, isin: str) -> list[date]:
        return self.earnings.get(isin, []) + [e.when.date() for e in self.events.get(isin, [])]

    def earnings_events(self, isin: str) -> list[EarningsEvent]:
        return self.events.get(isin, [])

    def dividends(self, isin: str) -> list[DividendEvent]:
        return self.dividend_events.get(isin, [])

    def earnings_release(self, isin: str, since: datetime) -> Release | None:
        found = self.releases.get(isin)
        return found if found and found.published >= since else None

    def describe(self, isins: Sequence[str]) -> dict[str, Listing]:
        self.described += isins
        return {i: self.listings.get(i, Listing(i, False, ())) for i in isins}

    def remember(self, isin: str, tickers: tuple[str, ...]) -> None:
        self.remembered[isin] = tickers

    def market_cap(self, isin: str) -> Decimal | None:
        return self.caps.get(isin)

    def forget(self, isin: str) -> None:
        pass

    def live_prices(self, isins: Sequence[str]) -> dict[str, Decimal]:
        return {i: p for i, p in self.live.items() if i in isins}

    def per_eur(self, currency: str) -> Decimal | None:
        return Decimal(1) if currency == "EUR" else self.fx.get(currency)


    def sector(self, isin: str) -> str | None:
        return self.sectors.get(isin)

    def fundamentals(self, isin: str) -> Fundamentals | None:
        return self.companies.get(isin)

    def news(self, isin: str) -> list[NewsItem]:
        return self.headlines.get(isin, [])


class FakeEventDates:
    """Central-bank and US data release dates, set by each test; a kind in `failing` raises."""

    def __init__(self) -> None:
        self.found: dict[str, list[date]] = {}
        self.failing: set[str] = set()
        self.readings: dict[tuple[str, date], dict[str, object]] = {}

    def dates(self, kind: str, since: date) -> list[date]:
        if kind in self.failing:
            raise RuntimeError(f"{kind} page unavailable")
        return [d for d in self.found.get(kind, []) if d >= since]

    def reading(self, kind: str, as_of: date) -> dict[str, object] | None:
        """What was known on `as_of`: the latest set reading on or before it."""
        known = [(d, r) for (k, d), r in self.readings.items() if k == kind and d <= as_of]
        return max(known, key=lambda x: x[0])[1] if known else None


class FakeExplainer:
    """Claude's line on a theme shock: records what it was given; `fail` makes it raise."""

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self.fail = False

    def reason(self, theme: str, move_pct: Decimal, movers: Sequence[object],
               headlines: Sequence[object]) -> str | None:
        if self.fail:
            raise RuntimeError("Bedrock unavailable")
        self.calls.append({"theme": theme, "move_pct": move_pct, "movers": list(movers),
                           "headlines": list(headlines)})
        return f"Headlines say {theme} moved on news."


class FakeNews:
    """Google News per search and day: `daily` headlines a day unless `counts` says
    otherwise; a search in `failing` raises."""

    def __init__(self) -> None:
        self.daily = 2
        self.counts: dict[str, dict[date, int]] = {}
        self.failing: set[str] = set()
        self.asked: list[tuple[str, date]] = []

    def day(self, query: str, day: date) -> list[NewsItem]:
        self.asked.append((query, day))
        if query in self.failing:
            raise RuntimeError("Google News unavailable")
        n = self.counts.get(query, {}).get(day, self.daily)
        return [NewsItem(datetime.combine(day, datetime.min.time()).replace(hour=12) -
                         timedelta(minutes=i), f"{query} story {i}", "Reuters", "")
                for i in range(n)]


class FakeReader:
    """Claude's reading of the storylines: records what it got, answers `answer`."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.proposals: list[dict[str, Any]] = []
        self.fail = False

    def read(self, targets: Sequence[str], hot: Sequence[Any], held: Sequence[Any],
             known: Sequence[str]) -> dict[str, Any]:
        if self.fail:
            raise RuntimeError("Bedrock unavailable")
        self.calls.append({"targets": list(targets), "hot": list(hot), "held": list(held),
                           "known": list(known)})
        return {"summaries": [{"id": s["id"], "summary": f"More news on {s['name']}."}
                              for s in hot],
                "proposals": self.proposals}


class FakeVenues:
    """The ISINs tradable on Scalable's venues, set by each test."""

    def __init__(self) -> None:
        self.isins: set[str] | None = set()

    def tradable(self) -> set[str] | None:
        return self.isins


class Outbox:
    """Records emails instead of sending them."""

    def __init__(self) -> None:
        self.sent: list[Email] = []

    def send(self, email: Email) -> None:
        self.sent.append(email)


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2025, 6, 3, 18, 0)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def market() -> FakeMarket:
    return FakeMarket()


@pytest.fixture
def outbox() -> Outbox:
    return Outbox()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def venues() -> FakeVenues:
    return FakeVenues()


@pytest.fixture
def event_dates() -> FakeEventDates:
    return FakeEventDates()


@pytest.fixture
def explainer() -> FakeExplainer:
    return FakeExplainer()


@pytest.fixture
def news() -> FakeNews:
    return FakeNews()


@pytest.fixture
def reader() -> FakeReader:
    return FakeReader()


@pytest.fixture
def blobs() -> MemoryBlobs:
    return MemoryBlobs()


@pytest.fixture
def client(engine: sa.Engine, market: FakeMarket, outbox: Outbox, clock: FakeClock,
           blobs: MemoryBlobs, venues: FakeVenues, event_dates: FakeEventDates,
           explainer: FakeExplainer, news: FakeNews, reader: FakeReader) -> TestClient:
    metadata.drop_all(engine)
    metadata.create_all(engine)
    return TestClient(create_app(engine, market, outbox, clock, blobs=blobs, venues=venues,
                                 event_dates=event_dates, explainer=explainer,
                                 news=news, reader=reader))


HEADER = "date;time;status;reference;description;assetType;type;isin;shares;price;amount;fee;tax;currency"


def scalable_csv(*rows: str) -> bytes:
    """A Scalable Capital broker export: semicolons, German decimal commas."""
    return "\n".join([HEADER, *rows]).encode()


def upload(client: TestClient, csv: bytes) -> dict[str, object]:
    response = client.post("/imports/scalable", files={"file": ("export.csv", csv, "text/csv")})
    assert response.status_code == 200, response.text
    result: dict[str, object] = response.json()
    return result
