"""Monthly plan for new cash: the ETF / single-stock split with reasons, which holdings are
fine to add to, and trims for oversized positions with their tax. Suggestions only.

Split rule: start from today's ETF share; +25 points for concentration warnings and +25
for a drawdown warning; everything into the ETF in defensive mode.
"""

from fastapi.testclient import TestClient

from .conftest import FakeMarket, scalable_csv, upload

WORLD = "IE00B4L5Y983"
STOCKS = {"US0378331005": "Apple", "US5949181045": "Microsoft", "US88160R1014": "Tesla",
          "US67066G1040": "NVIDIA", "US0231351067": "Amazon", "US02079K3059": "Alphabet"}
APPLE = "US0378331005"


def buy(ref: str, isin: str, name: str, shares: str, price: str) -> str:
    return (f'2025-03-03;10:00:00;Executed;"{ref}";"{name}";Security;Buy;{isin};{shares};'
            f'{price};0,00;0,00;0,00;EUR')


def portfolio(client: TestClient, market: FakeMarket, apple_shares: str) -> None:
    """Everything priced at 100: ETF 40 shares, Apple as given, 10 shares of the rest."""
    for isin in (WORLD, *STOCKS):
        market.set_closes(isin, {"2025-03-03": "100", "2025-06-02": "100"})
    rows = [buy("R0", WORLD, "iShares Core MSCI World UCITS ETF", "40", "100,00")]
    rows += [buy(f"R{i}", isin, name, apple_shares if isin == APPLE else "10", "100,00")
             for i, (isin, name) in enumerate(STOCKS.items(), start=1)]
    upload(client, scalable_csv(*rows))


def test_without_warnings_new_cash_keeps_the_current_mix(
        client: TestClient, market: FakeMarket) -> None:
    # ETF 4,000 of 10,000 = 40%; every stock exactly at the 10% limit (not over it).
    portfolio(client, market, apple_shares="10")

    plan = client.get("/plan", params={"amount": "1000", "as_of": "2025-06-03"}).json()

    assert (plan["etf"], plan["stocks"]) == ("400.00", "600.00")
    assert plan["etf_target"] == "iShares Core MSCI World UCITS ETF"
    assert plan["eligible_stocks"] == sorted(STOCKS.values())
    assert plan["trims"] == []


def test_an_oversized_position_shifts_cash_to_the_etf_and_gets_a_trim_with_tax(
        client: TestClient, market: FakeMarket) -> None:
    # Apple 15 shares → total 10,500; Apple 14.3% > 10%; ETF 38.1% + 25 = 63.1%.
    # Trim to 10% of 10,500 + 1,000 new cash = 1,150 → sell 3.5 → 4 whole shares.
    # Bought and sold at 100: no gain, so no tax.
    portfolio(client, market, apple_shares="15")

    plan = client.get("/plan", params={"amount": "1000", "as_of": "2025-06-03"}).json()

    assert (plan["etf"], plan["stocks"]) == ("630.95", "369.05")
    assert "Apple" not in plan["eligible_stocks"]
    assert plan["trims"] == [{"name": "Apple", "shares": "4", "proceeds": "400.00",
                              "tax_due": "0.00", "net_proceeds": "400.00"}]
    assert any("Apple" in reason for reason in plan["reasons"])


def test_new_etf_money_goes_to_a_broad_world_etf_not_a_sector_etf(
        client: TestClient, market: FakeMarket) -> None:
    semis, acwi = "IE000I8KRLL9", "IE00B3YLTY66"
    for isin in (semis, acwi):
        market.set_closes(isin, {"2025-03-03": "100", "2025-06-02": "100"})
    upload(client, scalable_csv(
        buy("R1", semis, "iShares MSCI Global Semiconductors UCITS ETF", "50", "100,00"),
        buy("R2", acwi, "SPDR MSCI All Country World Investable Market UCITS ETF", "10", "100,00"),
    ))

    plan = client.get("/plan", params={"amount": "100", "as_of": "2025-06-03"}).json()

    assert plan["etf_target"] == "SPDR MSCI All Country World Investable Market UCITS ETF"


def test_a_trim_never_sells_more_than_a_fractional_holding(
        client: TestClient, market: FakeMarket) -> None:
    # 4.5 Apple shares worth 450 of 650 (69%): the trim would round up past the holding.
    market.set_closes(APPLE, {"2025-03-03": "100", "2025-06-02": "100"})
    market.set_closes(WORLD, {"2025-03-03": "100", "2025-06-02": "100"})
    upload(client, scalable_csv(buy("R1", APPLE, "Apple", "4,5", "100,00"),
                                buy("R2", WORLD, "iShares Core MSCI World UCITS ETF", "2", "100,00")))

    trims = client.get("/plan", params={"amount": "1", "as_of": "2025-06-03"}).json()["trims"]

    assert trims[0]["shares"] == "4"


def test_stocks_in_an_overweight_sector_are_not_suggested(
        client: TestClient, market: FakeMarket) -> None:
    portfolio(client, market, apple_shares="10")
    market.sectors.update({"US0378331005": "Technology", "US5949181045": "Technology",
                           "US67066G1040": "Technology", "US02079K3059": "Technology"})

    plan = client.get("/plan", params={"amount": "1000", "as_of": "2025-06-03"}).json()

    assert plan["eligible_stocks"] == ["Amazon", "Tesla"]


def test_holdings_without_a_price_are_not_suggested(
        client: TestClient, market: FakeMarket) -> None:
    portfolio(client, market, apple_shares="10")
    del market.closes[APPLE]

    plan = client.get("/plan", params={"amount": "1000", "as_of": "2025-06-03"}).json()

    assert "Apple" not in plan["eligible_stocks"]
