"""Trading audit: did each of my trades beat simply holding, or simply buying the ETF?

Defaults: a trade's trigger looks at the move over the 28 days before it (±10%) and
earnings in the 7 days before it; its outcome is measured 90 days later.
"""

from datetime import date

from fastapi.testclient import TestClient

from .conftest import FakeMarket, scalable_csv, upload

APPLE = "US0378331005"
WORLD = "IE00B4L5Y983"  # benchmark: iShares Core MSCI World


def trade(ref: str, day: str, kind: str, shares: str, price: str) -> str:
    return (f'{day};10:00:00;Executed;"{ref}";"Apple";Security;{kind};{APPLE};{shares};'
            f'{price};0,00;0,00;0,00;EUR')


def test_a_buy_after_a_drop_is_compared_with_buying_the_etf(
        client: TestClient, market: FakeMarket) -> None:
    # Fell 100 → 90 (−10%) in the 4 weeks before the buy; 90 days later 108 (+20%).
    # The ETF made +5% over the same 90 days, so the buy beat it by 15 points.
    market.set_closes(APPLE, {"2025-02-03": "100", "2025-03-03": "90", "2025-06-01": "108"})
    market.set_closes(WORLD, {"2025-03-03": "100", "2025-06-01": "105"})
    upload(client, scalable_csv(trade("R1", "2025-03-03", "Buy", "10", "90,00")))

    audit = client.get("/audit", params={"as_of": "2025-12-31"}).json()

    assert audit["trades"] == [{
        "on": "2025-03-03", "isin": APPLE, "name": "Apple", "side": "buy",
        "trigger": "bought_after_drop", "move_before": "-10.0",
        "after_90_days": "20.0", "benchmark_after_90_days": "5.0", "edge": "15.0",
    }]


def test_a_sale_after_a_rise_is_compared_with_holding_on(
        client: TestClient, market: FakeMarket) -> None:
    # Rose 100 → 110 (+10%) before selling at 110; 90 days later 99 (−10%):
    # selling avoided a 10% drop, an edge of +10 points over holding.
    market.set_closes(APPLE, {"2025-01-06": "80", "2025-02-03": "100", "2025-03-03": "110",
                              "2025-06-01": "99"})
    upload(client, scalable_csv(trade("R1", "2025-01-06", "Buy", "10", "80,00"),
                                trade("R2", "2025-03-03", "Sell", "10", "110,00")))

    sale = client.get("/audit", params={"as_of": "2025-12-31"}).json()["trades"][1]

    assert (sale["side"], sale["trigger"], sale["move_before"]) == ("sell", "sold_after_rise", "10.0")
    assert (sale["after_90_days"], sale["benchmark_after_90_days"], sale["edge"]) == ("-10.0", None, "10.0")


def test_trades_shortly_after_earnings_are_grouped_as_earnings_trades(
        client: TestClient, market: FakeMarket) -> None:
    market.set_closes(APPLE, {"2025-02-03": "100", "2025-03-03": "90"})
    market.earnings[APPLE] = [date(2025, 2, 28)]
    upload(client, scalable_csv(trade("R1", "2025-03-03", "Buy", "10", "90,00")))

    bought = client.get("/audit", params={"as_of": "2025-04-01"}).json()["trades"][0]

    # Earnings come first even though the stock also fell 10%; too recent to judge yet.
    assert bought["trigger"] == "after_earnings"
    assert (bought["after_90_days"], bought["edge"]) == (None, None)


def test_the_summary_says_whether_each_habit_pays(
        client: TestClient, market: FakeMarket) -> None:
    # Two dip buys: one beat the ETF by 15 points, one trailed it by 5 → hit rate 50%,
    # average edge +5. One recent dip buy is still pending and not counted.
    market.set_closes(APPLE, {"2025-02-03": "100", "2025-03-03": "90", "2025-06-01": "108",
                              "2025-04-01": "80", "2025-05-01": "70", "2025-07-30": "70",
                              "2025-11-01": "100", "2025-12-01": "90"})
    market.set_closes(WORLD, {"2025-03-03": "100", "2025-06-01": "105",
                              "2025-05-01": "100", "2025-07-30": "105"})
    upload(client, scalable_csv(trade("R1", "2025-03-03", "Buy", "1", "90,00"),
                                trade("R2", "2025-05-01", "Buy", "1", "70,00"),
                                trade("R3", "2025-12-01", "Buy", "1", "90,00")))

    summary = client.get("/audit", params={"as_of": "2025-12-31"}).json()["summary"]

    assert summary == [{"side": "buy", "trigger": "bought_after_drop", "trades": 3, "judged": 2,
                        "hit_rate": "50.0", "average_edge": "5.0"}]


def test_buys_and_sells_after_earnings_are_judged_separately(
        client: TestClient, market: FakeMarket) -> None:
    market.set_closes(APPLE, {"2025-01-06": "100", "2025-03-03": "100", "2025-06-01": "120"})
    market.set_closes(WORLD, {"2025-03-03": "100", "2025-06-01": "100"})
    market.earnings[APPLE] = [date(2025, 2, 28)]
    upload(client, scalable_csv(trade("R1", "2025-01-06", "Buy", "2", "100,00"),
                                trade("R2", "2025-03-03", "Buy", "1", "100,00"),
                                trade("R3", "2025-03-03", "Sell", "1", "100,00")))

    summary = client.get("/audit", params={"as_of": "2025-12-31"}).json()["summary"]
    groups = {(s["side"], s["trigger"]): s["average_edge"] for s in summary}

    # The stock then rose 20%: buying after earnings beat the flat ETF by 20, selling lost 20.
    assert groups[("buy", "after_earnings")] == "20.0"
    assert groups[("sell", "after_earnings")] == "-20.0"


def test_later_splits_do_not_distort_the_result(
        client: TestClient, market: FakeMarket) -> None:
    # Bought at 1,000 before a 10:1 split; the price source shows split-adjusted closes
    # (100 → 120), so the outcome must use those closes, not the 1,000 execution price.
    market.set_closes(APPLE, {"2025-02-03": "100", "2025-03-03": "100", "2025-06-01": "120"})
    market.set_closes(WORLD, {"2025-03-03": "100", "2025-06-01": "100"})
    upload(client, scalable_csv(trade("R1", "2025-03-03", "Buy", "1", "1000,00")))

    bought = client.get("/audit", params={"as_of": "2025-12-31"}).json()["trades"][0]

    assert (bought["move_before"], bought["after_90_days"], bought["edge"]) == ("0.0", "20.0", "20.0")


def test_a_price_series_that_stops_does_not_count_as_an_outcome(
        client: TestClient, market: FakeMarket) -> None:
    # Last price two weeks after the buy (e.g. delisted): no 90-day outcome to judge.
    market.set_closes(APPLE, {"2025-03-03": "100", "2025-03-17": "50"})
    market.set_closes(WORLD, {"2025-03-03": "100", "2025-06-01": "100"})
    upload(client, scalable_csv(trade("R1", "2025-03-03", "Buy", "1", "100,00")))

    bought = client.get("/audit", params={"as_of": "2025-12-31"}).json()["trades"][0]

    assert (bought["after_90_days"], bought["edge"]) == (None, None)


def test_trades_just_before_earnings_get_their_own_group(
        client: TestClient, market: FakeMarket) -> None:
    market.set_closes(APPLE, {"2025-03-03": "100"})
    market.earnings[APPLE] = [date(2025, 3, 5)]
    upload(client, scalable_csv(trade("R1", "2025-03-03", "Buy", "1", "100,00")))

    bought = client.get("/audit", params={"as_of": "2025-04-01"}).json()["trades"][0]

    assert bought["trigger"] == "before_earnings"
