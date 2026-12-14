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


def trade(ref: str, day: str, kind: str, isin: str, shares: str, price: str, amount: str) -> str:
    return (f'{day};10:00:00;Executed;"{ref}";"{NAMES[isin]}";Security;{kind};{isin};{shares};'
            f'{price};{amount};0,00;0,00;EUR')


def deposit(ref: str, day: str, amount: str) -> str:
    return f'{day};09:00:00;Executed;"{ref}";"";Cash;Deposit;;;;{amount};0,00;0,00;EUR'


def test_cash_from_a_sale_counts_and_does_not_fall_with_the_market(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    # €2,000 into Apple and Microsoft at 100. Apple is sold at 100, then both halve:
    # only the €1,000 still in Microsoft falls, so the account is 25% below its peak, not 50%.
    for isin in (APPLE, MSFT):
        market.set_closes(isin, {"2025-03-03": "100", "2025-04-01": "100", "2025-06-02": "50"})
    upload(client, scalable_csv(
        deposit("D1", "2025-03-03", "2.000,00"),
        trade("R1", "2025-03-03", "Buy", APPLE, "10", "100,00", "-1.000,00"),
        trade("R2", "2025-03-03", "Buy", MSFT, "10", "100,00", "-1.000,00"),
        trade("R3", "2025-04-01", "Sell", APPLE, "10", "100,00", "1.000,00")))

    review = review_on(client, clock, "2025-06-03")

    # Portfolio is the stocks alone; the cash only counts in the drawdown.
    assert (review["total"], review["cash"]) == ("500.00", "1000.00")
    assert review["drawdown"] == "-25.0"


def test_buys_without_their_deposits_in_the_export_are_not_a_loss(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    # No deposit rows: the money for each buy came from outside the export, not from losses.
    market.set_closes(APPLE, {"2025-03-03": "100", "2025-04-01": "110", "2025-06-02": "110"})
    upload(client, scalable_csv(
        trade("R1", "2025-03-03", "Buy", APPLE, "10", "100,00", "-1.000,00"),
        trade("R2", "2025-04-01", "Buy", APPLE, "10", "110,00", "-1.100,00")))

    review = review_on(client, clock, "2025-06-03")

    assert (review["cash"], review["drawdown"]) == ("0.00", "0.0")


def test_an_ipo_payment_is_cash_out_but_not_a_loss(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    # €1,000 deposited, €100 into Apple, €200 for an IPO whose shares have no price yet: €700
    # cash left, and paying for the shares is not a fall in value.
    market.set_closes(APPLE, {"2025-03-03": "100", "2025-04-01": "100", "2025-06-02": "100"})
    upload(client, scalable_csv(
        deposit("D1", "2025-03-03", "1.000,00"),
        trade("R1", "2025-03-03", "Buy", APPLE, "1", "100,00", "-100,00"),
        '2025-04-01;10:00:00;Executed;"I1";"Anthropic IPO";Security;IPO;XI0010565118;0;0,00;'
        '-200,00;0,00;0,00;EUR'))

    review = review_on(client, clock, "2025-06-03")

    assert (review["cash"], review["drawdown"]) == ("700.00", "0.0")


def test_money_moved_out_is_shown_but_not_counted(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    market.set_closes(APPLE, {"2025-03-03": "100", "2025-06-02": "100"})
    upload(client, scalable_csv(
        deposit("D1", "2025-03-03", "1.000,00"),
        trade("R1", "2025-03-03", "Buy", APPLE, "1", "100,00", "-100,00"),
        '2025-04-01;10:00:00;Executed;"T1";"Internal Transfer";Cash;Cash Transfer Out;;;;'
        '-500,00;0,00;0,00;EUR',
        '2025-04-02;10:00:00;Executed;"T2";"Internal Transfer";Cash;Cash Transfer In;;;;'
        '200,00;0,00;0,00;EUR',
        '2025-04-03;10:00:00;Executed;"W1";"";Cash;Withdrawal;;;;-100,00;0,00;0,00;EUR'))

    review = review_on(client, clock, "2025-06-03")

    assert review["moved_out"] == {"transferred": "300.00", "withdrawn": "100.00"}
    assert review["cash"] == "500.00"


def transfer(ref: str, day: str, amount: str) -> str:
    kind = "Cash Transfer Out" if amount.startswith("-") else "Cash Transfer In"
    return (f'{day};10:00:00;Executed;"{ref}";"Internal Transfer";Cash;{kind};;;;{amount};'
            '0,00;0,00;EUR')


def test_entered_cash_replaces_the_estimate_and_is_not_a_gain(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    # The export shows €900 cash, €500 of it moved to savings. You enter €700 on 1 April:
    # the €300 the export can't see is new money, not performance, so all stays flat.
    market.set_closes(APPLE, {"2025-03-03": "100", "2025-04-01": "100", "2025-04-02": "100",
                              "2025-06-02": "100"})
    market.set_closes(WORLD, {"2025-03-03": "100", "2025-04-01": "100", "2025-06-02": "100"})
    upload(client, scalable_csv(
        deposit("D1", "2025-03-03", "1.000,00"),
        trade("R1", "2025-03-03", "Buy", APPLE, "1", "100,00", "-100,00"),
        transfer("T1", "2025-03-10", "-500,00")))
    clock.now = datetime.fromisoformat("2025-04-01T18:00")
    assert client.get("/cash").json() == {"entered": None}
    assert client.put("/cash", json={"amount": "700"}).json() == {"amount": "700.00",
                                                                  "on": "2025-04-01"}
    # After entering it: a sale adds cash; moving money to savings changes nothing.
    upload(client, scalable_csv(
        trade("R2", "2025-04-02", "Sell", APPLE, "1", "100,00", "100,00"),
        transfer("T2", "2025-04-03", "-100,00")))

    review = review_on(client, clock, "2025-06-03")
    performance = client.get("/performance").json()

    assert (review["cash"], review["drawdown"]) == ("800.00", "0.0")
    assert review["cash_entered"] == {"amount": "700.00", "on": "2025-04-01"}
    # Same money in MSCI World at a flat price: no gap.
    assert (performance["value"], performance["benchmark"]["value"]) == ("800.00", "800.00")
