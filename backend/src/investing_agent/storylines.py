"""Storylines: topics that build up over days or weeks and can move several of your themes.

Each storyline has a Google News search. Every evening the app counts the search's headlines
for each complete day and compares the last few days with the weeks before: a storyline is
"heating up" when the news flow is much higher than its normal level. Counts are objective;
Claude only reads headlines: one line on what is happening for a storyline that heats up,
and proposals for new storylines when several of your stocks share a topic no storyline
covers. Each storyline maps themes (or sub-themes) to the direction they would likely move
if the story gets stronger: that map is your view, edited on the Storylines screen.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from email.utils import parsedate_to_datetime
from functools import cache
from pathlib import Path
from typing import Any, Protocol
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

import requests
import sqlalchemy as sa
import yaml
from sqlalchemy.dialects.postgresql import insert

from investing_agent.book import Book
from investing_agent.macro import PORTFOLIO, Basket, Moves, baskets
from investing_agent.market import MarketData, NewsItem
from investing_agent.store import storyline_days, storylines

log = logging.getLogger(__name__)

CONFIG_FILE = Path(__file__).with_name("storylines.yaml")
BERLIN, UTC = ZoneInfo("Europe/Berlin"), ZoneInfo("UTC")
DIRECTIONS = ("up", "down")
STATUSES = ("active", "proposed", "stopped")
HEATS = ("heating up", "building", "steady", "cooling", "collecting")

HEADLINES_KEPT = 8  # per storyline and day
SERIES_DAYS = 30  # days of counts on the screen
MOVE_DAYS = 5  # the themes' recent move, in trading days
HELD_HEADLINES, HELD_HOURS, HELD_MAX = 3, 36, 120  # your stocks' headlines Claude reads
PROPOSALS_MAX, EVIDENCE_MIN = 2, 3  # a proposal needs 3 headlines about 2 stocks or more


@dataclass(frozen=True)
class Heat:
    recent_days: int
    baseline_days: int
    heating_factor: Decimal
    heating_min: Decimal
    building_factor: Decimal
    building_min: Decimal


@cache
def config() -> tuple[dict[str, dict[str, Any]], Heat]:
    found = yaml.safe_load(CONFIG_FILE.read_text())
    h = found["heat"]
    return found["storylines"], Heat(int(h["recent_days"]), int(h["baseline_days"]),
                                     *(Decimal(str(h[k])) for k in (
                                         "heating_factor", "heating_min",
                                         "building_factor", "building_min")))


# --- Sources ---------------------------------------------------------------------------

class NewsSearch(Protocol):
    def day(self, query: str, day: date) -> list[NewsItem]:
        """The search's headlines published on that day (UTC); raises when unavailable."""
        ...


class GoogleNews:
    """Google News RSS: free, no key, at most 100 headlines per search."""

    URL = "https://news.google.com/rss/search"

    def day(self, query: str, day: date) -> list[NewsItem]:
        response = requests.get(
            self.URL, timeout=20, headers={"User-Agent": "Mozilla/5.0"},
            params={"q": f"{query} after:{day.isoformat()} "
                         f"before:{(day + timedelta(days=1)).isoformat()}",
                    "hl": "en-US", "gl": "US", "ceid": "US:en"})
        response.raise_for_status()
        found = []
        for item in ElementTree.fromstring(response.text).findall(".//item"):
            title, when = item.findtext("title"), item.findtext("pubDate")
            if title and when:
                publisher = item.findtext("source") or ""
                if publisher and title.endswith(f" - {publisher}"):
                    title = title[: -len(publisher) - 3]
                found.append(NewsItem(parsedate_to_datetime(when).astimezone(UTC)
                                      .replace(tzinfo=None), title, publisher, ""))
        return sorted(found, key=lambda n: n.published, reverse=True)


class Reader(Protocol):
    def read(self, targets: Sequence[str], hot: Sequence[Mapping[str, Any]],
             held: Sequence[Mapping[str, Any]], known: Sequence[str]) -> Mapping[str, Any]:
        """{"summaries": [{"id", "summary"}], "proposals": [{"name", "about", "query",
        "impacts": [{"target", "direction"}], "evidence": [headline numbers]}]}"""
        ...


SYSTEM = """You help a private investor follow news stories that build up over days or weeks
and can move groups of their stocks. You only read headlines; you never give buy or sell
advice and never predict prices.

Task 1, summaries: for each storyline under "Storylines with more news than normal", write
ONE plain sentence, at most 30 words, on what is new, using only those headlines.

Task 2, proposals: read "Headlines about the investor's stocks". Propose a new storyline
ONLY when at least 3 of these headlines, about at least 2 different stocks, share one
developing topic that no existing or stopped storyline covers (one company's own earnings
or analyst ratings are not a storyline). At most 2 proposals; usually none. For each: a short
name; one sentence `about`; a narrow Google News search of 2 to 5 words (`query`); the
`impacts`: themes from the given list that would likely move up or down if the story gets
stronger; and the numbers of the headlines that show it (`evidence`).

Always answer with the report tool."""


def _tool(targets: Sequence[str]) -> dict[str, Any]:
    return {
        "name": "report",
        "description": "Report the summaries and the proposed new storylines.",
        "input_schema": {
            "type": "object",
            "properties": {
                "summaries": {"type": "array", "items": {
                    "type": "object", "required": ["id", "summary"],
                    "properties": {"id": {"type": "string"}, "summary": {"type": "string"}}}},
                "proposals": {"type": "array", "items": {
                    "type": "object",
                    "required": ["name", "about", "query", "impacts", "evidence"],
                    "properties": {
                        "name": {"type": "string"}, "about": {"type": "string"},
                        "query": {"type": "string"},
                        "impacts": {"type": "array", "items": {
                            "type": "object", "required": ["target", "direction"],
                            "properties": {"target": {"type": "string", "enum": list(targets)},
                                           "direction": {"type": "string",
                                                         "enum": list(DIRECTIONS)}}}},
                        "evidence": {"type": "array", "items": {"type": "integer"}}}}}},
            "required": ["summaries", "proposals"]}}


class BedrockReader:
    """Claude on Amazon Bedrock, through the Anthropic SDK's Bedrock client."""

    def __init__(self, model: str, region: str) -> None:
        self.model, self.region = model, region
        self._client: Any = None

    def read(self, targets: Sequence[str], hot: Sequence[Mapping[str, Any]],
             held: Sequence[Mapping[str, Any]], known: Sequence[str]) -> Mapping[str, Any]:
        if self._client is None:
            from anthropic import AnthropicBedrock

            self._client = AnthropicBedrock(aws_region=self.region)
        message = self._client.messages.create(
            model=self.model, max_tokens=2000, system=SYSTEM, tools=[_tool(targets)],
            tool_choice={"type": "tool", "name": "report"},
            messages=[{"role": "user", "content": prompt(targets, hot, held, known)}])
        for block in message.content:
            if block.type == "tool_use" and block.name == "report":
                return dict(block.input)
        return {}


def prompt(targets: Sequence[str], hot: Sequence[Mapping[str, Any]],
           held: Sequence[Mapping[str, Any]], known: Sequence[str]) -> str:
    parts = [f"The investor's themes and sub-themes: {', '.join(targets)}",
             f"Existing and stopped storylines: {'; '.join(known) or 'none'}", "",
             "Storylines with more news than normal:"]
    for s in hot:
        parts.append(f"* id {s['id']}: {s['name']} ({s['about']})")
        parts += [f"  - {h['title']} ({h['publisher']})" for h in s["headlines"]]
    if not hot:
        parts.append("none")
    parts += ["", "Headlines about the investor's stocks:"]
    parts += [f"{h['n']}. {h['key']}: {h['title']} ({h['publisher']})" for h in held]
    if not held:
        parts.append("none")
    return "\n".join(parts)


# --- Stored storylines ------------------------------------------------------------------

def seed(engine: sa.Engine, today: date) -> None:
    """Add the first storylines once; changes made on the screen are kept."""
    found, _ = config()
    with engine.begin() as db:
        db.execute(insert(storylines).values([
            {"id": key, "name": s["name"], "about": s["about"], "query": s["query"],
             "impacts": json.dumps(s["impacts"]), "status": "active", "origin": "seed",
             "created": today} for key, s in found.items()])
                   .on_conflict_do_nothing(index_elements=["id"]))


def load(engine: sa.Engine) -> list[dict[str, Any]]:
    with engine.connect() as db:
        rows = db.execute(sa.select(storylines).order_by(storylines.c.created,
                                                         storylines.c.id)).all()
    return [{**row._mapping, "impacts": json.loads(row.impacts)} for row in rows]


def save(engine: sa.Engine, key: str, changes: Mapping[str, Any], today: date) -> bool:
    """Create or change a storyline. A new search drops the old counts, which are refilled
    for the new search. False if `key` is new and lacks a name or a search."""
    current = next((s for s in load(engine) if s["id"] == key), None)
    values = {k: (json.dumps(v) if k == "impacts" else v) for k, v in changes.items()
              if v is not None}
    with engine.begin() as db:
        if current is None:
            if not values.get("name") or not values.get("query"):
                return False
            db.execute(insert(storylines).values(
                {"id": key, "about": "", "impacts": "{}", "status": "active",
                 "origin": "you", "created": today, **values}))
            return True
        db.execute(sa.update(storylines).where(storylines.c.id == key).values(values))
        if "query" in values and values["query"] != current["query"]:
            db.execute(sa.delete(storyline_days).where(storyline_days.c.id == key))
    return True


def _days(engine: sa.Engine, start: date, end: date) -> dict[str, dict[date, Any]]:
    with engine.connect() as db:
        rows = db.execute(sa.select(storyline_days).where(
            storyline_days.c.day.between(start, end))).all()
    found: dict[str, dict[date, Any]] = {}
    for row in rows:
        found.setdefault(row.id, {})[row.day] = row
    return found


def heat_of(counts: Mapping[date, int], last: date, h: Heat | None = None
            ) -> tuple[str, Decimal | None, Decimal | None]:
    """The storyline's heat on `last`, with the recent and the normal daily count."""
    h = h or config()[1]
    recent = [counts.get(last - timedelta(days=n)) for n in range(h.recent_days)]
    before = [c for n in range(h.baseline_days)
              if (c := counts.get(last - timedelta(days=h.recent_days + n))) is not None]
    if any(c is None for c in recent) or len(before) < h.baseline_days // 2:
        return "collecting", None, None
    r = Decimal(sum(c for c in recent if c is not None)) / h.recent_days
    b = Decimal(sum(before)) / len(before)
    if r >= h.heating_factor * b and r - b >= h.heating_min:
        heat = "heating up"
    elif r >= h.building_factor * b and r - b >= h.building_min:
        heat = "building"
    elif b >= h.building_factor * r and b - r >= h.building_min:
        heat = "cooling"
    else:
        heat = "steady"
    return heat, round(r, 1), round(b, 1)


# --- The evening run --------------------------------------------------------------------

def fill(engine: sa.Engine, news: NewsSearch, story: Mapping[str, Any], start: date,
         last: date, stored: set[date]) -> int:
    """Count the search's headlines on each day from `start` to `last` not stored yet."""
    asked = 0
    day = start
    while day <= last:
        if day not in stored:
            asked += 1
            try:
                items = news.day(story["query"], day)
            except Exception:
                log.exception("News for storyline %s on %s failed", story["id"], day)
                return asked
            with engine.begin() as db:
                db.execute(insert(storyline_days).values(
                    id=story["id"], day=day, count=len(items),
                    headlines=json.dumps([_headline(n) for n in items[:HEADLINES_KEPT]]))
                    .on_conflict_do_nothing(index_elements=["id", "day"]))
        day += timedelta(days=1)
    return asked


def targets(book: Book) -> dict[str, Basket]:
    """Every theme and sub-theme you hold, as a basket (an ETF counts in its themes)."""
    found = {b.name: b for b in baskets(book) if b.name != PORTFOLIO}
    subs: dict[str, list[tuple[str, Decimal]]] = {}
    for p in book.positions:
        profile = book.profiles.get(p.ticker)
        if p.etf or not p.value or profile is None or profile.sub in found:
            continue
        subs.setdefault(profile.sub, []).extend(
            (line.isin, line.shares * line.price) for line in p.lines
            if line.price is not None and line.shares)
    return found | {name: Basket(name, tuple(m)) for name, m in subs.items() if m}


def target_names(book: Book) -> list[str]:
    """Themes and sub-themes of your map, held or not, for Claude's proposals."""
    names = {p.theme for p in book.profiles.values()} | {p.sub for p in book.profiles.values()}
    names |= {t for weights in book.lookthrough.values() for t in weights}
    return sorted(names)


def held_headlines(book: Book, market: MarketData, now_utc: datetime) -> list[dict[str, Any]]:
    """Recent headlines about the stocks you hold, numbered for Claude's evidence."""
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for p in book.positions:
        if p.etf or not p.value or len(found) >= HELD_MAX:
            continue
        try:
            items = market.news(p.lines[0].isin)
        except Exception:
            log.exception("Headlines for %s failed", p.ticker)
            continue
        recent = [n for n in items if n.published >= now_utc - timedelta(hours=HELD_HOURS)]
        for n in recent[:HELD_HEADLINES]:
            if n.title.lower() not in seen:
                seen.add(n.title.lower())
                found.append({"n": len(found) + 1, "key": p.ticker, **_headline(n)})
    return found[:HELD_MAX]


def run(engine: sa.Engine, book: Book, market: MarketData, news: NewsSearch,
        reader: Reader | None, now: datetime) -> dict[str, Any]:
    """Count yesterday's headlines (and any day missing in the window), work out each
    storyline's heat, let Claude summarize the hot ones and propose new ones, and store it."""
    today = now.date()
    last = today - timedelta(days=1)
    _, h = config()
    start = last - timedelta(days=h.recent_days + h.baseline_days - 1)
    seed(engine, today)
    every = load(engine)
    live = [s for s in every if s["status"] != "stopped"]
    stored = _days(engine, start, last)
    asked = sum(fill(engine, news, s, start, last, set(stored.get(s["id"], {}))) for s in live)
    stored = _days(engine, start, last)
    heats = {s["id"]: heat_of({d: r.count for d, r in stored.get(s["id"], {}).items()}, last, h)
             for s in live}

    summaries: dict[str, str] = {}
    proposed: list[str] = []
    if reader is not None:
        hot = [{"id": s["id"], "name": s["name"], "about": s["about"],
                "headlines": _recent_headlines(stored.get(s["id"], {}), last, h.recent_days)}
               for s in live if heats[s["id"]][0] in ("heating up", "building")]
        held = held_headlines(book, market,
                              now.replace(tzinfo=BERLIN).astimezone(UTC).replace(tzinfo=None))
        names = target_names(book)
        if hot or held:
            try:
                answer = reader.read(names, hot, held,
                                     [f"{s['name']} ({s['status']})" for s in every])
            except Exception:
                log.exception("Claude's reading of the storylines failed")
                answer = {}
            ids = {s["id"] for s in hot}
            summaries = {x["id"]: x["summary"].strip() for x in answer.get("summaries", [])
                         if x.get("id") in ids and x.get("summary", "").strip()}
            for p in _valid(answer.get("proposals", []), held, set(names),
                            {s["id"] for s in every}):
                save(engine, p["id"], {k: p[k] for k in ("name", "about", "query", "impacts")}
                     | {"status": "proposed", "origin": "claude"}, today)
                asked += fill(engine, news, p, start, last, set())
                proposed.append(p["id"])
        if proposed:
            stored = _days(engine, start, last)
            heats |= {k: heat_of({d: r.count for d, r in stored.get(k, {}).items()}, last, h)
                      for k in proposed}

    with engine.begin() as db:
        for key, (heat, _, _) in heats.items():
            db.execute(sa.update(storyline_days)
                       .where(storyline_days.c.id == key, storyline_days.c.day == last)
                       .values(heat=heat, summary=summaries.get(key)))
    return {"day": last.isoformat(), "searches": asked,
            "heating": sorted(k for k, v in heats.items() if v[0] == "heating up"),
            "building": sorted(k for k, v in heats.items() if v[0] == "building"),
            "summarized": len(summaries), "proposed": proposed}


def _valid(proposals: Sequence[Mapping[str, Any]], held: Sequence[Mapping[str, Any]],
           names: set[str], taken: set[str]) -> list[dict[str, Any]]:
    """Proposals that name real themes and rest on headlines about several of your stocks."""
    by_number = {h["n"]: h["key"] for h in held}
    found: list[dict[str, Any]] = []
    for p in proposals:
        key = re.sub(r"[^a-z0-9]+", "_", str(p.get("name", "")).lower()).strip("_")[:40]
        query = str(p.get("query", "")).strip()
        impacts = {i["target"]: i["direction"] for i in p.get("impacts", [])
                   if i.get("target") in names and i.get("direction") in DIRECTIONS}
        evidence = [by_number[n] for n in p.get("evidence", []) if n in by_number]
        if (not key or key in taken or not query or len(query) > 80 or not impacts
                or len(evidence) < EVIDENCE_MIN or len(set(evidence)) < 2):
            continue
        taken.add(key)
        found.append({"id": key, "name": str(p["name"]).strip(),
                      "about": str(p.get("about", "")).strip(), "query": query,
                      "impacts": impacts})
        if len(found) == PROPOSALS_MAX:
            break
    return found


# --- What the screen and the briefing show ----------------------------------------------

def overview(engine: sa.Engine, book: Book, market: MarketData, today: date
             ) -> list[dict[str, Any]]:
    """Every storyline with its heat, daily counts, latest headlines and your euros on
    each side of its map."""
    last = today - timedelta(days=1)
    stored = _days(engine, last - timedelta(days=SERIES_DAYS - 1), last)
    held = targets(book)
    moves = Moves(market, today)
    found = []
    for s in load(engine):
        rows = stored.get(s["id"], {})
        latest = rows[max(rows)] if rows else None
        heat, recent, normal = heat_of({d: r.count for d, r in rows.items()}, last)
        sides = []
        for target, direction in s["impacts"].items():
            basket = held.get(target)
            sides.append({"target": target, "direction": direction,
                          "value": _str(basket.value if basket else Decimal(0)),
                          "move_pct": _str(_period_move(moves, basket, today))
                          if basket else None})
        found.append({
            "id": s["id"], "name": s["name"], "about": s["about"], "query": s["query"],
            "status": s["status"], "origin": s["origin"], "created": s["created"].isoformat(),
            "heat": heat if s["status"] != "stopped" else None, "recent": _str(recent),
            "normal": _str(normal),
            "summary": latest.summary if latest is not None and max(rows) == last else None,
            "series": [{"day": d.isoformat(), "count": rows[d].count} for d in sorted(rows)],
            "headlines": json.loads(latest.headlines) if latest is not None else [],
            "sides": sides,
            "up_eur": _str(sum((Decimal(x["value"]) for x in sides if x["direction"] == "up"),
                               Decimal(0))),
            "down_eur": _str(sum((Decimal(x["value"]) for x in sides
                                  if x["direction"] == "down"), Decimal(0)))})
    order = {"proposed": 0, "active": 1, "stopped": 2}
    found.sort(key=lambda s: (order[s["status"]], HEATS.index(s["heat"] or "collecting")))
    return found


def for_briefing(engine: sa.Engine, book: Book, market: MarketData, today: date
                 ) -> list[dict[str, Any]]:
    """Storylines that started heating up in the last count, and new proposals from Claude."""
    last = today - timedelta(days=1)
    stored = _days(engine, last - timedelta(days=1), last)
    news = []
    for s in overview(engine, book, market, today):
        rows = stored.get(s["id"], {})
        now_hot = last in rows and rows[last].heat == "heating up"
        was_hot = last - timedelta(days=1) in rows and rows[last - timedelta(days=1)].heat == \
            "heating up"
        if s["status"] == "active" and now_hot and not was_hot:
            news.append({**s, "why": "heating up"})
        elif s["status"] == "proposed" and s["origin"] == "claude" and s["created"] == \
                today.isoformat():
            news.append({**s, "why": "proposed"})
    return news


def _period_move(moves: Moves, basket: Basket, today: date) -> Decimal | None:
    days = sorted({d for isin, _ in basket.members for d in moves.returns(isin) if d <= today})
    total, counted = Decimal(1), 0
    for day in days[-MOVE_DAYS:]:
        if (move := moves.basket(basket, day)) is not None:
            total *= 1 + move / 100
            counted += 1
    return (total - 1) * 100 if counted else None


def _recent_headlines(rows: Mapping[date, Any], last: date, days: int) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for n in range(days):
        if (row := rows.get(last - timedelta(days=n))) is not None:
            found += json.loads(row.headlines)
    return found[:HEADLINES_KEPT * 2]


def _headline(n: NewsItem) -> dict[str, Any]:
    return {"title": n.title, "publisher": n.publisher,
            "published": n.published.isoformat(timespec="minutes")}


def _str(value: Decimal | None) -> str | None:
    return None if value is None else str(round(value, 2))
