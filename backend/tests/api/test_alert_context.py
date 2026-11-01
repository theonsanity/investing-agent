"""Phase 3a: price alerts explain the move (an AI analyst reads the recent headlines),
and a "buy when it turns" stock emails when its trend turns up."""

from dataclasses import replace
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from investing_agent.market import NewsItem

from .conftest import FakeAnalyst, FakeClock, FakeMarket, Outbox, scalable_csv, upload
from .test_scores import STRONG

APPLE = "US0378331005"


def bought_apple_at_100(client: TestClient) -> None:
    upload(client, scalable_csv(
        f'2025-06-02;10:00:00;Executed;"R1";"Apple";Security;Buy;{APPLE};10;100,00;'
        '-1.000,00;0,00;0,00;EUR'))


def test_a_price_alert_says_why_the_stock_moved_and_what_to_consider(
        client: TestClient, market: FakeMarket, outbox: Outbox, analyst: FakeAnalyst) -> None:
    bought_apple_at_100(client)
    market.set_closes(APPLE, {"2025-06-03": "112"})
    market.headlines[APPLE] = [NewsItem(datetime(2025, 6, 3, 13, 0), "Apple beats estimates",
                                        "Reuters", "Revenue up 9%.")]

    client.post("/jobs/price-alerts")

    body = outbox.sent[0].body
    assert "Why: Quarterly results beat estimates and guidance was raised." in body
    assert "Thesis: intact. Suggestion: hold." in body
    assert "Risk to watch: Guidance cut at the next report." in body
    # Selling all 10 now: gain 120, under the €1,000 allowance → no tax.
    assert "Selling all 10 shares now: tax €0.00, you keep €1,120.00." in body
    assert analyst.seen[0].headlines[0].title == "Apple beats estimates"
    assert "Not financial advice" in body


def test_without_an_analysis_the_alert_still_arrives(
        client: TestClient, market: FakeMarket, outbox: Outbox, analyst: FakeAnalyst) -> None:
    analyst.view = None  # Bedrock unavailable, or the model declined
    bought_apple_at_100(client)
    market.set_closes(APPLE, {"2025-06-03": "112"})

    client.post("/jobs/price-alerts")

    assert "No analysis available this time." in outbox.sent[0].body


def daily(start: str, prices: list[float]) -> dict[str, str]:
    first = date.fromisoformat(start)
    return {(first + timedelta(days=i)).isoformat(): f"{p:.2f}" for i, p in enumerate(prices)}


def test_a_strong_stock_that_was_falling_emails_when_its_trend_turns_up(
        client: TestClient, market: FakeMarket, outbox: Outbox, clock: FakeClock) -> None:
    # 260 days falling, then a sharp recovery over 60 days: price above both averages and
    # the 50-day above the 200-day by the end.
    falling = [200 - i * 0.5 for i in range(260)]
    rising = [falling[-1] + i * 3 for i in range(1, 61)]
    closes = daily("2024-09-01", falling + rising)
    market.companies[APPLE] = replace(STRONG, name="Apple")
    client.put(f"/watchlist/{APPLE}")
    day_falling = date(2024, 9, 1) + timedelta(days=259)
    day_turned = date(2024, 9, 1) + timedelta(days=319)

    market.set_closes(APPLE, {d: p for d, p in closes.items() if d <= day_falling.isoformat()})
    clock.now = datetime.combine(day_falling, datetime.min.time()).replace(hour=22)
    client.post("/jobs/price-alerts")
    assert outbox.sent == []

    market.set_closes(APPLE, closes)
    clock.now = datetime.combine(day_turned, datetime.min.time()).replace(hour=22)
    client.post("/jobs/price-alerts")

    assert [e.subject for e in outbox.sent] == ["Apple: trend turned up (was strong but falling)"]
    assert "28/30" in outbox.sent[0].body
