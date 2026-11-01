"""Pre-earnings emails (Phase 3b): each evening, the reports due in the next two trading days
for holdings and watchlist stocks, in one email, each report announced once."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from investing_agent.market import EarningsEvent, close_on_or_before

BERLIN = ZoneInfo("Europe/Berlin")
AHEAD = 2  # trading days
TYPICAL_OF = 8  # past reports averaged for the typical move


def next_trading_days(today: date, count: int = AHEAD) -> list[date]:
    days: list[date] = []
    day = today
    while len(days) < count:
        day += timedelta(days=1)
        if day.weekday() < 5:
            days.append(day)
    return days


def local(event: EarningsEvent) -> datetime:
    return event.when.replace(tzinfo=UTC).astimezone(BERLIN)


def short_date(day: date) -> str:
    return f"{day:%a} {day.day} {day:%b}"


def session(moment: datetime) -> str:
    minutes = moment.hour * 60 + moment.minute
    if minutes < 15 * 60 + 30:
        return "before the US open"
    if minutes >= 22 * 60:
        return "after the US close"
    return "during US trading hours"


def last_quarter(events: list[EarningsEvent], before: datetime) -> str | None:
    reported = [e for e in events if e.when < before and e.eps_reported is not None]
    if not reported:
        return None
    e = reported[-1]
    if e.eps_estimate is None:
        return f"EPS {e.eps_reported}"
    verdict = ("beat" if e.eps_reported > e.eps_estimate  # type: ignore[operator]
               else "miss" if e.eps_reported < e.eps_estimate  # type: ignore[operator]
               else "in line")
    return f"EPS {e.eps_reported} vs {e.eps_estimate} expected ({verdict})"


def typical_move(closes: dict[date, Decimal], events: list[EarningsEvent],
                 before: datetime) -> Decimal | None:
    """Average size of the move from the close before a report to the close after it."""
    moves = []
    for e in [e for e in events if e.when < before][-TYPICAL_OF:]:
        day = e.when.date()
        start = close_on_or_before(closes, day - timedelta(days=1))
        end = close_on_or_before(closes, day + timedelta(days=1))
        if start and end:
            moves.append(abs(end / start - 1) * 100)
    return sum(moves, Decimal(0)) / len(moves) if moves else None


@dataclass(frozen=True)
class Due:
    isin: str
    name: str
    event: EarningsEvent

    @property
    def day(self) -> date:
        return local(self.event).date()


def subject(due: list[Due]) -> str:
    if len(due) == 1:
        return f"Earnings ahead: {due[0].name} ({short_date(due[0].day)})"
    return (f"Earnings ahead: {len(due)} reports "
            f"({short_date(due[0].day)} – {short_date(due[-1].day)})")
