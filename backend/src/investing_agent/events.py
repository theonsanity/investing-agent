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
from investing_agent.mail import Email
from investing_agent.market import EarningsEvent, MarketData, close_on_or_before

NEW_YORK, BERLIN, UTC = ZoneInfo("America/New_York"), ZoneInfo("Europe/Berlin"), ZoneInfo("UTC")
PAST_DAYS = 14  # recent reports stay on the calendar with their result
TYPICAL_OF = 8  # report-day moves averaged into the typical move
TRACK_SHOWN = 3  # past reports listed next to each report
RATE_OF = 8  # past reports the beat rate counts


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
    shares: tuple[tuple[str, Decimal], ...] = ()  # (ISIN, shares) of each held listing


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


def move_since(event: EarningsEvent, closes: dict[date, Decimal], today: date) -> Decimal | None:
    """What the stock did from the close before the report to the latest close, in %."""
    day = event.when.replace(tzinfo=UTC).astimezone(NEW_YORK).date()
    if session(event.when) == "after_close":
        day += timedelta(days=1)
    before = close_on_or_before(closes, day - timedelta(days=1))
    now = close_on_or_before(closes, today)
    if not before or now is None or day > today:
        return None
    return (now / before - 1) * 100


def typical_move(events: list[EarningsEvent], closes: dict[date, Decimal],
                 today: date) -> tuple[Decimal | None, int]:
    """The average absolute report-day move of the last reports, and how many it averages."""
    moves = [abs(m) for e in events if e.when.date() < today
             and (m := report_move(e, closes)) is not None][-TYPICAL_OF:]
    return (sum(moves, Decimal(0)) / len(moves), len(moves)) if moves else (None, 0)


def surprise(e: EarningsEvent) -> Decimal | None:
    """Reported EPS against the analysts' estimate, in %; None until both are known."""
    if e.eps_reported is None or not e.eps_estimate:
        return None
    return (e.eps_reported - e.eps_estimate) / abs(e.eps_estimate) * 100


def track(events: list[EarningsEvent], before: datetime,
          closes: dict[date, Decimal]) -> dict[str, Any]:
    """The reports before `before` that had an estimate: the last few with their result and
    move, and how often the estimate was met or beaten. History, not a forecast."""
    scored = [e for e in events if e.when < before and surprise(e) is not None]
    counted = scored[-RATE_OF:]
    return {
        "last": [{"date": e.when.replace(tzinfo=UTC).astimezone(NEW_YORK).date().isoformat(),
                  "result": outcome(e), "surprise_pct": _str(surprise(e)),
                  "move_pct": _str(report_move(e, closes))}
                 for e in reversed(scored[-TRACK_SHOWN:])],
        "beats": sum(1 for e in counted if outcome(e) != "miss"), "of": len(counted),
        # How the stock moved on those report days, when it met or beat and when it missed.
        "if_beat": _average_move([e for e in counted if outcome(e) != "miss"], closes),
        "if_miss": _average_move([e for e in counted if outcome(e) == "miss"], closes)}


def _average_move(events: list[EarningsEvent], closes: dict[date, Decimal]
                  ) -> dict[str, Any] | None:
    moves = [m for e in events if (m := report_move(e, closes)) is not None]
    return {"move_pct": _str(sum(moves, Decimal(0)) / len(moves)), "of": len(moves)} if moves else None


def outcome(e: EarningsEvent) -> str:
    assert e.eps_reported is not None and e.eps_estimate is not None
    return ("beat" if e.eps_reported > e.eps_estimate else
            "in_line" if e.eps_reported == e.eps_estimate else "miss")


def instruments(book: Book, watched: dict[str, str]) -> list[Instrument]:
    """Held positions (ETFs included, for dividends) and watched stocks not already held."""
    values = {p.ticker: p.value for p in book.positions}
    total = sum((v for v in values.values() if v is not None), Decimal(0))
    found = [Instrument(p.ticker, p.name, tuple(line.isin for line in p.lines), True,
                        p.value, p.value / total * 100 if p.value is not None and total else None,
                        book.role(p.ticker), tuple((line.isin, line.shares) for line in p.lines))
             for p in book.positions]
    held = {isin for i in found for isin in i.isins}
    return found + [Instrument(isin, name, (isin,), False)
                    for isin, name in sorted(watched.items(), key=lambda kv: kv[1].lower())
                    if isin not in held]


def calendar(market: MarketData, items: Iterable[Instrument], today: date,
             days: int = 30) -> list[dict[str, Any]]:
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
                past = day <= today
                since = move_since(e, closes, today) if past else None
                timed = session(e.when)
                rows.append({**common, "date": day.isoformat(), "kind": "earnings",
                             "session": timed,
                             "berlin_time": e.when.replace(tzinfo=UTC).astimezone(BERLIN)
                             .strftime("%H:%M") if timed else None,
                             "eps_estimate": _str(e.eps_estimate),
                             "eps_reported": _str(e.eps_reported),
                             "surprise_pct": _str(surprise(e)),
                             "result": outcome(e) if surprise(e) is not None else None,
                             "track": track(events, e.when, closes),
                             "move_pct": _str(report_move(e, closes)) if past else None,
                             "since_pct": _str(since),
                             # What the move since the report did to the position's value.
                             "since_eur": _str(item.value - item.value / (1 + since / 100))
                             if item.value is not None and since is not None else None,
                             # What the report-day move did to the position (its value then).
                             "day_eur": _str(item.value / (1 + since / 100) * move / 100)
                             if item.value is not None and since is not None and past
                             and (move := report_move(e, closes)) is not None else None,
                             "typical_move_pct": _str(typical), "typical_of": count,
                             "swing_eur": _str(item.value * typical / 100)
                             if item.value is not None and typical is not None else None})
        dividends = {d.ex_date: (i, d) for i in item.isins for d in market.dividends(i)}
        held = dict(item.shares)
        for listing, d in dividends.values():
            shares = held.get(listing)
            for kind, on in (("ex_dividend", d.ex_date), ("dividend_paid", d.pay_date)):
                if on is not None and start <= on <= end:
                    rows.append({**common, "date": on.isoformat(), "kind": kind,
                                 "amount": _str(d.amount), "currency": d.currency,
                                 "shares": _str(shares),
                                 # What you get, before tax, for the shares you hold now.
                                 "total": _str(d.amount * shares)
                                 if d.amount is not None and shares else None})
    return sorted(rows, key=lambda r: (r["date"], not r["held"], r["kind"], r["name"].lower()))


def _str(value: Decimal | None) -> str | None:
    return None if value is None else str(round(value, 2))


SESSION_WORDS = {"before_open": "before the US open", "during": "during the US session",
                 "after_close": "after the US close"}
RESULT_WORDS = {"beat": "beat", "in_line": "in line", "miss": "miss"}


def briefing(rows: list[dict[str, Any]], market_rows: list[dict[str, Any]],
             footer: str, shocks: list[dict[str, Any]] | None = None,
             stories: list[dict[str, Any]] | None = None) -> Email | None:
    """The 19:00 email: today's theme shocks, storylines that started heating up or that
    Claude proposed, then every held stock that reports tomorrow and every market event
    tomorrow (central banks, US data, bellwether reports), with what is at stake for you."""
    shocks, stories = shocks or [], stories or []
    if not rows and not market_rows and not shocks and not stories:
        return None
    body: list[str] = []
    if shocks:
        body.append("TODAY'S BIG MOVES")
        for r in shocks:
            body += _shock(r)
    if stories:
        body.append("STORYLINES")
        for r in stories:
            body += _story(r)
    if market_rows:
        body.append("MARKET EVENTS")
        for r in market_rows:
            body += _market_event(r)
    if rows and body:
        body.append("YOUR EARNINGS")
    for r in rows:
        when = SESSION_WORDS[r["session"]] if r["session"] else "time not announced"
        if r["berlin_time"]:
            when += f" ({r['berlin_time']} Berlin)"
        body.append(f"{r['key']} {r['name']}: {when}")
        if r["eps_estimate"] is not None:
            body.append(f"  EPS expected: {r['eps_estimate']}")
        t = r["track"]
        if t["last"]:
            last = ", ".join(f"{RESULT_WORDS[x['result']]} {_signed(x['surprise_pct'])}"
                             + (f" (stock {_signed(x['move_pct'])})" if x["move_pct"] else "")
                             for x in t["last"])
            body.append(f"  Last {len(t['last'])} reports, newest first: {last}")
            body.append(f"  Met or beat the estimate {t['beats']} of the last {t['of']} times")
        if r["typical_move_pct"] is not None:
            stake = (f" ≈ ±€{Decimal(r['swing_eur']):,.0f} for your "
                     f"{Decimal(r['weight_pct']):.1f}% position"
                     if r["swing_eur"] is not None and r["weight_pct"] is not None else "")
            body.append(f"  Typically moves ±{Decimal(r['typical_move_pct']):.1f}% on the day{stake}")
        if r.get("themes"):
            body += _stakes(r["themes"])
        body.append("")
    body.append("The track record and the moves are history, not a forecast. " + footer)
    names = ", ".join(r["key"] for r in rows)
    moved = ", ".join(f"{r['theme']} {_signed(r['move_pct'])}" for r in shocks)
    if not market_rows and not shocks and not stories:
        return Email(f"Earnings tomorrow: {names}", "\n".join(body), screen="calendar")
    hot = [r["name"] for r in stories if r["why"] == "heating up"]
    new = [r["name"] for r in stories if r["why"] == "proposed"]
    parts = [r["name"] + (" report" if r["kind"] == "bellwether" else "") for r in market_rows]
    if rows:
        parts.append(f"earnings {names}")
    subject = "; ".join(([f"Big moves today: {moved}"] if shocks else [])
                        + ([f"Heating up: {', '.join(hot)}"] if hot else [])
                        + ([f"New storyline: {', '.join(new)}"] if new else [])
                        + ([f"Tomorrow: {', '.join(parts)}"] if parts else []))
    return Email(subject, "\n".join(body), screen="calendar")


HEADLINES_SHOWN = 4


def _shock(r: dict[str, Any]) -> list[str]:
    """A theme that moved far more than normal today: who moved it and the likely reason."""
    euros = Decimal(r["swing_eur"])
    sign = "+" if euros >= 0 else "−"
    head = (f"{r['theme']} {_signed(r['move_pct'])} today (normal day ±"
            f"{Decimal(r['normal_pct']):.1f}%), {sign}€{abs(euros):,.0f} "
            f"on your €{Decimal(r['value']):,.0f}")
    lines = [head]
    if r["movers"]:
        lines.append("  Moved by: " + ", ".join(f"{m['key']} {_signed(m['move_pct'])}"
                                               for m in r["movers"]))
    if r.get("reason"):
        lines.append(f"  Likely reason (Claude, from the headlines only): {r['reason']}")
    for h in r["headlines"][:HEADLINES_SHOWN]:
        lines.append(f"  - {h['key']}: {h['title']} ({h['publisher']})")
    if not r["headlines"]:
        lines.append("  No recent headlines for the stocks that moved it")
    if r.get("same_day"):
        lines.append("  Same day: " + ", ".join(r["same_day"]))
    return [*lines, ""]


STORY_HEADLINES = 3


def _story(r: dict[str, Any]) -> list[str]:
    """A storyline that started heating up, or one Claude proposed: the news flow, Claude's
    line and your euros on each side of its map."""
    if r["why"] == "heating up":
        head = (f"{r['name']}: heating up, {Decimal(r['recent']):.0f} headlines a day "
                f"(normal {Decimal(r['normal']):.0f})")
    else:
        head = (f"New storyline proposed by Claude: {r['name']}. Keep or stop it on the "
                f"Storylines screen")
    lines = [head]
    if r.get("about") and r["why"] == "proposed":
        lines.append(f"  {r['about']}")
    if r.get("summary"):
        lines.append(f"  What is new (Claude, from the headlines only): {r['summary']}")
    for direction, word in (("up", "Up"), ("down", "Down")):
        side = [x for x in r["sides"] if x["direction"] == direction]
        if side:
            lines.append(f"  {word} if it gets stronger, by your map: " + ", ".join(
                f"{x['target']} €{Decimal(x['value']):,.0f}"
                + (f" ({_signed(x['move_pct'])} in 5 days)" if x["move_pct"] is not None else "")
                for x in side))
    for h in r["headlines"][:STORY_HEADLINES]:
        lines.append(f"  - {h['title']} ({h['publisher']})")
    return [*lines, ""]


THEMES_SHOWN = 3  # themes listed per market event in the email, most at stake first


def _market_event(r: dict[str, Any]) -> list[str]:
    if r["kind"] == "bellwether":
        when = SESSION_WORDS[r["session"]] if r.get("session") else "time not announced"
        head = f"{r['name']} ({r['key']}) reports {when}"
    else:
        head = r["name"]
    if r.get("berlin_time"):
        head += f", {r['berlin_time']} Berlin"
    lines = [head, f"  {r['about']}"]
    if r.get("eps_estimate") is not None:
        lines.append(f"  EPS expected: {r['eps_estimate']}")
    if (known := reading_text(r.get("reading"))) is not None:
        lines.append(f"  {known}")
    return [*lines, *_stakes(r["themes"]), ""]


def reading_text(reading: dict[str, Any] | None) -> str | None:
    """What is known before the event: the rate now, or the latest value of the data."""
    if not reading or not reading.get("before"):
        return None
    before = reading["before"]
    if "rate" in before:
        rate = (f"{before['low']}–{before['rate']}%" if before.get("low") else f"{before['rate']}%")
        return f"{before['label']} now: {rate}"
    period = date.fromisoformat(before["period"]).strftime("%b %Y")
    return f"Last reading ({period}): " + ", ".join(
        f"{i['label'].lower()} {i['value']} {i['unit']}"
        + (f" (before: {i['previous']})" if i["previous"] is not None else "")
        for i in before["items"])


def _stakes(themes: list[dict[str, Any]]) -> list[str]:
    """How your portfolio and your themes moved on the last events of this kind."""
    lines: list[str] = []
    portfolio = next((t for t in themes if t["theme"] == "portfolio"), None)
    if portfolio is not None and portfolio["typical_pct"] is not None:
        normal = (f", on a normal day ±{Decimal(portfolio['normal_pct']):.1f}%"
                  if portfolio["normal_pct"] is not None else "")
        lines.append(f"  Your portfolio moved ±{Decimal(portfolio['typical_pct']):.1f}% on the "
                     f"last {portfolio['of']} of these days (≈ ±€{Decimal(portfolio['swing_eur']):,.0f})"
                     f"{normal}")
    shown = [t for t in themes if t["theme"] != "portfolio" and t["typical_pct"] is not None]
    if shown:
        lines.append("  Themes: " + ", ".join(
            f"{t['theme']} ±{Decimal(t['typical_pct']):.1f}% (≈ ±€{Decimal(t['swing_eur']):,.0f}"
            + (f", normal ±{Decimal(t['normal_pct']):.1f}%" if t["normal_pct"] is not None else "")
            + ")" for t in shown[:THEMES_SHOWN]))
    if not lines:
        lines.append("  Not enough price history on past days like this yet")
    return lines


def _signed(value: str | None) -> str:
    if value is None:
        return "–"
    n = Decimal(value)
    return f"{'+' if n > 0 else '−' if n < 0 else ''}{abs(n):.1f}%"
