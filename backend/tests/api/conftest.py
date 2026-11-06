"""Seam A: the backend application boundary, called in-process.

Real Postgres (embedded via pgserver, no Docker needed); external services faked.
"""

import tempfile
from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal

import pgserver
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from investing_agent.app import create_app
from investing_agent.analyst import (MoveContext, MoveView, PreviewContext, PreviewView,
                                     ResultsContext, ResultsView, WeeklyView)
from investing_agent.mail import Email
from collections.abc import Sequence

from investing_agent.market import EarningsEvent, Fundamentals, Listing, NewsItem, Release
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
        self.releases: dict[str, Release] = {}
        self.listings: dict[str, Listing] = {}
        self.caps: dict[str, Decimal] = {}
        self.described: list[str] = []
        self.remembered: dict[str, tuple[str, ...]] = {}
        self.price_requests = 0

    def set_closes(self, isin: str, closes: dict[str, str]) -> None:
        self.closes[isin] = {date.fromisoformat(d): Decimal(p) for d, p in closes.items()}

    def daily_closes(self, isin: str, start: date, end: date) -> dict[date, Decimal]:
        self.price_requests += 1
        return {d: p for d, p in self.closes.get(isin, {}).items() if start <= d <= end}

    def earnings_dates(self, isin: str) -> list[date]:
        return self.earnings.get(isin, []) + [e.when.date() for e in self.events.get(isin, [])]

    def earnings_events(self, isin: str) -> list[EarningsEvent]:
        return self.events.get(isin, [])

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


    def sector(self, isin: str) -> str | None:
        return self.sectors.get(isin)

    def fundamentals(self, isin: str) -> Fundamentals | None:
        return self.companies.get(isin)

    def news(self, isin: str) -> list[NewsItem]:
        return self.headlines.get(isin, [])


class FakeVenues:
    """The ISINs tradable on Scalable's venues, set by each test."""

    def __init__(self) -> None:
        self.isins: set[str] | None = set()

    def tradable(self) -> set[str] | None:
        return self.isins

class FakeAnalyst:
    """Answers with a fixed view (or None, like a refusal or an outage) and keeps what it saw."""

    def __init__(self) -> None:
        self.view: MoveView | None = MoveView(
            why="Quarterly results beat estimates and guidance was raised.",
            thesis="intact", action="hold",
            reason="The move reflects better earnings, not a broken story.",
            risk="Guidance cut at the next report.")
        self.seen: list[MoveContext] = []
        self.previews: list[PreviewContext] = []
        self.reviewed: list[ResultsContext] = []
        self.weekly_seen: list[str] = []
        self.results_view: ResultsView | None = ResultsView(
            summary="Cloud revenue grew 28%; margins widened.", revenue="beat",
            guidance="raised", miss="no miss", thesis="intact", action="hold",
            reason="Growth is accelerating.", risk="Capex outpacing cloud demand.")

    def explain_move(self, context: MoveContext) -> MoveView | None:
        self.seen.append(context)
        return self.view

    def preview(self, context: PreviewContext) -> PreviewView | None:
        self.previews.append(context)
        return PreviewView(watch=[f"{context.name}: cloud growth", "Gross margin", "Guidance"])

    def results(self, context: ResultsContext) -> ResultsView | None:
        self.reviewed.append(context)
        return self.results_view

    def weekly(self, briefing: str) -> WeeklyView | None:
        self.weekly_seen.append(briefing)
        return WeeklyView(summary="A good week, led by Apple.",
                          focus=["Apple's weight is above your limit."])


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


class FakeCosts:
    """The account's running cost per calendar month, in EUR, set by each test."""

    def __init__(self) -> None:
        self.months: dict[date, Decimal] = {}

    def monthly(self, start: date, end: date) -> dict[date, Decimal] | None:
        return {m: v for m, v in self.months.items() if start <= m < end}


@pytest.fixture
def costs() -> FakeCosts:
    return FakeCosts()


@pytest.fixture
def market() -> FakeMarket:
    return FakeMarket()


@pytest.fixture
def venues() -> FakeVenues:
    return FakeVenues()


@pytest.fixture
def watcher() -> list[datetime | None]:
    """Each time the app switches the earnings watcher off (None) or on from a UTC moment."""
    return []


@pytest.fixture
def analyst() -> FakeAnalyst:
    return FakeAnalyst()


@pytest.fixture
def outbox() -> Outbox:
    return Outbox()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def client(engine: sa.Engine, market: FakeMarket, outbox: Outbox, clock: FakeClock,
           analyst: FakeAnalyst, watcher: list[datetime | None], venues: FakeVenues,
           costs: FakeCosts) -> TestClient:
    metadata.drop_all(engine)
    metadata.create_all(engine)
    return TestClient(create_app(engine, market, outbox, clock, analyst=analyst,
                                 switch_watcher=watcher.append, venues=venues, costs=costs))


HEADER = "date;time;status;reference;description;assetType;type;isin;shares;price;amount;fee;tax;currency"


def scalable_csv(*rows: str) -> bytes:
    """A Scalable Capital broker export: semicolons, German decimal commas."""
    return "\n".join([HEADER, *rows]).encode()


def upload(client: TestClient, csv: bytes) -> dict[str, object]:
    response = client.post("/imports/scalable", files={"file": ("export.csv", csv, "text/csv")})
    assert response.status_code == 200, response.text
    result: dict[str, object] = response.json()
    return result
