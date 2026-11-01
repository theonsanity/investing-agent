from fastapi.testclient import TestClient

from .conftest import scalable_csv, upload

APPLE = "US0378331005"


def test_uploaded_trades_become_holdings(client: TestClient) -> None:
    result = upload(client, scalable_csv(
        '2025-01-10;10:00:00;Executed;"R1";"Apple";Security;Buy;US0378331005;10;100,00;-1.000,99;0,99;0,00;EUR',
        '2025-02-10;10:00:00;Executed;"R2";"Apple";Security;Buy;US0378331005;5;120,00;-600,00;0,00;0,00;EUR',
        '2025-03-10;10:00:00;Executed;"R3";"Apple";Security;Sell;US0378331005;4;150,00;600,00;0,00;0,00;EUR',
        '2025-03-11;10:00:00;Cancelled;"R4";"Apple";Security;Buy;US0378331005;100;150,00;-15.000,00;0,00;0,00;EUR',
    ))

    assert result == {"new": 3, "duplicates": 0, "ignored": 1, "rejected": [], "unknown_types": {}}
    assert client.get("/holdings").json() == [{"isin": APPLE, "name": "Apple", "quantity": "11"}]


def test_uploading_an_overlapping_export_again_skips_known_trades(client: TestClient) -> None:
    first = '2025-01-10;10:00:00;Executed;"R1";"Apple";Security;Buy;US0378331005;10;100,00;-1.000,00;0,00;0,00;EUR'
    second = '2025-02-10;10:00:00;Executed;"R2";"Apple";Security;Buy;US0378331005;5;120,00;-600,00;0,00;0,00;EUR'
    upload(client, scalable_csv(first))

    result = upload(client, scalable_csv(first, second))

    assert result["new"] == 1
    assert result["duplicates"] == 1
    assert client.get("/holdings").json()[0]["quantity"] == "15"


def test_unreadable_rows_are_reported_with_their_line_and_the_rest_imported(
        client: TestClient) -> None:
    result = upload(client, scalable_csv(
        '2025-01-10;10:00:00;Executed;"R1";"Apple";Security;Buy;US0378331005;10;100,00;-1.000,00;0,00;0,00;EUR',
        '2025-13-45;10:00:00;Executed;"R2";"Apple";Security;Buy;US0378331005;5;120,00;-600,00;0,00;0,00;EUR',
    ))

    assert result["new"] == 1
    assert result["rejected"] == [{"line": 3, "reason": "ValueError: month must be in 1..12"}]


def test_interest_is_taxed_and_unknown_row_types_are_reported(client: TestClient) -> None:
    result = upload(client, scalable_csv(
        '2025-03-31;10:00:00;Executed;"R1";"";Cash;Interest;;;;50,00;0,00;0,00;EUR',
        '2025-04-01;10:00:00;Executed;"R2";"";Cash;Deposit;;;;500,00;0,00;0,00;EUR',
        '2025-04-02;10:00:00;Executed;"R3";"Apple";Security;Savings plan;US0378331005;1;100,00;-100,00;0,00;0,00;EUR',
    ))

    assert result["unknown_types"] == {"Savings plan": 1}
    assert client.get("/tax/2025").json()["allowance_used"] == "50.00"


def test_a_file_that_is_not_a_scalable_export_is_rejected(client: TestClient) -> None:
    response = client.post("/imports/scalable",
                           files={"file": ("x.csv", b"foo;bar\n1;2", "text/csv")})

    assert response.status_code == 400


def test_a_long_export_is_counted_correctly_across_batches(client: TestClient) -> None:
    # Rows are stored in batches; new and duplicate counts must hold across batch edges.
    def rows(n: int) -> list[str]:
        return [f'2025-01-10;10:00:00;Executed;"R{i}";"Apple";Security;Buy;US0378331005;1;100,00;'
                '-100,00;0,00;0,00;EUR' for i in range(n)]

    upload(client, scalable_csv(*rows(120)))
    result = upload(client, scalable_csv(*rows(250)))

    assert (result["new"], result["duplicates"]) == (130, 120)
    assert client.get("/holdings").json()[0]["quantity"] == "250"


def test_an_upload_starts_the_market_data_refresh(engine: object, market: object) -> None:
    # In AWS this starts the jobs Lambda in the background, so new stocks get prices
    # before a screen needs them.
    from fastapi.testclient import TestClient as Client

    from investing_agent.app import create_app
    from investing_agent.store import metadata

    started: list[bool] = []
    metadata.drop_all(engine)  # type: ignore[arg-type]
    metadata.create_all(engine)  # type: ignore[arg-type]
    client = Client(create_app(engine, market, on_upload=lambda: started.append(True)))  # type: ignore[arg-type]

    upload(client, scalable_csv(
        '2025-01-10;10:00:00;Executed;"R1";"Apple";Security;Buy;US0378331005;1;100,00;-100,00;0,00;0,00;EUR'))

    assert started == [True]
