"""Phase 2b: the decision journal and the two comparison portfolios.

- A saved monthly plan is the agent's recommendation: buy the world ETF for the ETF part,
  split the stock part equally across the eligible holdings, and the trims.
- Real trades of the same stock and direction within 7 days follow a recommendation;
  every other trade after the journal starts is the investor's own idea.
- The paper portfolio copies the real one when the first plan is saved, then only does
  what the agent recommended. The benchmark puts every deposit and withdrawal into the
  MSCI World ETF on the same day.
"""

from datetime import datetime

from fastapi.testclient import TestClient

from .conftest import FakeClock, FakeMarket, scalable_csv, upload

WORLD, APPLE, MSFT = "IE00B4L5Y983", "US0378331005", "US5949181045"


def trade(ref: str, day: str, kind: str, isin: str, name: str, shares: str, price: str,
          fee: str = "0,00") -> str:
    amount = f"-{int(float(shares) * float(price.replace(',', '.')))},00" if kind == "Buy" else \
        f"{int(float(shares) * float(price.replace(',', '.')))},00"
    return (f'{day};10:00:00;Executed;"{ref}";"{name}";Security;{kind};{isin};{shares};{price};'
            f'{amount};{fee};0,00;EUR')


def cash(ref: str, day: str, kind: str, amount: str) -> str:
    return f'{day};10:00:00;Executed;"{ref}";"";Cash;{kind};;;;{amount};0,00;0,00;EUR'


def portfolio(client: TestClient, market: FakeMarket) -> None:
    """Deposited 2,000; bought 10 ETF and 5 each of Apple and Microsoft at 100.
    The single-stock limit is raised to 50% so the plan has no trims."""
    client.put("/settings", json={"position_limit": "50"})
    for isin in (WORLD, APPLE, MSFT):
        market.set_closes(isin, {"2025-05-02": "100", "2025-06-02": "100"})
    upload(client, scalable_csv(
        cash("C1", "2025-05-01", "Deposit", "2.000,00"),
        trade("R1", "2025-05-02", "Buy", WORLD, "iShares Core MSCI World UCITS ETF", "10", "100,00"),
        trade("R2", "2025-05-02", "Buy", APPLE, "Apple", "5", "100,00"),
        trade("R3", "2025-05-02", "Buy", MSFT, "Microsoft", "5", "100,00"),
    ))


def test_saving_the_monthly_plan_logs_its_recommendations(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    # Value 2,000: ETF 50%, so 1,000 new cash → 500 to the ETF, 250 each to two stocks.
    portfolio(client, market)
    clock.now = datetime(2025, 6, 3, 18, 0)

    assert client.post("/plans", json={"amount": "1000"}).status_code == 200
    client.post("/plans", json={"amount": "1000"})  # saving again replaces this month's plan

    recommendations = client.get("/journal").json()["recommendations"]
    assert [(r["on"], r["side"], r["name"], r["amount"]) for r in recommendations] == [
        ("2025-06-03", "buy", "iShares Core MSCI World UCITS ETF", "500.00"),
        ("2025-06-03", "buy", "Apple", "250.00"),
        ("2025-06-03", "buy", "Microsoft", "250.00"),
    ]
    assert {r["status"] for r in recommendations} == {"open"}


def test_trades_are_matched_to_recommendations_or_logged_as_own_ideas(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    portfolio(client, market)
    clock.now = datetime(2025, 6, 3, 18, 0)
    client.post("/plans", json={"amount": "1000"})

    upload(client, scalable_csv(
        trade("R4", "2025-06-05", "Buy", WORLD, "iShares Core MSCI World UCITS ETF", "5", "100,00"),
        trade("R5", "2025-06-06", "Sell", MSFT, "Microsoft", "2", "100,00"),
        trade("R6", "2025-07-30", "Buy", APPLE, "Apple", "1", "100,00"),  # too late to match
    ))
    journal = client.get("/journal").json()
    status = {r["name"]: r["status"] for r in journal["recommendations"]}
    assert status == {"iShares Core MSCI World UCITS ETF": "followed", "Apple": "open",
                      "Microsoft": "open"}
    assert [(t["on"], t["side"], t["name"]) for t in journal["own_ideas"]] == [
        ("2025-06-06", "sell", "Microsoft"), ("2025-07-30", "buy", "Apple")]

    apple = next(r for r in journal["recommendations"] if r["name"] == "Apple")
    client.put(f"/journal/{apple['id']}", json={"status": "ignored", "note": "waiting for earnings"})
    apple = next(r for r in client.get("/journal").json()["recommendations"] if r["name"] == "Apple")
    assert (apple["status"], apple["note"]) == ("ignored", "waiting for earnings")


def test_real_value_counts_cash_and_the_benchmark_buys_the_etf_with_every_deposit(
        client: TestClient, market: FakeMarket) -> None:
    # Deposits 1,000 (ETF at 100 → 10 units) and 500 (ETF at 125 → 4 units); a 200
    # withdrawal at 125 sells 1.6 units. 12.4 units at 150 = 1,860.
    # Real: bought 5 Apple at 100 with a 1 fee → cash 1,500 − 200 − 501 = 799; Apple at 120.
    market.set_closes(WORLD, {"2025-01-02": "100", "2025-03-03": "125", "2025-06-02": "150"})
    market.set_closes(APPLE, {"2025-01-03": "100", "2025-06-02": "120"})
    upload(client, scalable_csv(
        cash("C1", "2025-01-02", "Deposit", "1.000,00"),
        trade("R1", "2025-01-03", "Buy", APPLE, "Apple", "5", "100,00", fee="1,00"),
        cash("C2", "2025-03-03", "Deposit", "500,00"),
        cash("C3", "2025-03-03", "Withdrawal", "-200,00"),
    ))

    performance = client.get("/performance", params={"as_of": "2025-06-03"}).json()

    assert performance["contributions"] == "1300.00"
    assert performance["real"] == {"securities": "600.00", "cash": "799.00", "value": "1399.00"}
    assert performance["benchmark"]["value"] == "1860.00"
    assert performance["paper"] is None


def test_the_paper_portfolio_follows_the_agent_from_the_first_saved_plan(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    # Copy on 2025-06-03: 10 ETF, 5 Apple, 5 Microsoft and the 1,000 just deposited.
    # The plan buys 500 ETF and 250 each of Apple and Microsoft at 100.
    # The investor instead buys 10 Microsoft. Then everything rises to 110 except
    # Microsoft, which falls to 90.
    portfolio(client, market)
    upload(client, scalable_csv(cash("C2", "2025-06-03", "Deposit", "1.000,00")))
    clock.now = datetime(2025, 6, 3, 18, 0)
    client.post("/plans", json={"amount": "1000"})
    upload(client, scalable_csv(
        trade("R4", "2025-06-04", "Buy", MSFT, "Microsoft", "10", "100,00")))
    for isin, price in ((WORLD, "110"), (APPLE, "110"), (MSFT, "90")):
        market.set_closes(isin, {"2025-05-02": "100", "2025-06-02": "100", "2025-06-03": "100",
                                 "2025-06-30": price})
    client.post("/jobs/refresh-market")

    performance = client.get("/performance", params={"as_of": "2025-07-01"}).json()

    # Paper: 15 ETF + 7.5 Apple at 110 + 7.5 Microsoft at 90 = 1,650 + 825 + 675 = 3,150.
    # Real: 10 ETF + 5 Apple at 110 + 15 Microsoft at 90 = 1,100 + 550 + 1,350 = 3,000.
    assert performance["paper"] == {"since": "2025-06-03", "value": "3150.00"}
    assert performance["real"]["value"] == "3000.00"


def test_a_split_after_the_paper_start_applies_to_the_paper_portfolio_too(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    # Paper copies 5 Apple on 2025-06-03; Apple splits 2:1 on 2025-06-20 (split-adjusted
    # close 50). Without the split the paper portfolio would value 5 x 50 instead of 10 x 50.
    portfolio(client, market)
    clock.now = datetime(2025, 6, 3, 18, 0)
    client.post("/plans", json={"amount": "1"})
    upload(client, scalable_csv(
        '2025-06-20;10:00:00;Executed;"S1";"Apple";Security;Corporate action;US0378331005;-5;0,00;0,00;0,00;0,00;EUR',
        '2025-06-20;10:00:00;Executed;"S2";"Apple";Security;Corporate action;US0378331005;10;0,00;0,00;0,00;0,00;EUR',
    ))
    market.set_closes(APPLE, {"2025-05-02": "50", "2025-06-02": "50", "2025-06-30": "50"})
    for isin in (WORLD, MSFT):
        market.set_closes(isin, {"2025-05-02": "100", "2025-06-02": "100", "2025-06-30": "100"})
    client.post("/jobs/refresh-market")

    performance = client.get("/performance", params={"as_of": "2025-07-01"}).json()

    # Same holdings plus the €1 plan, bought at the plan-day closes: equal values.
    assert performance["paper"]["value"] == performance["real"]["value"] == "2000.00"
