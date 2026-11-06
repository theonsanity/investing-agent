"""Earnings emails for holdings and watchlist stocks. Before (Phase 3b): each evening, the
reports due in the next two trading days, in one email, each report announced once. After
(Phase 3c): one email per report shortly after the results come out."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from investing_agent.market import EarningsEvent, Fundamentals, close_on_or_before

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


def too_early(start: str | None, now: datetime) -> bool:
    """A watcher tick before the moment its checks begin (naive UTC, ISO format, from the
    schedule's input): nothing to check yet, so the database is left asleep."""
    return start is not None and now < datetime.fromisoformat(start)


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


def eps_result(e: EarningsEvent) -> str | None:
    """"EPS 1.70 vs 1.80 expected (miss)", or None before the numbers are in."""
    if e.eps_reported is None:
        return None
    if e.eps_estimate is None:
        return f"EPS {e.eps_reported}"
    verdict = ("beat" if e.eps_reported > e.eps_estimate
               else "miss" if e.eps_reported < e.eps_estimate else "in line")
    return f"EPS {e.eps_reported} vs {e.eps_estimate} expected ({verdict})"


def last_quarter(events: list[EarningsEvent], before: datetime) -> str | None:
    reported = [e for e in events if e.when < before and e.eps_reported is not None]
    return eps_result(reported[-1]) if reported else None


def expectations(event: EarningsEvent, company: Fundamentals | None) -> list[str]:
    expect = [f"EPS {event.eps_estimate}"] if event.eps_estimate is not None else []
    if company and company.revenue_estimate_quarter:
        expect.append(f"revenue {company.revenue_estimate_quarter / 10**9:.1f} bn")
    return expect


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
