"""Market events beyond your own stocks: central-bank decisions, US data releases and the
reports of bellwether companies, each with how your themes moved on past events like it.

History, not a forecast: the app measures how large the moves on past days of the same kind
were. It does not guess the outcome of an event or the direction of the move.

Sources, all free: the Fed's meeting calendar page, the ECB's meeting calendar page, and the
FRED API (St. Louis Fed) for the release dates of US data. FRED needs a free API key.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from functools import cache
from itertools import pairwise
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import requests
import sqlalchemy as sa
import yaml
from sqlalchemy.dialects.postgresql import insert

from investing_agent.book import Book
from investing_agent.events import PAST_DAYS, session
from investing_agent.market import EarningsEvent, MarketData
from investing_agent.store import macro_events

log = logging.getLogger(__name__)

NEW_YORK, BERLIN, UTC = ZoneInfo("America/New_York"), ZoneInfo("Europe/Berlin"), ZoneInfo("UTC")
CONFIG_FILE = Path(__file__).with_name("market_events.yaml")
HISTORY_YEARS = 6  # how far back event dates are fetched and moves are measured
NORMAL_DAYS = 365  # the "normal day" move averages the last year of trading days
MIN_COVERED = Decimal("0.5")  # a basket's move counts when half its value has a price that day
TIMEOUT = 30
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; personal-portfolio-calendar)"}
FED_CALENDAR = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
ECB_CALENDAR = "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"
FRED_DATES = "https://api.stlouisfed.org/fred/release/dates"
PLACEHOLDER = "REPLACE_ME"  # the value the key parameter holds until the real key is pasted


@dataclass(frozen=True)
class Kind:
    label: str
    zone: ZoneInfo
    at: time  # local release time in `zone`
    about: str
    group: str  # central_bank or us_data
    fred_release: int | None = None


KINDS: dict[str, Kind] = {
    "fomc": Kind("Fed rate decision", NEW_YORK, time(14, 0),
                 "US interest rates and the Fed's outlook. Rate changes hit long-duration "
                 "growth stocks most.", "central_bank"),
    "ecb": Kind("ECB rate decision", BERLIN, time(14, 15),
                "Euro-area interest rates. Also moves the euro against the dollar, and so the "
                "euro value of your US stocks.", "central_bank"),
    "cpi": Kind("US inflation (CPI)", NEW_YORK, time(8, 30),
                "Consumer prices. A high number makes Fed rate hikes more likely.", "us_data", 10),
    "pce": Kind("US PCE inflation", NEW_YORK, time(8, 30),
                "The Fed's preferred inflation measure, with consumer spending.", "us_data", 54),
    "jobs": Kind("US jobs report", NEW_YORK, time(8, 30),
                 "Payrolls, unemployment and wages: the labour side of the Fed's mandate.",
                 "us_data", 50),
    "gdp": Kind("US GDP", NEW_YORK, time(8, 30), "Growth of the US economy.", "us_data", 53),
}


def berlin_time(kind: Kind, day: date) -> str:
    """The release time in Berlin on that day (US and EU daylight saving start on
    different dates)."""
    return datetime.combine(day, kind.at, tzinfo=kind.zone).astimezone(BERLIN).strftime("%H:%M")


@dataclass(frozen=True)
class Bellwether:
    ticker: str
    isin: str
    name: str
    why: str


@dataclass(frozen=True)
class Config:
    bellwethers: tuple[Bellwether, ...]
    history_events: int


@cache
def config() -> Config:
    data = yaml.safe_load(CONFIG_FILE.read_text())
    return Config(tuple(Bellwether(ticker, b["isin"], b["name"], b["why"])
                        for ticker, b in data["bellwethers"].items()),
                  int(data["history_events"]))


# --- Sources ------------------------------------------------------------------------------

MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def fomc_decisions(html: str) -> list[date]:
    """Decision days (the last day of each meeting) from the Fed's calendar page. Notation
    votes are not meetings and are left out."""
    found: set[date] = set()
    for block in re.split(r'<h4><a id="\d+">', html)[1:]:
        heading = re.match(r"(\d{4}) FOMC Meetings", block)
        if heading is None:
            continue
        year = int(heading.group(1))
        for month, days in re.findall(r'fomc-meeting__month[^>]*><strong>([^<]+)</strong>'
                                      r'.*?fomc-meeting__date[^>]*>([^<]+)<', block, re.DOTALL):
            numbers = re.findall(r"\d+", days)
            name = month.split("/")[-1].strip()[:3].lower()  # "Apr/May" → may: the last day
            if "notation" in days.lower() or not numbers or name not in MONTHS:
                continue
            found.add(date(year, MONTHS[name], int(numbers[-1])))
    return sorted(found)


def ecb_decisions(html: str) -> list[date]:
    """Decision days from the ECB's meeting calendar: the monetary policy meeting followed
    by a press conference. The page lists only meetings ahead."""
    found: set[date] = set()
    for day, text in re.findall(r"<dt>\s*(\d{2}/\d{2}/\d{4})\s*</dt>\s*<dd>(.*?)</dd>",
                                html, re.DOTALL):
        words = text.lower()
        if ("monetary policy meeting" in words and "non-monetary" not in words
                and "press conference" in words):
            dd, mm, yyyy = day.split("/")
            found.add(date(int(yyyy), int(mm), int(dd)))
    return sorted(found)


class MissingKey(Exception):
    """The FRED API key is not set (yet)."""


class Source(Protocol):
    def dates(self, kind: str, since: date) -> list[date]:
        """Past and announced days of one kind of event from `since`; raises on failure."""
        ...


class LiveSource:
    """The Fed and ECB pages and the FRED API. `fred_key` is read when first needed."""

    def __init__(self, fred_key: Callable[[], str | None]) -> None:
        self._fred_key = fred_key
        self._key: str | None = None

    def _get(self, url: str, **params: Any) -> requests.Response:
        response = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
        response.raise_for_status()
        return response

    def dates(self, kind: str, since: date) -> list[date]:
        if kind == "fomc":
            return [d for d in fomc_decisions(self._get(FED_CALENDAR).text) if d >= since]
        if kind == "ecb":
            return [d for d in ecb_decisions(self._get(ECB_CALENDAR).text) if d >= since]
        release = KINDS[kind].fred_release
        if release is None:
            raise ValueError(f"no source for {kind}")
        if self._key is None:
            self._key = self._fred_key()
        if not self._key or self._key == PLACEHOLDER:
            raise MissingKey("the FRED API key is not set")
        found = self._get(FRED_DATES, release_id=release, api_key=self._key, file_type="json",
                          realtime_start=since.isoformat(), realtime_end="9999-12-31",
                          include_release_dates_with_no_data="true", limit=10000).json()
        return sorted({date.fromisoformat(r["date"]) for r in found["release_dates"]})


def refresh(engine: sa.Engine, source: Source, today: date) -> dict[str, Any]:
    """Store each kind's dates. Announced dates are replaced (a release can move); past
    dates stay, so the ECB's history, which its page does not show, builds up over time.
    A source that fails keeps what is stored; the others still update."""
    since = today.replace(year=today.year - HISTORY_YEARS)
    stored: dict[str, int] = {}
    failed: dict[str, str] = {}
    for kind in KINDS:
        try:
            found = source.dates(kind, since)
        except Exception as error:  # noqa: BLE001 - one source must not stop the others
            log.warning("Event dates for %s failed: %s", kind, error)
            failed[kind] = str(error)[:200]
            continue
        with engine.begin() as db:
            db.execute(sa.delete(macro_events).where(macro_events.c.kind == kind,
                                                     macro_events.c.day >= today))
            if found:
                db.execute(insert(macro_events).values([{"kind": kind, "day": d} for d in found])
                           .on_conflict_do_nothing())
        stored[kind] = sum(1 for d in found if d >= today)
    return {"announced": stored, "failed": failed}


def stored(engine: sa.Engine) -> dict[str, list[date]]:
    with engine.connect() as db:
        rows = db.execute(sa.select(macro_events.c.kind, macro_events.c.day)
                          .order_by(macro_events.c.day)).all()
    found: dict[str, list[date]] = {}
    for kind, day in rows:
        found.setdefault(kind, []).append(day)
    return found


# --- How your themes moved ----------------------------------------------------------------

@dataclass(frozen=True)
class Basket:
    """Your holdings in one theme (or all of them), as (ISIN, EUR value) pairs."""
    name: str
    members: tuple[tuple[str, Decimal], ...]

    @property
    def value(self) -> Decimal:
        return sum((v for _, v in self.members), Decimal(0))


PORTFOLIO = "portfolio"


def baskets(book: Book) -> list[Basket]:
    """The whole portfolio first, then one basket per theme. An ETF counts in a theme with
    its look-through share, like the theme caps count it."""
    everything: list[tuple[str, Decimal]] = []
    themes: dict[str, list[tuple[str, Decimal]]] = {}
    for p in book.positions:
        if p.value is None or not p.value:
            continue
        if p.etf:
            isin = p.lines[0].isin
            everything.append((isin, p.value))
            for theme, weight in book.lookthrough.get(p.ticker, {}).items():
                themes.setdefault(theme, []).append((isin, p.value * weight))
            continue
        lines = [(line.isin, line.shares * line.price) for line in p.lines
                 if line.price is not None and line.shares]
        everything += lines
        if (profile := book.profiles.get(p.ticker)) is not None:
            themes.setdefault(profile.theme, []).extend(lines)
    found = [Basket(PORTFOLIO, tuple(everything))] if everything else []
    return found + [Basket(t, tuple(m)) for t, m in sorted(themes.items()) if m]


class Moves:
    """Daily moves per ISIN from stored closes, each read once."""

    def __init__(self, market: MarketData, today: date) -> None:
        self.market, self.today = market, today
        self._returns: dict[str, dict[date, Decimal]] = {}
        self._normal: dict[str, Decimal | None] = {}

    def returns(self, isin: str) -> dict[date, Decimal]:
        if isin not in self._returns:
            closes = self.market.daily_closes(
                isin, self.today.replace(year=self.today.year - HISTORY_YEARS), self.today)
            days = sorted(closes)
            self._returns[isin] = {d: closes[d] / closes[p] - 1
                                   for p, d in pairwise(days) if closes[p]}
        return self._returns[isin]

    def basket(self, basket: Basket, day: date) -> Decimal | None:
        """The value-weighted move of the basket on that day, in %."""
        weighted = covered = Decimal(0)
        for isin, value in basket.members:
            if (move := self.returns(isin).get(day)) is not None:
                weighted += value * move
                covered += value
        total = basket.value
        if not total or covered < total * MIN_COVERED:
            return None
        return weighted / covered * 100

    def normal(self, basket: Basket) -> Decimal | None:
        """The average size of the basket's move on any day of the last year, in %."""
        if basket.name not in self._normal:
            start = self.today - timedelta(days=NORMAL_DAYS)
            days = sorted({d for isin, _ in basket.members for d in self.returns(isin)
                           if start <= d <= self.today})
            sizes = [abs(m) for d in days if (m := self.basket(basket, d)) is not None]
            self._normal[basket.name] = sum(sizes, Decimal(0)) / len(sizes) if sizes else None
        return self._normal[basket.name]


def impact(moves: Moves, found: list[Basket], earlier: Iterable[date], count: int,
           actual: date | None = None) -> list[dict[str, Any]]:
    """Per basket: the average size of its move on the last `count` of the `earlier` days,
    against a normal day, and what that is in euros. With `actual`, also the move on that
    day (a past event). The portfolio comes first, then the themes with the most at stake."""
    days = sorted(set(earlier))
    rows = []
    for b in found:
        sizes: list[Decimal] = []
        for d in reversed(days):  # newest first: only the last `count` with data are needed
            if len(sizes) == count:
                break
            if (m := moves.basket(b, d)) is not None:
                sizes.append(abs(m))
        typical = sum(sizes, Decimal(0)) / len(sizes) if sizes else None
        rows.append({"theme": b.name, "value": _str(b.value), "typical_pct": _str(typical),
                     "of": len(sizes), "normal_pct": _str(moves.normal(b)),
                     "swing_eur": _str(b.value * typical / 100) if typical is not None else None,
                     "move_pct": _str(moves.basket(b, actual)) if actual is not None else None})
    head, rest = rows[:1], rows[1:]
    rest.sort(key=lambda r: (r["swing_eur"] is None, -Decimal(r["swing_eur"] or 0)))
    return head + rest


def reaction_day(event: EarningsEvent) -> date:
    """The first session that can react to a report: the next weekday after one after the
    US close, otherwise the report day."""
    day = event.when.replace(tzinfo=UTC).astimezone(NEW_YORK).date()
    if session(event.when) == "after_close":
        day += timedelta(days=1)
        while day.weekday() >= 5:
            day += timedelta(days=1)
    return day


def rows(market: MarketData, book: Book, dates: Mapping[str, list[date]], today: date,
         days: int) -> list[dict[str, Any]]:
    """Every central-bank decision, US data release and bellwether report from PAST_DAYS
    ago to `days` ahead, each with the moves of your portfolio and themes."""
    settings = config()
    found = baskets(book)
    moves = Moves(market, today)
    start, end = today - timedelta(days=PAST_DAYS), today + timedelta(days=days)
    result: list[dict[str, Any]] = []
    common = {"held": True, "role": None, "weight_pct": None, "value": None}
    for key, kind in KINDS.items():
        known = dates.get(key, [])
        for day in known:
            if not start <= day <= end:
                continue
            result.append({**common, "date": day.isoformat(), "kind": kind.group, "key": key,
                           "name": kind.label, "berlin_time": berlin_time(kind, day),
                           "about": kind.about,
                           "themes": impact(moves, found, (d for d in known if d < day),
                                            settings.history_events,
                                            actual=day if day < today else None)})
    for bw in settings.bellwethers:
        reports = market.earnings_events(bw.isin)
        for event in reports:
            day = event.when.replace(tzinfo=UTC).astimezone(NEW_YORK).date()
            if not start <= day <= end:
                continue
            reacts = reaction_day(event)
            timed = session(event.when)
            result.append({**common, "date": day.isoformat(), "kind": "bellwether",
                           "key": bw.ticker, "name": bw.name, "session": timed,
                           "berlin_time": event.when.replace(tzinfo=UTC).astimezone(BERLIN)
                           .strftime("%H:%M") if timed else None,
                           "eps_estimate": _str(event.eps_estimate), "about": bw.why,
                           "themes": impact(moves, found,
                                            (reaction_day(e) for e in reports if e.when < event.when),
                                            settings.history_events,
                                            actual=reacts if reacts < today else None)})
    return result


def merge(calendar: list[dict[str, Any]], market_rows: list[dict[str, Any]]
          ) -> list[dict[str, Any]]:
    """Add the market rows to the calendar. A bellwether you hold or watch already has its
    earnings row: that row gets the themes instead of a second row."""
    isins = {bw.ticker: bw.isin for bw in config().bellwethers}
    by_report = {(r["date"], r["key"]): r for r in calendar if r["kind"] == "earnings"}
    extra = []
    for row in market_rows:
        mine = row["kind"] == "bellwether" and (
            by_report.get((row["date"], row["key"])) or by_report.get(
                (row["date"], isins.get(row["key"]))))
        if mine:
            mine["themes"], mine["about"] = row["themes"], row["about"]
        else:
            extra.append(row)
    return sorted(calendar + extra, key=lambda r: (r["date"], _order(r)))  # stable


def _order(row: dict[str, Any]) -> int:
    """Market events before your own, which come before the watchlist's."""
    return 0 if row["kind"] in ("shock", "central_bank", "us_data", "bellwether") else (
        1 if row["held"] else 2)


def _str(value: Decimal | None) -> str | None:
    return None if value is None else str(round(value, 2))
