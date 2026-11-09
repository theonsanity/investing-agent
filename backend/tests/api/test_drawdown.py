"""Portfolio drawdown (rule R12): a time-weighted index, so new money is not performance."""

from datetime import datetime

from fastapi.testclient import TestClient

from .conftest import FakeClock, FakeMarket, scalable_csv, upload

APPLE, MSFT, WORLD = "US0378331005", "US5949181045", "IE00B4L5Y983"
NAMES = {APPLE: "Apple", MSFT: "Microsoft", WORLD: "iShares Core MSCI World UCITS ETF"}


def buy(ref: str, day: str, isin: str, shares: str, price: str) -> str:
    return (f'{day};10:00:00;Executed;"{ref}";"{NAMES[isin]}";Security;Buy;{isin};{shares};'
            f'{price};0,00;0,00;0,00;EUR')


def review_on(client: TestClient, clock: FakeClock, day: str) -> dict[str, object]:
    clock.now = datetime.fromisoformat(f"{day}T18:00")
    result: dict[str, object] = client.get("/review").json()
    return result


def test_portfolio_drawdown_ignores_new_money_and_puts_the_brake_on(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    # 10 ETF @ 100 → 120 → 90: −25% from the peak. Buying 10 more at 90 adds money,
    # not performance, so the drawdown stays −25%, past R12's −15% trigger.
    market.set_closes(WORLD, {"2025-03-03": "100", "2025-04-01": "120", "2025-05-02": "90",
                              "2025-06-02": "90"})
    upload(client, scalable_csv(buy("R1", "2025-03-03", WORLD, "10", "100,00"),
                                buy("R2", "2025-05-02", WORLD, "10", "90,00")))

    risk = review_on(client, clock, "2025-06-03")

    assert (risk["drawdown"], risk["brake_since"]) == ("-25.0", "2025-06-03")
    r12 = [f for f in risk["findings"] if f["rule"] == "R12"]  # type: ignore[attr-defined]
    assert [(f["status"], f["measured"], f["threshold"]) for f in r12] == [
        ("BREACH", "-25.0", "-15.0")]


def row(ref: str, day: str, kind: str, isin: str, shares: str, price: str = "0,00") -> str:
    return (f'{day};10:00:00;Executed;"{ref}";"{NAMES[isin]}";Security;{kind};{isin};{shares};'
            f'{price};0,00;0,00;0,00;EUR')


def test_a_split_booked_out_first_does_not_look_like_a_loss(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    # Split-adjusted prices 60 → 50: −16.7%. 3 shares became 6, which is not a gain,
    # so the pre-split peak must still count.
    market.set_closes(APPLE, {"2025-03-03": "60", "2025-04-01": "50", "2025-06-02": "50"})
    upload(client, scalable_csv(row("R1", "2025-03-03", "Buy", APPLE, "3", "100,00"),
                                row("R2", "2025-04-01", "Corporate action", APPLE, "-3"),
                                row("R3", "2025-04-01", "Corporate action", APPLE, "6")))

    assert review_on(client, clock, "2025-06-03")["drawdown"] == "-16.7"


def test_a_custody_transfer_does_not_restart_the_peak(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    # Peak 150 before the bank move, 115 after it: still −23.3% from the peak.
    market.set_closes(APPLE, {"2025-03-03": "100", "2025-04-01": "150", "2025-12-08": "115"})
    upload(client, scalable_csv(row("R1", "2025-03-03", "Buy", APPLE, "1", "100,00"),
                                row("R2", "2025-12-05", "Security transfer", APPLE, "-1", "120,00"),
                                row("R3", "2025-12-06", "Security transfer", APPLE, "1", "120,00")))

    assert review_on(client, clock, "2025-12-09")["drawdown"] == "-23.3"


def test_a_holding_priced_late_is_not_counted_as_a_loss(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    # Microsoft is bought a week in, but its prices only start a month later;
    # everything is flat, so there is no drawdown.
    market.set_closes(WORLD, {"2025-03-03": "100", "2025-03-10": "100", "2025-04-01": "100",
                              "2025-06-02": "100"})
    market.set_closes(MSFT, {"2025-04-01": "100", "2025-06-02": "100"})
    upload(client, scalable_csv(row("R1", "2025-03-03", "Buy", WORLD, "10", "100,00"),
                                row("R2", "2025-03-10", "Buy", MSFT, "10", "100,00")))

    assert review_on(client, clock, "2025-06-03")["drawdown"] == "0.0"
