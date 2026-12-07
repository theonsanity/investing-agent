"""Market events on the calendar and in the 19:00 briefing: central-bank decisions, US data
releases and bellwether reports, with how your portfolio and themes moved on past ones."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from investing_agent.macro import ecb_decisions, ecb_rates, fomc_decisions
from investing_agent.market import EarningsEvent

from .conftest import FakeClock, FakeEventDates, FakeMarket, Outbox
from .test_rules_api import MICRON, NVIDIA, WORLD, portfolio  # noqa: F401 - the fixture

TSMC = "US8740391003"

# Two past CPI days. On 15 July NVIDIA +4% and Micron +2%: ai_infra (€900 + €1,100)
# +2.9%, the portfolio (with the flat €8,000 ETF) +0.58%. On 12 August −1% and −3%:
# ai_infra −2.1%, portfolio −0.42%. Typical: ai_infra 2.5%, portfolio 0.5%, €50 each.
# On 16 July TSMC reported before the open and both stocks rose 5%.
HISTORY = {NVIDIA: {"2026-07-14": "100", "2026-07-15": "104", "2026-07-16": "109.2",
                    "2026-08-11": "100", "2026-08-12": "99"},
           MICRON: {"2026-07-14": "100", "2026-07-15": "102", "2026-07-16": "107.1",
                    "2026-08-11": "100", "2026-08-12": "97"},
           WORLD: {"2026-07-14": "100", "2026-07-15": "100", "2026-07-16": "100",
                   "2026-08-11": "100", "2026-08-12": "100"}}
CPI = [date(2026, 7, 15), date(2026, 8, 12), date(2026, 10, 14)]


class HistoryMarket(FakeMarket):
    def set_closes(self, isin: str, closes: dict[str, str]) -> None:
        super().set_closes(isin, {**HISTORY.get(isin, {}), **closes})


@pytest.fixture
def market() -> FakeMarket:
    return HistoryMarket()


def report(when: str, estimate: str | None = None) -> EarningsEvent:
    return EarningsEvent(datetime.fromisoformat(when), Decimal(estimate) if estimate else None,
                         None)


def theme(row: dict[str, Any], name: str) -> dict[str, Any]:
    return next(t for t in row["themes"] if t["theme"] == name)


FOMC_PAGE = """
<div class="panel-heading"><h4><a id="1">2026 FOMC Meetings</a></h4></div>
<div class="fomc-meeting__month col-xs-5"><strong>January</strong></div>
<div class="fomc-meeting__date col-xs-4">27-28</div>
<div class="fomc-meeting__month col-xs-5"><strong>Apr/May</strong></div>
<div class="fomc-meeting__date col-xs-4">30-1*</div>
<div class="fomc-meeting__month col-xs-5"><strong>August</strong></div>
<div class="fomc-meeting__date col-xs-4">22 (notation vote)</div>
<div class="panel-heading"><h4><a id="2">2027 FOMC Meetings</a></h4></div>
<div class="fomc-meeting__month col-xs-5"><strong>December</strong></div>
<div class="fomc-meeting__date col-xs-4">14-15</div>
"""

ECB_PAGE = """
<dl>
<dt> 16/12/2026 </dt><dd> Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 1)<br></dd>
<dt> 17/12/2026 </dt><dd> Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 2), followed by press conference<br></dd>
<dt> 17/12/2026 </dt><dd> Press conference following the Governing Council meeting of the ECB in Frankfurt<br></dd>
<dt> 24/02/2027 </dt><dd> Governing Council of the ECB: non-monetary policy meeting (virtual)<br></dd>
<dt> 04/02/2027 </dt><dd> Governing Council of the ECB: monetary policy meeting in Vienna (Day 2), followed by press conference<br></dd>
</dl>
"""


def test_decision_days_come_from_the_fed_and_ecb_pages() -> None:
    # The decision is on a meeting's last day; a notation vote is not a meeting.
    assert fomc_decisions(FOMC_PAGE) == [date(2026, 1, 28), date(2026, 5, 1),
                                         date(2027, 12, 15)]
    assert ecb_decisions(ECB_PAGE) == [date(2026, 12, 17), date(2027, 2, 4)]


def test_announced_dates_are_replaced_and_past_ones_kept(
        portfolio: TestClient, event_dates: FakeEventDates) -> None:  # noqa: F811
    event_dates.found = {"ecb": [date(2026, 9, 10), date(2026, 10, 29)], "cpi": CPI}
    assert portfolio.post("/jobs/refresh-macro").json() == {
        "announced": {"fomc": 0, "ecb": 1, "cpi": 1, "pce": 0, "jobs": 0, "gdp": 0},
        "failed": {}, "readings": {"ecb": 1, "cpi": 1}}

    # The ECB page drops past meetings and an announced one moves; CPI's source fails.
    event_dates.found["ecb"] = [date(2026, 10, 30)]
    event_dates.failing = {"cpi"}
    result = portfolio.post("/jobs/refresh-macro").json()
    assert result["failed"] == {"cpi": "cpi page unavailable"}

    found = {(e["key"], e["date"]) for e in portfolio.get("/calendar").json()["events"]
             if e["kind"] in ("central_bank", "us_data")}
    assert found == {("ecb", "2026-10-30"), ("cpi", "2026-10-14")}  # 10 Sep: older than 14 days
    assert ("ecb", "2026-10-29") not in found


def test_a_data_release_shows_how_your_portfolio_and_themes_moved_on_past_ones(
        portfolio: TestClient, event_dates: FakeEventDates) -> None:  # noqa: F811
    event_dates.found = {"cpi": CPI}
    portfolio.post("/jobs/refresh-market")
    portfolio.post("/jobs/refresh-macro")

    events = portfolio.get("/calendar").json()["events"]
    cpi = next(e for e in events if e["key"] == "cpi")

    assert (cpi["date"], cpi["kind"], cpi["name"], cpi["berlin_time"]) == (
        "2026-10-14", "us_data", "US inflation (CPI)", "14:30")
    assert cpi["themes"][0]["theme"] == "portfolio"
    assert {k: theme(cpi, "portfolio")[k] for k in ("typical_pct", "of", "swing_eur")} == {
        "typical_pct": "0.50", "of": 2, "swing_eur": "50.00"}
    assert {k: theme(cpi, "ai_infra")[k] for k in ("typical_pct", "of", "swing_eur", "value")} == {
        "typical_pct": "2.50", "of": 2, "swing_eur": "50.00", "value": "2000.00"}
    assert theme(cpi, "ai_infra")["normal_pct"] is not None


def test_a_bellwether_you_do_not_hold_shows_its_report_and_held_ones_get_the_themes(
        portfolio: TestClient, market: FakeMarket) -> None:  # noqa: F811
    market.events[TSMC] = [report("2026-07-16T10:00:00"), report("2026-10-15T10:00:00", "2.1")]
    market.events[NVIDIA] = [report("2026-10-14T20:20:00", "1.3")]
    portfolio.post("/jobs/refresh-market")

    events = portfolio.get("/calendar").json()["events"]
    tsmc = next(e for e in events if e["key"] == "TSM")
    assert (tsmc["kind"], tsmc["date"], tsmc["session"], tsmc["eps_estimate"]) == (
        "bellwether", "2026-10-15", "before_open", "2.10")
    assert "Foundry" in tsmc["about"]
    assert theme(tsmc, "ai_infra")["typical_pct"] == "5.00"

    # NVIDIA is held: its own earnings row carries the themes; no second row.
    nvda = [e for e in events if e["key"] in ("NVDA", NVIDIA)]
    assert [e["kind"] for e in nvda] == ["earnings"]
    assert "themes" in nvda[0] and "AI chips" in nvda[0]["about"]


def test_the_19_00_briefing_lists_tomorrows_market_events_and_your_reports(
        portfolio: TestClient,  # noqa: F811
        market: FakeMarket, event_dates: FakeEventDates, clock: FakeClock, outbox: Outbox) -> None:
    event_dates.found = {"cpi": CPI}
    market.events[NVIDIA] = [report("2026-10-14T20:20:00", "1.3")]
    portfolio.post("/jobs/refresh-market")
    portfolio.post("/jobs/refresh-macro")

    clock.now = datetime(2026, 10, 13, 19, 0)
    assert portfolio.post("/jobs/briefing").json() == {"reminded": ["NVDA"], "market": ["cpi"], "shocks": [],
                                                  "storylines": []}

    sent = outbox.sent[0]
    assert (sent.subject, sent.screen) == ("Tomorrow: US inflation (CPI), earnings NVDA",
                                           "calendar")
    lines = sent.body.splitlines()
    assert lines[:3] == ["MARKET EVENTS", "US inflation (CPI), 14:30 Berlin",
                         "  Consumer prices. A high number makes Fed rate hikes more likely."]
    assert lines[3].startswith(
        "  Your portfolio moved ±0.5% on the last 2 of these days (≈ ±€50), on a normal day ±")
    assert lines[4].startswith("  Themes: ai_infra ±2.5% (≈ ±€50, normal ±")
    assert "YOUR EARNINGS" in lines
    assert "NVDA NVIDIA: after the US close (22:20 Berlin)" in lines


def test_no_email_when_nothing_happens_tomorrow(
        portfolio: TestClient, clock: FakeClock, outbox: Outbox) -> None:  # noqa: F811
    clock.now = datetime(2026, 10, 13, 19, 0)
    assert portfolio.post("/jobs/briefing").json() == {"reminded": [], "market": [], "shocks": [],
                                                  "storylines": []}
    assert outbox.sent == []


ECB_RATES_PAGE = """
<table><tr><th>Date (with effect from)</th><th>Deposit facility</th></tr>
<tr> <td class="number"><strong>2026</strong></td> <td class="number">16 Sep.</td>
<td class="number">2.50</td> <td class="number">2.65</td> <td>-</td> <td>2.90</td> </tr>
<tr> <td class="number"><strong>2025</strong></td> <td class="number">11 Jun.</td>
<td class="number">2.00</td> <td class="number">2.15</td> <td>-</td> <td>2.40</td> </tr>
</table>
"""


def test_the_deposit_rate_comes_from_the_ecb_key_rates_table() -> None:
    assert ecb_rates(ECB_RATES_PAGE) == [(date(2025, 6, 11), Decimal("2.00")),
                                         (date(2026, 9, 16), Decimal("2.50"))]


def fed(low: str, high: str) -> dict[str, object]:
    return {"rate": high, "low": low, "label": "Fed funds target"}


def cpi_reading(value: str, previous: str, period: str) -> dict[str, object]:
    return {"period": period, "items": [{"label": "Inflation", "unit": "% y/y",
                                         "value": value, "previous": previous}]}


def test_each_event_shows_what_was_known_before_and_what_it_decided(
        portfolio: TestClient, event_dates: FakeEventDates, clock: FakeClock) -> None:  # noqa: F811
    clock.now = datetime(2026, 10, 9, 22, 30)
    event_dates.found = {"fomc": [date(2026, 10, 1), date(2026, 10, 28)],
                         "cpi": [date(2026, 10, 14)]}
    event_dates.readings = {("fomc", date(2026, 9, 1)): fed("4.00", "4.25"),
                            ("fomc", date(2026, 10, 2)): fed("3.75", "4.00"),
                            ("cpi", date(2026, 9, 11)): cpi_reading("3.1", "2.9", "2026-08-01")}
    assert portfolio.post("/jobs/refresh-macro").json()["readings"] == {"fomc": 2, "cpi": 1}

    events = {e["key"] + e["date"]: e for e in portfolio.get("/calendar").json()["events"]}
    # A past decision: the target before and the day after.
    assert events["fomc2026-10-01"]["reading"] == {"before": fed("4.00", "4.25"),
                                                   "after": fed("3.75", "4.00")}
    # Upcoming: what is known now, the rate and the latest inflation number.
    assert events["fomc2026-10-28"]["reading"] == {"before": fed("3.75", "4.00"), "after": None}
    assert events["cpi2026-10-14"]["reading"]["before"]["items"][0]["value"] == "3.1"

    # A complete past reading is not fetched again once the sources have it for sure.
    clock.now = datetime(2026, 10, 12, 22, 30)
    event_dates.readings = {}
    portfolio.post("/jobs/refresh-macro")
    events = {e["key"] + e["date"]: e for e in portfolio.get("/calendar").json()["events"]}
    assert events["fomc2026-10-01"]["reading"]["after"] == fed("3.75", "4.00")


def test_the_calendar_shows_the_next_30_days_unless_asked(
        portfolio: TestClient, event_dates: FakeEventDates, clock: FakeClock) -> None:  # noqa: F811
    clock.now = datetime(2026, 10, 9, 22, 30)
    event_dates.found = {"fomc": [date(2026, 10, 28), date(2026, 12, 9)]}
    portfolio.post("/jobs/refresh-macro")
    calendar = portfolio.get("/calendar").json()
    assert calendar["days"] == 30
    assert [e["date"] for e in calendar["events"] if e["key"] == "fomc"] == ["2026-10-28"]
    assert Decimal(calendar["portfolio_eur"]) > 0
