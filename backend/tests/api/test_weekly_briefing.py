"""Phase 3d: a weekly briefing (email on Saturday morning, and a dashboard view): how the
portfolio did against MSCI World, the biggest movers, what changed per holding since the last
briefing, the risks, next week's reports and the tax allowance left, with the AI analyst's
big-picture summary."""

from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal as D

from fastapi.testclient import TestClient

from investing_agent.analyst import WeeklyView
from investing_agent.market import EarningsEvent

from .conftest import FakeAnalyst, FakeClock, FakeMarket, Outbox, scalable_csv, upload
from .test_scores import STRONG

APPLE, MSFT, WORLD = "US0378331005", "US5949181045", "IE00B4L5Y983"
NAMES = {APPLE: "Apple", MSFT: "Microsoft", WORLD: "iShares Core MSCI World UCITS ETF"}
SATURDAY = datetime(2025, 6, 7, 9, 0)


def buy(ref: str, isin: str, shares: str) -> str:
    return (f'2025-05-02;10:00:00;Executed;"{ref}";"{NAMES[isin]}";Security;Buy;{isin};{shares};'
            '100,00;0,00;0,00;0,00;EUR')


def portfolio(client: TestClient, market: FakeMarket) -> None:
    # A week ago (Fri 30 May) → now (Fri 6 Jun): Apple 100 → 110, Microsoft 100 → 95,
    # MSCI World (the benchmark and the ETF) 100 → 102.
    market.set_closes(APPLE, {"2025-05-30": "100", "2025-06-06": "110"})
    market.set_closes(MSFT, {"2025-05-30": "100", "2025-06-06": "95"})
    market.set_closes(WORLD, {"2025-05-30": "100", "2025-06-06": "102"})
    upload(client, scalable_csv(buy("R1", APPLE, "20"), buy("R2", MSFT, "10"),
                                buy("R3", WORLD, "70")))


def test_the_briefing_shows_the_week_against_the_benchmark_and_the_risks(
        client: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    portfolio(client, market)
    clock.now = SATURDAY

    briefing = client.get("/briefing").json()

    # Before: 2,000 + 1,000 + 7,000 = 10,000. After: 2,200 + 950 + 7,140 = 10,290.
    assert briefing["week"] == {"start": "2025-05-30", "end": "2025-06-06"}
    assert briefing["value"] == "10290.00"
    assert briefing["change"] == "290.00"
    assert briefing["change_pct"] == "2.9"
    assert briefing["benchmark_pct"] == "2.0"
    assert [(m["name"], m["change_pct"]) for m in briefing["movers"]] == [
        ("Apple", "10.0"), ("iShares Core MSCI World UCITS ETF", "2.0"), ("Microsoft", "-5.0")]
    assert "Apple is 21.4% of the portfolio (limit 10.0%)." in briefing["risks"]
    assert briefing["tax"] == {"year": 2025, "allowance_left": "1000.00", "tax_due": "0.00"}


def test_the_weekly_email_has_the_summary_next_weeks_reports_and_what_changed(
        client: TestClient, market: FakeMarket, clock: FakeClock, outbox: Outbox,
        analyst: FakeAnalyst) -> None:
    portfolio(client, market)
    market.companies[APPLE] = replace(STRONG, name="Apple")
    market.events[APPLE] = [EarningsEvent(datetime(2025, 6, 4, 20, 5), D("1.80"), D("1.95")),
                            EarningsEvent(datetime(2025, 9, 1, 20, 5), D("1.90"), None)]
    market.events[MSFT] = [EarningsEvent(datetime(2025, 6, 10, 20, 5), D("3.10"), None)]
    clock.now = SATURDAY

    assert client.post("/jobs/weekly-briefing").json() == {"sent": True}

    email = outbox.sent[0]
    assert email.subject == "Weekly briefing: portfolio +2.9%, MSCI World +2.0%"
    assert "A good week, led by Apple." in email.body
    assert "- Apple: reported EPS 1.95 vs 1.80 expected (beat)" in email.body
    assert "- Microsoft: Tue 10 Jun, 22:05 CET (after the US close)" in email.body
    assert "Apple is 21.4% of the portfolio (limit 10.0%)." in email.body
    assert "Sparerpauschbetrag left for 2025: €1,000.00" in email.body
    assert "Apple" in analyst.weekly_seen[0]

    # The dashboard shows the last summary too.
    assert client.get("/briefing").json()["summary"] == {
        "on": "2025-06-07", "text": "A good week, led by Apple.",
        "focus": ["Apple's weight is above your limit."]}


def test_score_and_trend_changes_are_listed_against_the_last_briefing(
        client: TestClient, market: FakeMarket, clock: FakeClock, outbox: Outbox) -> None:
    # 220 rising days, then a slide: the trend turns from up to sideways or down.
    start = date(2024, 10, 1)
    rising = {(start + timedelta(days=i)).isoformat(): f"{100 + i * 0.5:.2f}" for i in range(220)}
    market.companies[APPLE] = replace(STRONG, name="Apple")
    upload(client, scalable_csv(
        f'2024-10-01;10:00:00;Executed;"R1";"Apple";Security;Buy;{APPLE};10;100,00;'
        '-1.000,00;0,00;0,00;EUR'))
    market.set_closes(APPLE, rising)
    clock.now = datetime.combine(start + timedelta(days=219), datetime.min.time())
    client.post("/jobs/weekly-briefing")

    falling = {(start + timedelta(days=220 + i)).isoformat(): f"{209 - i * 4:.2f}"
               for i in range(30)}
    market.set_closes(APPLE, rising | falling)
    clock.now = datetime.combine(start + timedelta(days=249), datetime.min.time())

    client.post("/jobs/refresh-market")  # the Saturday run refreshes prices first
    changes = client.get("/briefing").json()["changes"]

    assert any(c["name"] == "Apple" and c["what"].startswith("trend turned ") for c in changes)
