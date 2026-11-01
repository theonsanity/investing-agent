from fastapi.testclient import TestClient

from .conftest import scalable_csv, upload


def test_tax_for_a_year_uses_imported_trades_dividends_and_my_allowance(
        client: TestClient) -> None:
    # Scalable: sold shares are positive; `amount` is shares × price (gross); fee and tax
    # are separate columns.
    # Distributions: `amount` is paid out after tax, so gross = amount + tax.
    upload(client, scalable_csv(
        '2025-01-10;10:00:00;Executed;"R1";"Apple";Security;Buy;US0378331005;10;100,00;-1.000,00;0,99;0,00;EUR',
        '2025-05-15;10:00:00;Executed;"R2";"Apple";Security;Distribution;US0378331005;;;70,00;0,00;30,00;EUR',
        '2025-06-10;10:00:00;Executed;"R3";"Apple";Security;Sell;US0378331005;10;400,00;4.000,00;0,99;500,00;EUR',
    ))
    assert client.put("/settings", json={"sparerpauschbetrag": "2000"}).status_code == 200

    # Gain 4,000 − 0.99 − 1,000.99 = 2,998.02; dividend gross 100 → 3,098.02.
    # − 2,000 allowance = 1,098.02 → KapESt 274.505 → 274.51, Soli 15.09805 → 15.09.
    tax = client.get("/tax/2025").json()

    assert tax["taxable"] == "1098.02"
    assert tax["allowance_used"] == "2000.00"
    assert tax["tax_due"] == "289.60"


def test_a_bank_period_shows_only_that_banks_income_like_its_certificate(
        client: TestClient) -> None:
    # Custody moved banks on 2025-12-06. Bought 20 @ 100 at the old bank;
    # sold 10 @ 150 before the move (gain 500) and 10 @ 120 after it (gain 200).
    # The new bank's figure still uses the original purchase price.
    upload(client, scalable_csv(
        '2025-01-10;10:00:00;Executed;"R1";"Apple";Security;Buy;US0378331005;20;100,00;-2.000,00;0,00;0,00;EUR',
        '2025-06-10;10:00:00;Executed;"R2";"Apple";Security;Sell;US0378331005;10;150,00;1.500,00;0,00;0,00;EUR',
        '2025-12-17;10:00:00;Executed;"R3";"Apple";Security;Sell;US0378331005;10;120,00;1.200,00;0,00;0,00;EUR',
    ))

    old_bank = client.get("/tax/2025", params={"until": "2025-12-05"}).json()
    new_bank = client.get("/tax/2025", params={"since": "2025-12-06"}).json()
    whole_year = client.get("/tax/2025").json()

    assert (old_bank["stock_gains"], old_bank["capital_income"]) == ("500.00", "500.00")
    assert (new_bank["stock_gains"], new_bank["capital_income"]) == ("200.00", "200.00")
    assert whole_year["stock_gains"] == "700.00"


def test_the_sales_behind_a_years_gains_are_listed(client: TestClient) -> None:
    upload(client, scalable_csv(
        '2025-01-10;10:00:00;Executed;"R1";"Apple";Security;Buy;US0378331005;20;100,00;-2.000,00;0,00;0,00;EUR',
        '2025-06-10;10:00:00;Executed;"R2";"Apple";Security;Sell;US0378331005;10;150,00;1.500,00;1,00;0,00;EUR',
        '2025-02-10;10:00:00;Executed;"R3";"iShares Core MSCI World UCITS ETF";Security;Buy;IE00B4L5Y983;10;100,00;-1.000,00;0,00;0,00;EUR',
        '2025-07-10;10:00:00;Executed;"R4";"iShares Core MSCI World UCITS ETF";Security;Sell;IE00B4L5Y983;10;110,00;1.100,00;0,00;0,00;EUR',
        '2024-12-10;10:00:00;Executed;"R5";"Apple";Security;Buy;US0378331005;1;90,00;-90,00;0,00;0,00;EUR',
    ))

    sales = client.get("/tax/2025/sales").json()

    # FIFO: the 2024 share is sold first. 10 × 150 − 1 fee − (90 + 9 × 100) = 509.
    # ETF gain 100, of which 70 taxable after the 30% Teilfreistellung.
    assert sales == [
        {"on": "2025-06-10", "isin": "US0378331005", "name": "Apple", "quantity": "10",
         "proceeds": "1499.00", "gain": "509.00", "taxable_gain": "509.00"},
        {"on": "2025-07-10", "isin": "IE00B4L5Y983", "name": "iShares Core MSCI World UCITS ETF",
         "quantity": "10", "proceeds": "1100.00", "gain": "100.00", "taxable_gain": "70.00"},
    ]


def test_a_fund_named_without_etf_still_gets_the_teilfreistellung(client: TestClient) -> None:
    # Irish fund share class "(Acc)": gain 1,000 → 30% exempt → 700, under the allowance.
    upload(client, scalable_csv(
        '2025-01-10;10:00:00;Executed;"R1";"Invesco CoinShares Global Blockchain (Acc)";Security;Buy;IE00BGBN6P67;10;100,00;-1.000,00;0,00;0,00;EUR',
        '2025-06-10;10:00:00;Executed;"R2";"Invesco CoinShares Global Blockchain (Acc)";Security;Sell;IE00BGBN6P67;10;200,00;2.000,00;0,00;0,00;EUR',
    ))

    assert client.get("/tax/2025").json()["allowance_used"] == "700.00"
