"""Phase 3b: before each earnings report of a holding or watchlist stock, an email with
the date and time (CET), what analysts expect, last quarter, the stock's typical move on
report days, the position with its tax, and 2-3 points to watch. Each evening covers the
reports of the next two trading days, grouped in one email, never repeated."""

from datetime import date, datetime
from decimal import Decimal as D

from fastapi.testclient import TestClient

from investing_agent.market import EarningsEvent

from .conftest import FakeAnalyst, FakeClock, FakeMarket, Outbox, scalable_csv, upload

APPLE, MSFT = "US0378331005", "US5949181045"


def buy(ref: str, isin: str, name: str) -> str:
    return (f'2025-01-10;10:00:00;Executed;"{ref}";"{name}";Security;Buy;{isin};10;100,00;'
            '-1.000,00;0,00;0,00;EUR')


def holding_apple(client: TestClient, market: FakeMarket) -> None:
    # Two past reports: +8% and −4% on the day after → typical move 6.0%.
    market.set_closes(APPLE, {"2025-01-29": "100", "2025-01-31": "108",
                              "2025-04-29": "100", "2025-05-01": "96", "2025-06-02": "120"})
    market.events[APPLE] = [
        EarningsEvent(datetime(2025, 1, 30, 21, 5), D("2.10"), D("2.40")),
        EarningsEvent(datetime(2025, 4, 30, 20, 30), D("1.60"), D("1.50")),
        EarningsEvent(datetime(2025, 6, 4, 20, 5), D("1.80"), None),  # Wed, after the close
    ]
    upload(client, scalable_csv(buy("R1", APPLE, "Apple")))


def run_evening(client: TestClient, clock: FakeClock, day: date) -> None:
    clock.now = datetime(day.year, day.month, day.day, 22, 30)
    assert client.post("/jobs/earnings-preview").status_code == 200


def test_an_upcoming_report_gets_a_preview_two_trading_days_ahead(
        client: TestClient, market: FakeMarket, outbox: Outbox, clock: FakeClock,
        analyst: FakeAnalyst) -> None:
    holding_apple(client, market)

    run_evening(client, clock, date(2025, 6, 2))  # Monday; report on Wednesday

    assert [e.subject for e in outbox.sent] == ["Earnings ahead: Apple (Wed 4 Jun)"]
    body = outbox.sent[0].body
    assert "Wed 4 Jun, 22:05 CET (after the US close)" in body
    assert "Analysts expect EPS 1.80." in body
    assert "Last quarter: EPS 1.50 vs 1.60 expected (miss)." in body
    assert "Typical move on report days: 6.0%." in body
    assert "You hold 10 shares worth €1,200.00 (+€200.00 since buying)." in body
    assert "Selling all now: tax €0.00, you keep €1,200.00." in body
    assert "- Apple: cloud growth" in body
    assert analyst.previews[0].name == "Apple"


def test_reports_further_out_wait_and_nothing_is_announced_twice(
        client: TestClient, market: FakeMarket, outbox: Outbox, clock: FakeClock) -> None:
    holding_apple(client, market)
    market.set_closes(MSFT, {"2025-06-02": "50"})
    market.events[MSFT] = [EarningsEvent(datetime(2025, 6, 3, 20, 5), D("3.00"), None)]
    client.put(f"/watchlist/{MSFT}")

    run_evening(client, clock, date(2025, 5, 29))  # Thursday: Fri + Mon ahead, nothing due
    run_evening(client, clock, date(2025, 6, 2))   # Monday: Tue (MSFT) + Wed (Apple)
    run_evening(client, clock, date(2025, 6, 3))   # Tuesday: Apple already announced

    assert [e.subject for e in outbox.sent] == [
        "Earnings ahead: 2 reports (Tue 3 Jun – Wed 4 Jun)"]
    assert outbox.sent[0].body.index(MSFT) < outbox.sent[0].body.index(APPLE)
