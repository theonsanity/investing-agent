"""The event calendar: earnings and dividends of holdings and the watchlist, with your stake."""

from datetime import date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from investing_agent.market import DividendEvent, EarningsEvent

from .conftest import FakeClock, FakeMarket, Outbox
from .test_rules_api import MICRON, NVIDIA, WORLD, portfolio  # noqa: F401 - the fixture

APPLE = "US0378331005"


# Report-day closes, there from the first fetch: NVIDIA +10% and −5% the day after its
# reports, Micron +4% on its report day.
HISTORY = {NVIDIA: {"2026-05-28": "100", "2026-05-29": "95", "2026-08-27": "100",
                    "2026-08-28": "110", "2026-11-18": "90"},
           MICRON: {"2026-09-30": "100", "2026-10-01": "104", "2026-11-18": "110"},
           WORLD: {"2026-11-18": "100"}}


class HistoryMarket(FakeMarket):
    def set_closes(self, isin: str, closes: dict[str, str]) -> None:
        super().set_closes(isin, {**HISTORY.get(isin, {}), **closes})


@pytest.fixture
def market() -> FakeMarket:
    return HistoryMarket()


def report(when: str, estimate: str | None = None, reported: str | None = None) -> EarningsEvent:
    return EarningsEvent(datetime.fromisoformat(when), Decimal(estimate) if estimate else None,
                         Decimal(reported) if reported else None)


def nvidia_reports(market: FakeMarket) -> None:
    """Two beats (+10%, +20%) with moves of −5% and +10%, and one report on 19 November."""
    market.events[NVIDIA] = [report("2026-05-28T20:20:00", "1.0", "1.1"),
                             report("2026-08-27T20:20:00", "1.0", "1.2"),
                             report("2026-11-19T21:20:00", "1.3")]


def test_the_calendar_shows_reports_and_dividends_with_what_is_at_stake(
        portfolio: TestClient, market: FakeMarket) -> None:  # noqa: F811
    # NVIDIA reports after the US close: +10% and −5% the next day, so 7.5% is typical.
    nvidia_reports(market)
    # Micron reported before the open 8 days ago, beating the estimate by 20%.
    market.events[MICRON] = [report("2026-10-01T12:00:00", "1.0", "1.2")]
    market.dividend_events[MICRON] = [DividendEvent(date(2026, 10, 20), date(2026, 11, 5),
                                                    Decimal("0.12"), "USD")]
    market.events[APPLE] = [report("2026-10-29T20:30:00", "1.7")]
    portfolio.put(f"/watchlist/{APPLE}")
    portfolio.post("/jobs/refresh-market")
    portfolio.post("/jobs/refresh-calendar")

    found = portfolio.get("/calendar?days=90").json()["events"]

    assert [(e["date"], e["kind"], e["key"]) for e in found] == [
        ("2026-10-01", "earnings", "MU"),
        ("2026-10-20", "ex_dividend", "MU"),
        ("2026-10-29", "earnings", APPLE),
        ("2026-11-05", "dividend_paid", "MU"),
        ("2026-11-19", "earnings", "NVDA"),
    ]
    mu, nvda, apple = found[0], found[4], found[2]
    assert (mu["session"], mu["surprise_pct"], mu["move_pct"]) == ("before_open", "20.00", "4.00")
    # 16:20 New York in November is 22:20 Berlin; €900 held × 7.5% typical move.
    assert (nvda["session"], nvda["berlin_time"]) == ("after_close", "22:20")
    assert (nvda["typical_move_pct"], nvda["typical_of"], nvda["swing_eur"]) == ("7.50", 2, "67.50")
    assert (nvda["held"], nvda["weight_pct"]) == (True, "9.00")
    assert (apple["held"], apple["swing_eur"]) == (False, None)
    assert found[1]["amount"] == "0.12" and found[1]["currency"] == "USD"
    # What you get for the shares you hold now, before tax.
    shares = Decimal(found[1]["shares"])
    assert shares > 0 and Decimal(found[1]["total"]) == round(Decimal("0.12") * shares, 2)


def test_each_report_shows_the_last_three_results_and_how_often_the_estimate_was_met(
        portfolio: TestClient, market: FakeMarket) -> None:  # noqa: F811
    nvidia_reports(market)
    portfolio.post("/jobs/refresh-market")

    nvda = next(e for e in portfolio.get("/calendar?days=90").json()["events"] if e["key"] == "NVDA")

    assert nvda["track"] == {"beats": 2, "of": 2, "last": [
        {"date": "2026-08-27", "result": "beat", "surprise_pct": "20.00", "move_pct": "10.00"},
        {"date": "2026-05-28", "result": "beat", "surprise_pct": "10.00", "move_pct": "-5.00"}],
        # The stock's average move when it met or beat (+10% and −5%), and when it missed.
        "if_beat": {"move_pct": "2.50", "of": 2}, "if_miss": None}


def test_the_evening_before_a_report_you_get_an_email(
        portfolio: TestClient, market: FakeMarket, clock: FakeClock,
        outbox: Outbox) -> None:  # noqa: F811
    nvidia_reports(market)
    market.events[MICRON] = [report("2026-11-25T12:00:00", "1.0")]  # not tomorrow
    portfolio.post("/jobs/refresh-market")
    clock.now = datetime(2026, 11, 17, 18, 0)
    assert portfolio.post("/jobs/briefing").json() == {"reminded": [], "market": [], "shocks": [],
                                                  "storylines": []}
    assert outbox.sent == []

    clock.now = datetime(2026, 11, 18, 18, 0)
    assert portfolio.post("/jobs/briefing").json() == {"reminded": ["NVDA"], "market": [], "shocks": [],
                                                  "storylines": []}

    sent = outbox.sent[0]
    assert (sent.subject, sent.screen) == ("Earnings tomorrow: NVDA", "calendar")
    assert sent.body.splitlines()[:5] == [
        "NVDA NVIDIA: after the US close (22:20 Berlin)",
        "  EPS expected: 1.30",
        "  Last 2 reports, newest first: beat +20.0% (stock +10.0%), beat +10.0% (stock −5.0%)",
        "  Met or beat the estimate 2 of the last 2 times",
        "  Typically moves ±7.5% on the day ≈ ±€68 for your 9.0% position",
    ]


def test_a_past_report_shows_what_the_stock_did_since_and_what_it_did_to_you(
        portfolio: TestClient, market: FakeMarket) -> None:  # noqa: F811
    # Micron reported before the open: 100 the close before, 110 now.
    market.events[MICRON] = [report("2026-10-01T12:00:00", "1.0", "1.2")]
    portfolio.post("/jobs/refresh-market")

    mu = next(e for e in portfolio.get("/calendar?days=90").json()["events"] if e["key"] == "MU")

    assert (mu["result"], mu["move_pct"], mu["since_pct"]) == ("beat", "4.00", "10.00")
    value = Decimal(mu["value"])
    assert Decimal(mu["since_eur"]) == round(value - value / Decimal("1.1"), 2)
    # On the report day: +4% of what the position was worth before it.
    assert Decimal(mu["day_eur"]) == round(value / Decimal("1.1") * Decimal("0.04"), 2)
