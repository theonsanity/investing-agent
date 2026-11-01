"""Prices live in Postgres: fetched from the source once, refreshed by a job, so screens
never wait on the internet (API Gateway cuts requests at 30 seconds)."""

from fastapi.testclient import TestClient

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

    client.get("/risk", params={"as_of": "2025-06-03"})
    fetched = market.price_requests
    client.get("/risk", params={"as_of": "2025-06-03"})
    client.get("/audit", params={"as_of": "2025-06-03"})

    assert fetched > 0
    assert market.price_requests == fetched


def test_the_refresh_job_brings_in_new_prices(client: TestClient, market: FakeMarket) -> None:
    market.set_closes(APPLE, {"2025-06-02": "100"})
    bought_apple(client)
    assert client.get("/risk", params={"as_of": "2025-06-03"}).json()["total_value"] == "1000.00"

    market.set_closes(APPLE, {"2025-06-02": "100", "2025-06-03": "120"})
    assert client.post("/jobs/refresh-market").status_code == 200

    assert client.get("/risk", params={"as_of": "2025-06-03"}).json()["total_value"] == "1200.00"


def test_the_fundamentals_job_refreshes_stored_company_data(
        client: TestClient, market: FakeMarket) -> None:
    from dataclasses import replace

    from .test_scores import STRONG

    market.set_closes(APPLE, {"2025-06-02": "100"})
    market.companies[APPLE] = STRONG
    bought_apple(client)
    client.get("/scores", params={"as_of": "2025-06-03"})

    market.companies[APPLE] = replace(STRONG, name="Renamed Co", peg=None)
    assert client.post("/jobs/refresh-fundamentals").status_code == 200

    report = client.get(f"/analyze/{APPLE}", params={"as_of": "2025-06-03"}).json()
    assert next(c for c in report["checks"] if c["label"] == "PEG below 1.5")["passed"] is None
