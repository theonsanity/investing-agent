"""Risk view: where the money sits and which limits are crossed (warnings, never blocks).

Defaults: 10% per position, 35% per sector, portfolio drawdown warning −15% and limit −25%,
thesis check when a position is −20% below its peak since purchase. ETFs are exempt from
the position limit because they are already diversified.
"""

from fastapi.testclient import TestClient

from .conftest import FakeMarket, scalable_csv, upload

APPLE, MSFT, WORLD = "US0378331005", "US5949181045", "IE00B4L5Y983"
NAMES = {APPLE: "Apple", MSFT: "Microsoft", WORLD: "iShares Core MSCI World UCITS ETF"}


def buy(ref: str, day: str, isin: str, shares: str, price: str) -> str:
    return (f'{day};10:00:00;Executed;"{ref}";"{NAMES[isin]}";Security;Buy;{isin};{shares};'
            f'{price};0,00;0,00;0,00;EUR')


def test_positions_are_valued_and_large_single_stocks_are_flagged(
        client: TestClient, market: FakeMarket) -> None:
    # Apple 15 × 100 = 1,500 (15%), Microsoft 5 × 100 = 500 (5%), ETF 80 × 100 = 8,000 (80%).
    for isin in (APPLE, MSFT, WORLD):
        market.set_closes(isin, {"2025-06-02": "100"})
    upload(client, scalable_csv(buy("R1", "2025-06-02", APPLE, "15", "100,00"),
                                buy("R2", "2025-06-02", MSFT, "5", "100,00"),
                                buy("R3", "2025-06-02", WORLD, "80", "100,00")))

    risk = client.get("/risk", params={"as_of": "2025-06-03"}).json()

    assert risk["total_value"] == "10000.00"
    assert [(p["name"], p["value"], p["weight"]) for p in risk["positions"]] == [
        ("iShares Core MSCI World UCITS ETF", "8000.00", "80.0"),
        ("Apple", "1500.00", "15.0"),
        ("Microsoft", "500.00", "5.0"),
    ]
    assert risk["warnings"] == [
        {"kind": "position_limit", "subject": "Apple", "value": "15.0", "limit": "10.0"}]


def test_too_much_in_one_sector_is_flagged(client: TestClient, market: FakeMarket) -> None:
    # Apple 20% + Microsoft 20% = 40% Technology, above the 35% sector limit.
    for isin in (APPLE, MSFT, WORLD):
        market.set_closes(isin, {"2025-06-02": "100"})
    market.sectors.update({APPLE: "Technology", MSFT: "Technology"})
    upload(client, scalable_csv(buy("R1", "2025-06-02", APPLE, "20", "100,00"),
                                buy("R2", "2025-06-02", MSFT, "20", "100,00"),
                                buy("R3", "2025-06-02", WORLD, "60", "100,00")))

    risk = client.get("/risk", params={"as_of": "2025-06-03"}).json()

    assert risk["sectors"] == [{"sector": "Diversified (ETFs)", "weight": "60.0"},
                               {"sector": "Technology", "weight": "40.0"}]
    assert {"kind": "sector_limit", "subject": "Technology", "value": "40.0",
            "limit": "35.0"} in risk["warnings"]


def test_a_stock_well_below_its_peak_asks_for_a_thesis_check(
        client: TestClient, market: FakeMarket) -> None:
    # Bought at 100, peaked at 150, now 115: −23.3% from the peak, past the −20% check.
    market.set_closes(APPLE, {"2025-03-03": "100", "2025-04-01": "150", "2025-06-02": "115"})
    upload(client, scalable_csv(buy("R1", "2025-03-03", APPLE, "1", "100,00")))

    warnings = client.get("/risk", params={"as_of": "2025-06-03"}).json()["warnings"]

    assert {"kind": "thesis_check", "subject": "Apple", "value": "-23.3",
            "limit": "-20.0"} in warnings


def test_portfolio_drawdown_ignores_new_money_and_switches_to_defensive_at_the_limit(
        client: TestClient, market: FakeMarket) -> None:
    # 10 ETF @ 100 → 120 → 90: −25% from the peak. Buying 10 more at 90 adds money,
    # not performance, so the drawdown stays −25% and hits the −25% limit.
    market.set_closes(WORLD, {"2025-03-03": "100", "2025-04-01": "120", "2025-05-02": "90",
                              "2025-06-02": "90"})
    upload(client, scalable_csv(buy("R1", "2025-03-03", WORLD, "10", "100,00"),
                                buy("R2", "2025-05-02", WORLD, "10", "90,00")))

    risk = client.get("/risk", params={"as_of": "2025-06-03"}).json()

    assert (risk["drawdown"], risk["defensive"]) == ("-25.0", True)
    assert {"kind": "drawdown_limit", "subject": "Portfolio", "value": "-25.0",
            "limit": "-25.0"} in risk["warnings"]


def row(ref: str, day: str, kind: str, isin: str, shares: str, price: str = "0,00") -> str:
    return (f'{day};10:00:00;Executed;"{ref}";"{NAMES[isin]}";Security;{kind};{isin};{shares};'
            f'{price};0,00;0,00;0,00;EUR')


def test_a_split_booked_out_first_does_not_look_like_a_loss(
        client: TestClient, market: FakeMarket) -> None:
    # Split-adjusted prices 60 → 50: −16.7%. 3 shares became 6, which is not a gain,
    # so the pre-split peak must still count.
    market.set_closes(APPLE, {"2025-03-03": "60", "2025-04-01": "50", "2025-06-02": "50"})
    upload(client, scalable_csv(row("R1", "2025-03-03", "Buy", APPLE, "3", "100,00"),
                                row("R2", "2025-04-01", "Corporate action", APPLE, "-3"),
                                row("R3", "2025-04-01", "Corporate action", APPLE, "6")))

    assert client.get("/risk", params={"as_of": "2025-06-03"}).json()["drawdown"] == "-16.7"


def test_a_custody_transfer_does_not_restart_the_peak(
        client: TestClient, market: FakeMarket) -> None:
    # Peak 150 before the bank move, 115 after it: still −23.3% from the peak.
    market.set_closes(APPLE, {"2025-03-03": "100", "2025-04-01": "150", "2025-12-08": "115"})
    upload(client, scalable_csv(row("R1", "2025-03-03", "Buy", APPLE, "1", "100,00"),
                                row("R2", "2025-12-05", "Security transfer", APPLE, "-1", "120,00"),
                                row("R3", "2025-12-06", "Security transfer", APPLE, "1", "120,00")))

    risk = client.get("/risk", params={"as_of": "2025-12-09"}).json()

    assert {"kind": "thesis_check", "subject": "Apple", "value": "-23.3",
            "limit": "-20.0"} in risk["warnings"]
    assert risk["drawdown"] == "-23.3"


def test_a_holding_priced_late_is_not_counted_as_a_loss(
        client: TestClient, market: FakeMarket) -> None:
    # Microsoft is bought a week in, but its prices only start a month later;
    # everything is flat, so there is no drawdown.
    market.set_closes(WORLD, {"2025-03-03": "100", "2025-03-10": "100", "2025-04-01": "100",
                              "2025-06-02": "100"})
    market.set_closes(MSFT, {"2025-04-01": "100", "2025-06-02": "100"})
    upload(client, scalable_csv(row("R1", "2025-03-03", "Buy", WORLD, "10", "100,00"),
                                row("R2", "2025-03-10", "Buy", MSFT, "10", "100,00")))

    assert client.get("/risk", params={"as_of": "2025-06-03"}).json()["drawdown"] == "0.0"


def test_each_position_carries_its_sector(client: TestClient, market: FakeMarket) -> None:
    market.set_closes(APPLE, {"2025-06-02": "100"})
    market.sectors[APPLE] = "Technology"
    upload(client, scalable_csv(buy("R1", "2025-06-02", APPLE, "1", "100,00")))

    position = client.get("/risk", params={"as_of": "2025-06-03"}).json()["positions"][0]

    assert position["sector"] == "Technology"
