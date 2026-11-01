"""Phase 3c: shortly after a holding or watchlist stock reports, an email with the numbers
against expectations, the AI analyst's reading (guidance, kind of miss, thesis, suggested
action) and the tax if sold now. A watcher polls every few minutes in the US reporting
windows, but only on days with a report: the evening job switches it on and off."""

from datetime import datetime
from decimal import Decimal as D

from fastapi.testclient import TestClient

from investing_agent.market import EarningsEvent, Release

from .conftest import FakeAnalyst, FakeClock, FakeMarket, Outbox, scalable_csv, upload

APPLE = "US0378331005"
REPORT = datetime(2025, 6, 4, 20, 5)  # Wed 22:05 CET, after the US close


def holding_apple(client: TestClient, market: FakeMarket, reported: str | None = None) -> None:
    market.set_closes(APPLE, {"2025-06-04": "120"})
    market.events[APPLE] = [EarningsEvent(REPORT, D("1.80"), None if reported is None else D(reported))]
    upload(client, scalable_csv(
        f'2025-01-10;10:00:00;Executed;"R1";"Apple";Security;Buy;{APPLE};10;100,00;'
        '-1.000,00;0,00;0,00;EUR'))


def watch(client: TestClient, clock: FakeClock, at: datetime) -> list[str]:
    clock.now = at
    response = client.post("/jobs/earnings-watch")
    assert response.status_code == 200
    sent: list[str] = response.json()["sent"]
    return sent


def test_the_press_release_triggers_one_results_email(
        client: TestClient, market: FakeMarket, outbox: Outbox, clock: FakeClock,
        analyst: FakeAnalyst) -> None:
    holding_apple(client, market)
    assert watch(client, clock, datetime(2025, 6, 4, 22, 0)) == []  # not out yet

    market.releases[APPLE] = Release(datetime(2025, 6, 4, 20, 6), "SEC 8-K",
                                     "https://www.sec.gov/x", "Apple reports EPS of $1.95 ...")
    assert watch(client, clock, datetime(2025, 6, 4, 22, 10)) == ["Apple"]
    assert watch(client, clock, datetime(2025, 6, 4, 22, 15)) == []  # sent once

    email = outbox.sent[0]
    assert email.subject == "Apple results are out: revenue beat, guidance raised"
    assert "Cloud revenue grew 28%; margins widened." in email.body
    assert "Kind of miss: no miss. Thesis: intact. Suggestion: hold. Growth is accelerating." in email.body
    assert "Analysts expected EPS 1.80." in email.body
    assert "Source: SEC 8-K, https://www.sec.gov/x" in email.body
    assert "Selling all 10 shares now: tax €0.00, you keep €1,200.00." in email.body
    assert "Apple reports EPS of $1.95" in analyst.reviewed[0].release


def test_without_a_press_release_the_reported_numbers_are_enough(
        client: TestClient, market: FakeMarket, outbox: Outbox, clock: FakeClock,
        analyst: FakeAnalyst) -> None:
    # Non-US companies file no 8-K; the data source shows the reported EPS instead.
    analyst.results_view = None  # and the analyst is unavailable
    holding_apple(client, market, reported="1.70")

    assert watch(client, clock, datetime(2025, 6, 4, 22, 20)) == ["Apple"]

    email = outbox.sent[0]
    assert email.subject == "Apple results are out: EPS 1.70 vs 1.80 expected (miss)"
    assert "No analysis available this time." in email.body


def test_reports_from_other_days_are_not_watched(
        client: TestClient, market: FakeMarket, outbox: Outbox, clock: FakeClock) -> None:
    holding_apple(client, market, reported="1.70")

    assert watch(client, clock, datetime(2025, 6, 3, 22, 20)) == []  # the day before


def test_the_watcher_runs_only_when_a_report_is_due(
        client: TestClient, market: FakeMarket, clock: FakeClock, watcher: list[bool]) -> None:
    holding_apple(client, market)

    clock.now = datetime(2025, 6, 2, 22, 30)  # Monday: next report Wednesday
    client.post("/jobs/earnings-preview")
    clock.now = datetime(2025, 6, 3, 22, 30)  # Tuesday: Wednesday's report is next
    client.post("/jobs/earnings-preview")
    clock.now = datetime(2025, 6, 4, 22, 30)  # Wednesday: report today, still unreported
    client.post("/jobs/earnings-preview")
    market.releases[APPLE] = Release(datetime(2025, 6, 4, 20, 6), "SEC 8-K", "u", "text")
    watch(client, clock, datetime(2025, 6, 4, 22, 40))
    clock.now = datetime(2025, 6, 5, 22, 30)  # Thursday: nothing due any more
    client.post("/jobs/earnings-preview")

    # On Wednesday the watcher switched itself off once the report was covered.
    assert watcher == [False, True, True, False, False]


def test_a_report_day_after_today_is_not_enough_to_switch_on_too_early(
        client: TestClient, market: FakeMarket, clock: FakeClock, watcher: list[bool]) -> None:
    holding_apple(client, market)
    clock.now = datetime(2025, 5, 30, 22, 30)  # Friday: next trading day Monday, report Wed
    client.post("/jobs/earnings-preview")
    assert watcher == [False]
