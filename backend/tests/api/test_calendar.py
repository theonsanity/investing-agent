"""The event calendar: earnings and dividends of holdings and the watchlist, with your stake."""

from datetime import date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from investing_agent.market import DividendEvent, EarningsEvent

from .conftest import FakeMarket
from .test_rules_api import MICRON, NVIDIA, portfolio  # noqa: F401 - the fixture

APPLE = "US0378331005"


# Report-day closes, there from the first fetch: NVIDIA +10% and −5% the day after its
# reports, Micron +4% on its report day.
HISTORY = {NVIDIA: {"2026-05-28": "100", "2026-05-29": "95", "2026-08-27": "100",
                    "2026-08-28": "110"},
           MICRON: {"2026-09-30": "100", "2026-10-01": "104"}}


class HistoryMarket(FakeMarket):
    def set_closes(self, isin: str, closes: dict[str, str]) -> None:
        super().set_closes(isin, {**HISTORY.get(isin, {}), **closes})


@pytest.fixture
def market() -> FakeMarket:
    return HistoryMarket()


def report(when: str, estimate: str | None = None, reported: str | None = None) -> EarningsEvent:
    return EarningsEvent(datetime.fromisoformat(when), Decimal(estimate) if estimate else None,
                         Decimal(reported) if reported else None)


def test_the_calendar_shows_reports_and_dividends_with_what_is_at_stake(
        portfolio: TestClient, market: FakeMarket) -> None:  # noqa: F811
    # NVIDIA reports after the US close: +10% and −5% the next day, so 7.5% is typical.
    market.events[NVIDIA] = [report("2026-05-28T20:20:00", "1.0", "1.1"),
                             report("2026-08-27T20:20:00", "1.0", "1.2"),
                             report("2026-11-19T21:20:00", "1.3")]
    # Micron reported before the open 8 days ago, beating the estimate by 20%.
    market.events[MICRON] = [report("2026-10-01T12:00:00", "1.0", "1.2")]
    market.dividend_events[MICRON] = [DividendEvent(date(2026, 10, 20), date(2026, 11, 5),
                                                    Decimal("0.12"), "USD")]
    market.events[APPLE] = [report("2026-10-29T20:30:00", "1.7")]
    portfolio.put(f"/watchlist/{APPLE}")
    portfolio.post("/jobs/refresh-market")
    portfolio.post("/jobs/refresh-calendar")

    found = portfolio.get("/calendar").json()["events"]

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
