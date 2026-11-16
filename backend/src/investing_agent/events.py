"""The event calendar: earnings reports and dividends for holdings and the watchlist, with
what each one means for you: how much of the portfolio is at stake and how far the stock
has typically moved on its report day."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from investing_agent.book import Book
from investing_agent.market import EarningsEvent, MarketData, close_on_or_before

NEW_YORK, BERLIN, UTC = ZoneInfo("America/New_York"), ZoneInfo("Europe/Berlin"), ZoneInfo("UTC")
PAST_DAYS = 14  # recent reports stay on the calendar with their result
TYPICAL_OF = 8  # report-day moves averaged into the typical move


@dataclass(frozen=True)
class Instrument:
    """Something on the calendar: a held position (by ticker) or a watched stock."""
    key: str  # ticker for holdings, ISIN for the watchlist
    name: str
    isins: tuple[str, ...]
    held: bool
    value: Decimal | None = None
    weight_pct: Decimal | None = None
    role: str | None = None


def session(when: datetime) -> str | None:
    """When a report lands relative to the US session; None when Yahoo gives no time."""
    local = when.replace(tzinfo=UTC).astimezone(NEW_YORK)
    if (local.hour, local.minute) == (0, 0):
        return None
    if (local.hour, local.minute) < (9, 30):
        return "before_open"
    return "after_close" if local.hour >= 16 else "during"


def report_move(event: EarningsEvent, closes: dict[date, Decimal]) -> Decimal | None:
    """The close-to-close move on the first session that could react to the report, in %."""
    day = event.when.replace(tzinfo=UTC).astimezone(NEW_YORK).date()
    if session(event.when) == "after_close":
        later = sorted(d for d in closes if d > day)
        if not later:
            return None
        day = later[0]
    after = closes.get(day)
    before = close_on_or_before(closes, day - timedelta(days=1))
    if after is None or not before:
        return None
    return (after / before - 1) * 100


def typical_move(events: list[EarningsEvent], closes: dict[date, Decimal],
                 today: date) -> tuple[Decimal | None, int]:
    """The average absolute report-day move of the last reports, and how many it averages."""
    moves = [abs(m) for e in events if e.when.date() < today
             and (m := report_move(e, closes)) is not None][-TYPICAL_OF:]
    return (sum(moves, Decimal(0)) / len(moves), len(moves)) if moves else (None, 0)


def instruments(book: Book, watched: dict[str, str]) -> list[Instrument]:
    """Held positions (ETFs included, for dividends) and watched stocks not already held."""
    values = {p.ticker: p.value for p in book.positions}
    total = sum((v for v in values.values() if v is not None), Decimal(0))
    found = [Instrument(p.ticker, p.name, tuple(line.isin for line in p.lines), True,
                        p.value, p.value / total * 100 if p.value is not None and total else None,
                        book.role(p.ticker))
             for p in book.positions]
    held = {isin for i in found for isin in i.isins}
    return found + [Instrument(isin, name, (isin,), False)
                    for isin, name in sorted(watched.items(), key=lambda kv: kv[1].lower())
                    if isin not in held]


def calendar(market: MarketData, items: Iterable[Instrument], today: date,
             days: int = 90) -> list[dict[str, Any]]:
    """Every earnings report and dividend from PAST_DAYS ago to `days` ahead, by date."""
    start, end = today - timedelta(days=PAST_DAYS), today + timedelta(days=days)
    rows: list[dict[str, Any]] = []
    for item in items:
        common = {"key": item.key, "name": item.name, "held": item.held, "role": item.role,
                  "weight_pct": _str(item.weight_pct), "value": _str(item.value)}
        # A position held through several listings (a share and a receipt) reports once:
        # use the first listing that knows its reports.
        isin = next((i for i in item.isins if market.earnings_events(i)), None)
        if isin is not None:
            events = market.earnings_events(isin)
            closes = market.daily_closes(isin, today - timedelta(days=4 * 365), today)
            typical, count = typical_move(events, closes, today)
            for e in events:
                day = e.when.replace(tzinfo=UTC).astimezone(NEW_YORK).date()
                if not start <= day <= end:
                    continue
                past = e.eps_reported is not None
                surprise = ((e.eps_reported - e.eps_estimate) / abs(e.eps_estimate) * 100
                            if past and e.eps_estimate and e.eps_reported is not None else None)
                timed = session(e.when)
                rows.append({**common, "date": day.isoformat(), "kind": "earnings",
                             "session": timed,
                             "berlin_time": e.when.replace(tzinfo=UTC).astimezone(BERLIN)
                             .strftime("%H:%M") if timed else None,
                             "eps_estimate": _str(e.eps_estimate),
                             "eps_reported": _str(e.eps_reported),
                             "surprise_pct": _str(surprise),
                             "move_pct": _str(report_move(e, closes)) if past else None,
                             "typical_move_pct": _str(typical), "typical_of": count,
                             "swing_eur": _str(item.value * typical / 100)
                             if item.value is not None and typical is not None else None})
        dividends = {d.ex_date: d for i in item.isins for d in market.dividends(i)}
        for d in dividends.values():
            for kind, on in (("ex_dividend", d.ex_date), ("dividend_paid", d.pay_date)):
                if on is not None and start <= on <= end:
                    rows.append({**common, "date": on.isoformat(), "kind": kind,
                                 "amount": _str(d.amount), "currency": d.currency})
    return sorted(rows, key=lambda r: (r["date"], not r["held"], r["kind"], r["name"].lower()))


def _str(value: Decimal | None) -> str | None:
    return None if value is None else str(round(value, 2))
