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
