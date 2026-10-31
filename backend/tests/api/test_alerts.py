"""Plain price alerts (Phase 1): an email each time a holding moves another ±10% from my
average buy price. The daily job is called the way the scheduler will call it.
"""

from datetime import datetime
from decimal import Decimal

from fastapi.testclient import TestClient

from .conftest import FakeClock, FakeMarket, Outbox, scalable_csv, upload

APPLE = "US0378331005"


def bought_apple_at_100(client: TestClient) -> None:
    upload(client, scalable_csv(
        f'2025-06-02;10:00:00;Executed;"R1";"Apple";Security;Buy;{APPLE};10;100,00;'
        '-1.000,00;0,00;0,00;EUR'))


def run_alerts(client: TestClient) -> None:
    assert client.post("/jobs/price-alerts").status_code == 200


def test_each_new_10_percent_step_sends_one_email(
        client: TestClient, market: FakeMarket, outbox: Outbox, clock: FakeClock) -> None:
    bought_apple_at_100(client)
    market.set_closes(APPLE, {"2025-06-03": "111"})
    run_alerts(client)
    run_alerts(client)  # same step again: no second email

    market.set_closes(APPLE, {"2025-06-03": "111", "2025-06-04": "121"})
    clock.now = datetime(2025, 6, 4, 18, 0)
    run_alerts(client)

    assert [e.subject for e in outbox.sent] == ["Apple is up 11.0% from your buy price",
                                                 "Apple is up 21.0% from your buy price"]
    assert "111.00" in outbox.sent[0].body and "100.00" in outbox.sent[0].body


def test_a_drop_is_reported_too(
        client: TestClient, market: FakeMarket, outbox: Outbox) -> None:
    bought_apple_at_100(client)
    market.set_closes(APPLE, {"2025-06-03": "88"})

    run_alerts(client)

    assert [e.subject for e in outbox.sent] == ["Apple is down 12.0% from your buy price"]


def test_a_volatile_stock_can_have_its_own_step(
        client: TestClient, market: FakeMarket, outbox: Outbox) -> None:
    bought_apple_at_100(client)
    assert client.put(f"/alerts/{APPLE}", json={"step": "20"}).status_code == 200
    market.set_closes(APPLE, {"2025-06-03": "115"})

    run_alerts(client)  # +15% is below Apple's 20% step

    assert outbox.sent == []


def test_alerts_warn_when_my_last_upload_is_more_than_a_week_old(
        client: TestClient, market: FakeMarket, outbox: Outbox, clock: FakeClock) -> None:
    clock.now = datetime(2025, 6, 2, 20, 0)
    bought_apple_at_100(client)
    clock.now = datetime(2025, 6, 10, 18, 0)
    market.set_closes(APPLE, {"2025-06-10": "111"})

    run_alerts(client)

    assert "Holdings last updated 8 days ago" in outbox.sent[0].body
    assert "you hold 10 shares" in outbox.sent[0].body
    assert client.get("/status").json() == {"last_upload": "2025-06-02T20:00:00", "stale": True}


def test_many_alerts_at_once_come_as_one_email(
        client: TestClient, market: FakeMarket, outbox: Outbox) -> None:
    # E.g. the first run over a whole portfolio, or a market-wide drop.
    names = ["Apple", "Microsoft", "Tesla", "NVIDIA"]
    isins = ["US0378331005", "US5949181045", "US88160R1014", "US67066G1040"]
    upload(client, scalable_csv(*(
        f'2025-06-02;10:00:00;Executed;"R{i}";"{name}";Security;Buy;{isin};1;100,00;'
        '-100,00;0,00;0,00;EUR' for i, (name, isin) in enumerate(zip(names, isins)))))
    for isin in isins:
        market.set_closes(isin, {"2025-06-03": "85"})

    run_alerts(client)

    assert [e.subject for e in outbox.sent] == ["4 price alerts"]
    assert all(name in outbox.sent[0].body for name in names)


def run_on(client: TestClient, clock: FakeClock, market: FakeMarket, day: str,
           price: str) -> None:
    market.closes.setdefault(APPLE, {})[datetime.fromisoformat(day).date()] = Decimal(price)
    clock.now = datetime.fromisoformat(f"{day}T18:00")
    run_alerts(client)


def test_hovering_around_a_step_does_not_repeat_the_alert(
        client: TestClient, market: FakeMarket, outbox: Outbox, clock: FakeClock) -> None:
    bought_apple_at_100(client)
    run_on(client, clock, market, "2025-06-03", "111")  # alert
    run_on(client, clock, market, "2025-06-04", "109")  # back under 10%, still near
    run_on(client, clock, market, "2025-06-05", "111")  # no repeat
    run_on(client, clock, market, "2025-06-06", "104")  # within half a step: reset
    run_on(client, clock, market, "2025-06-09", "111")  # alert again

    assert len(outbox.sent) == 2


def test_falling_back_from_a_higher_step_is_not_an_up_alert(
        client: TestClient, market: FakeMarket, outbox: Outbox, clock: FakeClock) -> None:
    bought_apple_at_100(client)
    run_on(client, clock, market, "2025-06-03", "121")
    run_on(client, clock, market, "2025-06-04", "115")

    assert [e.subject for e in outbox.sent] == ["Apple is up 21.0% from your buy price"]


def test_selling_and_rebuying_starts_the_alerts_afresh(
        client: TestClient, market: FakeMarket, outbox: Outbox, clock: FakeClock) -> None:
    bought_apple_at_100(client)
    run_on(client, clock, market, "2025-06-03", "111")
    upload(client, scalable_csv(
        f'2025-06-04;10:00:00;Executed;"R2";"Apple";Security;Sell;{APPLE};10;111,00;'
        '1.110,00;0,00;0,00;EUR'))
    run_on(client, clock, market, "2025-06-04", "111")
    upload(client, scalable_csv(
        f'2025-06-05;10:00:00;Executed;"R3";"Apple";Security;Buy;{APPLE};10;111,00;'
        '-1.110,00;0,00;0,00;EUR'))
    run_on(client, clock, market, "2025-06-06", "123")  # +10.8% from the new buy price

    assert len(outbox.sent) == 2


def test_alerts_can_measure_from_the_previous_close_instead(
        client: TestClient, market: FakeMarket, outbox: Outbox, clock: FakeClock) -> None:
    bought_apple_at_100(client)
    client.put("/settings", json={"alert_reference": "previous_close"})
    run_on(client, clock, market, "2025-06-03", "200")  # first close: nothing to compare
    run_on(client, clock, market, "2025-06-04", "222")

    assert [e.subject for e in outbox.sent] == ["Apple is up 11.0% since the previous close"]
