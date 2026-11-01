"""Phase 5: every 12 months the paper portfolio (the agent followed 100%) is compared with the
same money in the MSCI World ETF, after fees, tax and the agent's running cost. Ahead: keep.
Within 1 point a year: keep, no cost increases. Behind twice in a row: switching off picks and
timing is recommended, and the investor decides. The co-pilot keeps running either way.

The worked example: value 2,000 when the first plan is saved (ETF 10, Apple 5, Microsoft 5, all
at 100), a plan buying 500 ETF, 250 Apple and 250 Microsoft, 1,000 deposited the next day. After
a year the ETF is at 120, Apple at 150 and Microsoft at 100.

Paper: ETF 15, Apple 7.5, Microsoft 7.5 = 3,675.00. Fees 3 x 0.99 = 2.97. Taxable gain 300 x 0.7
(Teilfreistellung) + 375 - 2.97 = 582.03, tax 26.375% = 153.51. After both: 3,518.52.
Benchmark: 20 units + 10 units for the deposit, 30 x 120 = 3,600.00. Fee 0.99. Taxable gain
600 x 0.7 - 0.99 = 419.01, tax 110.51. After both: 3,488.50.
"""

from datetime import date, datetime
from decimal import Decimal as D

from fastapi.testclient import TestClient

from .conftest import FakeClock, FakeCosts, FakeMarket, Outbox, scalable_csv, upload
from .test_journal import APPLE, MSFT, WORLD, cash, portfolio

SAVED = datetime(2025, 6, 3, 18, 0)
A_YEAR_ON = datetime(2026, 6, 6, 8, 0)


def worked_example(client: TestClient, market: FakeMarket, clock: FakeClock,
                   apple: str = "150") -> None:
    portfolio(client, market)
    clock.now = SAVED
    market.set_closes(WORLD, {"2025-05-02": "100", "2025-06-03": "100", "2025-06-04": "100",
                              "2026-06-03": "120", "2027-06-03": "130", "2028-06-03": "140"})
    market.set_closes(APPLE, {"2025-05-02": "100", "2025-06-03": "100", "2026-06-03": apple,
                              "2027-06-03": "100", "2028-06-03": "100"})
    market.set_closes(MSFT, {"2025-05-02": "100", "2025-06-03": "100", "2026-06-03": "100",
                             "2027-06-03": "100", "2028-06-03": "100"})
    client.post("/jobs/refresh-market")
    assert client.post("/plans", json={"amount": "1000"}).status_code == 200
    upload(client, scalable_csv(cash("C2", "2025-06-04", "Deposit", "1.000,00")))


def run_review(client: TestClient, clock: FakeClock, on: datetime) -> dict[str, object]:
    clock.now = on
    client.post("/jobs/refresh-market")
    response = client.post("/jobs/annual-review")
    assert response.status_code == 200
    result: dict[str, object] = response.json()
    return result


def test_the_review_compares_after_fees_tax_and_running_cost(
        client: TestClient, market: FakeMarket, clock: FakeClock, costs: FakeCosts,
        outbox: Outbox) -> None:
    worked_example(client, market, clock)
    costs.months = {date(2025, 6 + m if m < 7 else m - 6, 1).replace(
        year=2025 if m < 7 else 2026): D(10) for m in range(1, 13)}
    clock.now = A_YEAR_ON
    client.post("/jobs/running-cost")

    assert run_review(client, clock, A_YEAR_ON) == {"reviewed": True}

    review = client.get("/reviews").json()["reviews"][0]
    assert (review["start"], review["end"]) == ("2025-06-03", "2026-06-03")
    assert review["paper"] == {"value": "3675.00", "fees": "2.97", "tax": "153.51",
                               "after": "3518.52"}
    assert review["benchmark"] == {"value": "3600.00", "fees": "0.99", "tax": "110.51",
                                   "after": "3488.50"}
    assert review["running_cost"] == "120.00"
    assert review["gap"] == "-89.98"  # 3,518.52 - 120.00 - 3,488.50
    assert review["gap_pct"] == "-3.00"  # of about 2,997 average capital
    assert review["verdict"] == "behind"
    assert review["recommend_switch_off"] is False  # the first time

    assert outbox.sent[-1].subject == "Annual review: the agent is 3.00 points a year behind MSCI World"
    assert "€120.00" in outbox.sent[-1].body and "Not financial advice" in outbox.sent[-1].body


def test_without_running_cost_the_same_year_is_level(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    worked_example(client, market, clock)
    run_review(client, clock, A_YEAR_ON)
    review = client.get("/reviews").json()["reviews"][0]
    assert (review["gap_pct"], review["verdict"]) == ("1.00", "level")  # up to 1 point is level


def test_a_clear_lead_is_ahead(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    worked_example(client, market, clock, apple="200")
    run_review(client, clock, A_YEAR_ON)
    assert client.get("/reviews").json()["reviews"][0]["verdict"] == "ahead"


def test_a_review_runs_once_a_year_and_not_before(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    assert client.get("/reviews").json() == {"next_due": None, "picks_off": False, "reviews": []}
    worked_example(client, market, clock)
    assert client.get("/reviews").json()["next_due"] == "2026-06-03"

    assert run_review(client, clock, datetime(2026, 6, 2, 8, 0)) == {"reviewed": False}
    assert run_review(client, clock, A_YEAR_ON) == {"reviewed": True}
    assert run_review(client, clock, datetime(2026, 6, 13, 8, 0)) == {"reviewed": False}
    assert client.get("/reviews").json()["next_due"] == "2027-06-03"


def test_behind_twice_recommends_switching_off_and_the_investor_decides(
        client: TestClient, market: FakeMarket, clock: FakeClock, costs: FakeCosts) -> None:
    worked_example(client, market, clock)
    costs.months = {date(2025, 7, 1): D(120), date(2026, 7, 1): D(120)}
    clock.now = A_YEAR_ON
    client.post("/jobs/running-cost")
    run_review(client, clock, A_YEAR_ON)
    run_review(client, clock, datetime(2027, 6, 5, 8, 0))

    reviews = client.get("/reviews").json()
    assert [r["verdict"] for r in reviews["reviews"]] == ["behind", "behind"]
    assert reviews["reviews"][0]["recommend_switch_off"] is True
    assert reviews["picks_off"] is False  # nothing happens by itself

    end = reviews["reviews"][0]["end"]
    assert client.post(f"/reviews/{end}/decision", json={"switch_off": True}).status_code == 200
    assert client.get("/reviews").json()["picks_off"] is True
    plan = client.get("/plan", params={"amount": "1000"}).json()
    assert (plan["etf"], plan["stocks"], plan["eligible_stocks"]) == ("1000.00", "0.00", [])
    assert "switched off" in " ".join(plan["reasons"])
    assert client.get("/briefing").json()["candidates"] == []

    client.post(f"/reviews/{end}/decision", json={"switch_off": False})
    assert client.get("/reviews").json()["picks_off"] is False
    assert client.post("/reviews/2000-01-01/decision", json={"switch_off": True}).status_code == 404


def test_the_running_cost_is_compared_with_the_target_and_the_cap(
        client: TestClient, market: FakeMarket, clock: FakeClock, costs: FakeCosts) -> None:
    portfolio(client, market)  # value 2,000
    clock.now = datetime(2025, 6, 5, 8, 0)
    client.post("/jobs/refresh-market")
    assert client.get("/costs").json()["year"] is None

    costs.months = {date(2025, 4, 1): D("0.50"), date(2025, 5, 1): D("0.50"),
                    date(2025, 6, 1): D("99")}  # June isn't over: not counted yet
    assert client.post("/jobs/running-cost").json() == {"months": 3}

    found = client.get("/costs").json()
    assert found["year"] == "6.00"  # two months of 0.50, scaled to a year
    assert found["pct"] == "0.30"
    assert (found["target_pct"], found["cap_pct"], found["status"]) == ("0.5", "1", "within target")

    costs.months = {date(2025, 5, 1): D("2.00")}  # now 0.75% of the portfolio
    client.post("/jobs/running-cost")
    assert client.get("/costs").json()["status"] == "above target"


def test_the_fee_per_trade_can_be_set(client: TestClient) -> None:
    assert client.get("/settings").json()["trade_fee"] == "0.99"
