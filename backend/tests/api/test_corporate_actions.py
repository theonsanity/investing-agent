"""Transfers, splits, bonus shares and ISIN changes must keep the original cost basis.

Gains below the €1,000 default allowance show up as `allowance_used`.
"""

from fastapi.testclient import TestClient

from .conftest import scalable_csv, upload

OLD, NEW = "US5949603048", "US5949604038"


def row(ref: str, day: str, kind: str, isin: str, shares: str, price: str = "0,00",
        name: str = "Example") -> str:
    return f'{day};10:00:00;Executed;"{ref}";"{name}";Security;{kind};{isin};{shares};{price};0,00;0,00;0,00;EUR'


def test_custody_transfer_keeps_the_original_purchase_price(client: TestClient) -> None:
    # Bought at 100; moved out and back in at 250 (transfer price); sold at 150 → gain 500.
    upload(client, scalable_csv(
        row("R1", "2025-01-10", "Buy", OLD, "10", "100,00"),
        row("R2", "2025-12-05", "Security transfer", OLD, "-10", "250,00"),
        row("R3", "2025-12-06", "Security transfer", OLD, "10", "250,00"),
        row("R4", "2025-12-20", "Sell", OLD, "10", "150,00"),
    ))

    assert client.get("/tax/2025").json()["allowance_used"] == "500.00"


def test_stock_split_doubles_shares_at_the_same_total_cost(client: TestClient) -> None:
    # 3 @ 300 = 900; 2:1 split booked as −3 / +6 → 6 shares; sold @ 200 = 1,200 → gain 300.
    upload(client, scalable_csv(
        row("R1", "2025-01-10", "Buy", OLD, "3", "300,00"),
        row("R2", "2025-09-03", "Corporate action", OLD, "6"),
        row("R3", "2025-09-03", "Corporate action", OLD, "-3"),
        row("R4", "2025-10-01", "Sell", OLD, "6", "200,00"),
    ))

    assert client.get("/tax/2025").json()["allowance_used"] == "300.00"


def test_bonus_shares_spread_the_cost_over_more_shares(client: TestClient) -> None:
    # 10 @ 100 = 1,000; +5 bonus shares (no outgoing row); sold 15 @ 80 = 1,200 → gain 200.
    upload(client, scalable_csv(
        row("R1", "2025-01-10", "Buy", OLD, "10", "100,00"),
        row("R2", "2025-06-10", "Corporate action", OLD, "5"),
        row("R3", "2025-10-01", "Sell", OLD, "15", "80,00"),
    ))

    assert client.get("/tax/2025").json()["allowance_used"] == "200.00"


def test_isin_change_moves_the_position_and_its_cost(client: TestClient) -> None:
    # 10 old @ 100; exchanged 10 old → 1 new; sold 1 new @ 1,500 → gain 500.
    upload(client, scalable_csv(
        row("R1", "2025-01-10", "Buy", OLD, "10", "100,00"),
        row("R2", "2025-08-03", "Corporate action", OLD, "-10"),
        row("R3", "2025-08-03", "Corporate action", NEW, "1"),
        row("R4", "2025-10-01", "Sell", NEW, "1", "1500,00"),
    ))

    assert client.get("/holdings").json() == []
    assert client.get("/tax/2025").json()["allowance_used"] == "500.00"


def test_a_sale_on_split_day_counts_the_split_shares(client: TestClient) -> None:
    # 3 @ 300 = 900; split to 6 and sell all 6 @ 200 on the same day → gain 300.
    upload(client, scalable_csv(
        row("R1", "2025-01-10", "Buy", OLD, "3", "300,00"),
        row("R2", "2025-09-03", "Sell", OLD, "6", "200,00"),
        row("R3", "2025-09-03", "Corporate action", OLD, "-3"),
        row("R4", "2025-09-03", "Corporate action", OLD, "6"),
    ))

    assert client.get("/tax/2025").json()["allowance_used"] == "300.00"


def test_converted_shares_stay_first_in_line_for_fifo(client: TestClient) -> None:
    # Old ISIN bought Jan @ 100, new ISIN bought Jun @ 300, old converts 1:1 in Aug.
    # Selling 1 new share must use the older January lot: gain 400 − 100 = 300.
    upload(client, scalable_csv(
        row("R1", "2025-01-10", "Buy", OLD, "1", "100,00"),
        row("R2", "2025-06-10", "Buy", NEW, "1", "300,00"),
        row("R3", "2025-08-03", "Corporate action", OLD, "-1"),
        row("R4", "2025-08-03", "Corporate action", NEW, "1"),
        row("R5", "2025-10-01", "Sell", NEW, "1", "400,00"),
    ))

    assert client.get("/tax/2025").json()["allowance_used"] == "300.00"


def test_selling_more_than_imported_is_a_clear_client_error(client: TestClient) -> None:
    upload(client, scalable_csv(row("R1", "2025-10-01", "Sell", OLD, "1", "400,00")))

    response = client.get("/tax/2025")

    assert response.status_code == 422
    assert OLD in response.json()["detail"]


def test_an_isin_change_keeps_the_holdings_readable_name(client: TestClient) -> None:
    # Scalable books the new ISIN with the ISIN itself as its description.
    upload(client, scalable_csv(
        row("R1", "2025-01-10", "Buy", OLD, "10", "100,00", name="MicroVision"),
        row("R2", "2025-08-03", "Corporate action", OLD, "-10", name="MicroVision"),
        row("R3", "2025-08-03", "Corporate action", NEW, "1", name=NEW),
    ))

    assert client.get("/holdings").json() == [{"isin": NEW, "name": "MicroVision", "quantity": "1"}]
