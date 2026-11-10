"""Prices live in Postgres: fetched from the source once, refreshed by a job, so screens
never wait on the internet (API Gateway cuts requests at 30 seconds)."""

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy import event

from investing_agent.market_store import StoredMarket

from .conftest import FakeMarket, scalable_csv, upload

APPLE = "US0378331005"


def bought_apple(client: TestClient) -> None:
    upload(client, scalable_csv(
        f'2025-06-02;10:00:00;Executed;"R1";"Apple";Security;Buy;{APPLE};10;100,00;'
        '-1.000,00;0,00;0,00;EUR'))


def test_prices_are_fetched_once_then_served_from_the_database(
        client: TestClient, market: FakeMarket) -> None:
    market.set_closes(APPLE, {"2025-06-02": "100"})
    bought_apple(client)

    client.get("/review")
    fetched = market.price_requests
    client.get("/review")

    assert fetched > 0
    assert market.price_requests == fetched


def test_the_refresh_job_brings_in_new_prices(client: TestClient, market: FakeMarket) -> None:
    market.set_closes(APPLE, {"2025-06-02": "100"})
    bought_apple(client)
    assert client.get("/review").json()["total"] == "1000.00"

    market.set_closes(APPLE, {"2025-06-02": "100", "2025-06-03": "120"})
    assert client.post("/jobs/refresh-market").status_code == 200

    assert client.get("/review").json()["total"] == "1200.00"


DATA_API_LIMIT = 1024 * 1024


def limit_results_like_the_data_api(engine: sa.Engine) -> Callable[[], None]:
    """The RDS Data API refuses any query whose result is over 1 MB. Returns the undo."""

    def check(conn: Any, cursor: Any, statement: str, *_: Any) -> None:
        if cursor.description is None or not cursor.rowcount:
            return
        size = sum(len(str(value)) for row in cursor.fetchall() for value in row)
        cursor.scroll(0, mode="absolute")
        if size > DATA_API_LIMIT:
            raise RuntimeError(f"The result exceeds the size limit 1 MB: {size} bytes")

    event.listen(engine, "after_cursor_execute", check)
    return lambda: event.remove(engine, "after_cursor_execute", check)


def test_a_long_price_history_loads_within_the_data_api_limit(
        client: TestClient, engine: sa.Engine, market: FakeMarket) -> None:
    # 20 instruments of 70 KB is over 1 MB: years of daily closes on a page of 20 went past it.
    isins = [f"US{n:010d}" for n in range(45)]
    start = date(2021, 1, 1)
    closes = {(start + timedelta(days=d)).isoformat(): "123.456789012345" for d in range(2300)}
    for isin in isins:
        market.set_closes(isin, closes)
    seeded = StoredMarket(engine, market)
    seeded.refresh(isins)
    undo = limit_results_like_the_data_api(engine)
    try:
        fresh = StoredMarket(engine, market)
        requests = market.price_requests
        loaded = [fresh.daily_closes(isin, start, date(2050, 1, 1)) for isin in isins]
    finally:
        undo()

    assert all(len(found) == 2300 for found in loaded)
    assert market.price_requests == requests  # all served from the database


def test_a_single_instrument_larger_than_a_page_still_loads(
        client: TestClient, engine: sa.Engine, market: FakeMarket) -> None:
    start = date(2021, 1, 1)
    closes = {(start + timedelta(days=d)).isoformat(): "1" * 40 for d in range(9000)}
    market.set_closes(APPLE, closes)
    StoredMarket(engine, market).refresh([APPLE])

    loaded = StoredMarket(engine, market).daily_closes(APPLE, start, date(2050, 1, 1))

    assert len(loaded) == 9000


MSFT = "US5949181045"


def test_scores_stop_fetching_new_stocks_in_time_and_the_refresh_fills_them(
        client: TestClient, market: FakeMarket, monkeypatch: Any) -> None:
    """A newly watched stock has nothing stored. Scores fetches such stocks only for a few
    seconds (the API stops at 29); the rest show as loading until the nightly refresh,
    which now covers the watchlist."""
    import investing_agent.scoring as scoring
    market.set_closes(MSFT, {"2025-06-02": "400"})
    client.put(f"/watchlist/{MSFT}")
    monkeypatch.setattr(scoring, "FETCH_BUDGET", 0.0)

    row = next(r for r in client.get("/scores").json() if r["isin"] == MSFT)
    assert row["flags"] == ["loading"] and market.price_requests == 0

    assert client.post("/jobs/refresh-market").status_code == 200
    fetched = market.price_requests
    row = next(r for r in client.get("/scores").json() if r["isin"] == MSFT)
    assert fetched > 0 and "loading" not in row["flags"]
    assert market.price_requests == fetched  # served from the database now
