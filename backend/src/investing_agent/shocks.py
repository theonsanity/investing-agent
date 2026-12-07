"""Theme shocks: days when one of your themes moves far more than on a normal day.

At 19:00 Berlin the US market is open, so today's move is measured with the live check's
latest quotes against yesterday's close. A theme is a shock when its move is at least
`factor` times its normal daily move and at least `min_pct`. Each shock gets the stocks that
moved it, their latest headlines, and, when Claude is set up, one line on the likely reason,
written from those headlines only.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import cache
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import sqlalchemy as sa
import yaml
from sqlalchemy.dialects.postgresql import insert

from investing_agent.book import Book
from investing_agent.macro import CONFIG_FILE, PORTFOLIO, Basket, Moves, baskets
from investing_agent.market import MarketData, NewsItem, close_on_or_before
from investing_agent.store import theme_shocks

log = logging.getLogger(__name__)

BERLIN, UTC = ZoneInfo("Europe/Berlin"), ZoneInfo("UTC")

MOVERS_SHOWN = 5  # stocks listed per shock, the largest contribution first
HEADLINE_STOCKS = 3  # the movers whose headlines are read
HEADLINES_PER_STOCK = 4
HEADLINE_HOURS = 36  # only headlines this recent can explain today's move


@dataclass(frozen=True)
class Thresholds:
    factor: Decimal
    min_pct: Decimal


@cache
def thresholds() -> Thresholds:
    found = yaml.safe_load(CONFIG_FILE.read_text())["shocks"]
    return Thresholds(Decimal(str(found["factor"])), Decimal(str(found["min_pct"])))


class Explainer(Protocol):
    def reason(self, theme: str, move_pct: Decimal, movers: Sequence[Mapping[str, Any]],
               headlines: Sequence[Mapping[str, Any]]) -> str | None:
        """One line on the likely reason for the move, from the headlines only."""
        ...


SYSTEM = """You help a private investor understand why a group of their stocks moved today.
You get the group (a theme), today's move, the stocks that moved it and recent headlines
about those stocks. Write ONE plain sentence, at most 30 words, with the most likely reason
for the move. Use only facts in the headlines; do not use outside knowledge. Name the
headline's event, not a general market comment. If the headlines do not explain the move,
answer exactly: The headlines do not explain this move. Never give buy or sell advice."""


class BedrockExplainer:
    """Claude on Amazon Bedrock, through the Anthropic SDK's Bedrock client."""

    def __init__(self, model: str, region: str) -> None:
        self.model, self.region = model, region
        self._client: Any = None

    def reason(self, theme: str, move_pct: Decimal, movers: Sequence[Mapping[str, Any]],
               headlines: Sequence[Mapping[str, Any]]) -> str | None:
        if not headlines:
            return None
        if self._client is None:
            from anthropic import AnthropicBedrock

            self._client = AnthropicBedrock(aws_region=self.region)
        moved = "\n".join(f"- {m['name']} ({m['key']}): {_signed(m['move_pct'])}" for m in movers)
        read = "\n".join(f"- [{h['published'][:16]}] {h['key']}: {h['title']}"
                         + (f" ({h['summary'][:300]})" if h.get("summary") else "")
                         for h in headlines)
        prompt = (f"Theme: {theme}\nToday's move: {_signed(str(move_pct))}\n\n"
                  f"Stocks that moved it:\n{moved}\n\nHeadlines:\n{read}")
        message = self._client.messages.create(
            model=self.model, max_tokens=200, system=SYSTEM,
            messages=[{"role": "user", "content": prompt}])
        if message.stop_reason not in ("end_turn", "max_tokens"):
            return None
        text = " ".join(b.text for b in message.content if b.type == "text").strip()
        return text or None


def today_moves(market: MarketData, quotes: Mapping[str, Decimal], today: date
                ) -> dict[str, Decimal]:
    """Each ISIN's move today, in %: the live quote against the last close before today."""
    found: dict[str, Decimal] = {}
    for isin, price in quotes.items():
        closes = market.daily_closes(isin, today - timedelta(days=10), today - timedelta(days=1))
        before = close_on_or_before(closes, today - timedelta(days=1))
        if before:
            found[isin] = (price / before - 1) * 100
    return found


def basket_move(basket: Basket, moves: Mapping[str, Decimal]) -> Decimal | None:
    weighted = covered = Decimal(0)
    for isin, value in basket.members:
        if (move := moves.get(isin)) is not None:
            weighted += value * move
            covered += value
    if not basket.value or covered < basket.value / 2:
        return None
    return weighted / covered


def detect(book: Book, market: MarketData, quotes: Mapping[str, Decimal], today: date,
           limits: Thresholds | None = None) -> list[dict[str, Any]]:
    """Your themes (and the whole portfolio) that moved far more than normal today."""
    limits = limits or thresholds()
    moves = today_moves(market, quotes, today)
    history = Moves(market, today - timedelta(days=1))  # a normal day, before today
    names = {line.isin: (p.ticker, p.name) for p in book.positions for line in p.lines}
    found = []
    for basket in baskets(book):
        move = basket_move(basket, moves)
        normal = history.normal(basket)
        if move is None or not normal:
            continue
        if abs(move) < limits.min_pct or abs(move) < limits.factor * normal:
            continue
        contributions = sorted(((i, v * moves[i]) for i, v in basket.members if i in moves),
                               key=lambda c: -abs(c[1]))
        same_way = [c for c in contributions if (c[1] > 0) == (move > 0)]
        movers = [{"key": names[i][0], "name": names[i][1], "isin": i,
                   "move_pct": _str(moves[i])}
                  for i, _ in dict(same_way or contributions).items()][:MOVERS_SHOWN]
        found.append({"theme": basket.name, "move_pct": _str(move), "normal_pct": _str(normal),
                      "value": _str(basket.value), "swing_eur": _str(basket.value * move / 100),
                      "movers": movers})
    return found


def headlines(market: MarketData, movers: Sequence[Mapping[str, Any]], now: datetime
              ) -> list[dict[str, Any]]:
    """The latest headlines of the stocks that moved the theme most."""
    seen: set[str] = set()
    found = []
    for m in movers[:HEADLINE_STOCKS]:
        try:
            items: list[NewsItem] = market.news(m["isin"])
        except Exception:  # headlines are context, never a reason to fail
            log.exception("Headlines for %s failed", m["key"])
            continue
        recent = [n for n in items if n.published >= now - timedelta(hours=HEADLINE_HOURS)]
        for n in recent[:HEADLINES_PER_STOCK]:
            if n.title.lower() in seen:
                continue
            seen.add(n.title.lower())
            found.append({"key": m["key"], "title": n.title, "publisher": n.publisher,
                          "published": n.published.isoformat(timespec="minutes"),
                          "summary": n.summary})
    return found


def run(engine: sa.Engine, book: Book, market: MarketData, quotes: Mapping[str, Decimal],
        now: datetime, explainer: Explainer | None) -> dict[str, Any]:
    """Find today's shocks, add headlines and Claude's line, and store them."""
    today = now.date()
    found = detect(book, market, quotes, today)
    utc_now = now.replace(tzinfo=BERLIN).astimezone(UTC).replace(tzinfo=None)  # headlines: UTC
    for shock in found:
        shock["headlines"] = headlines(market, shock["movers"], utc_now)
        shock["reason"] = None
        if explainer is not None and shock["headlines"]:
            try:
                shock["reason"] = explainer.reason(shock["theme"], Decimal(shock["move_pct"]),
                                                   shock["movers"], shock["headlines"])
            except Exception:  # the shock still shows without the reason
                log.exception("Claude's reason for %s failed", shock["theme"])
    with engine.begin() as db:
        db.execute(sa.delete(theme_shocks).where(theme_shocks.c.day == today))
        if found:
            db.execute(insert(theme_shocks).values([
                {"day": today, "theme": s["theme"], "data": json.dumps(s)} for s in found]))
    return {"shocks": [f"{s['theme']} {s['move_pct']}%" for s in found],
            "explained": sum(1 for s in found if s["reason"])}


def stored(engine: sa.Engine, start: date, end: date) -> list[dict[str, Any]]:
    """Stored shocks between `start` and `end`, as calendar rows."""
    with engine.connect() as db:
        rows = db.execute(sa.select(theme_shocks).where(theme_shocks.c.day.between(start, end))
                          .order_by(theme_shocks.c.day)).all()
    by_day: dict[date, list[dict[str, Any]]] = {}
    for row in rows:
        by_day.setdefault(row.day, []).append(json.loads(row.data))
    found = []
    for day, shocks in by_day.items():
        shocks.sort(key=lambda s: -abs(Decimal(s["move_pct"])))
        for s in shocks:
            others = [f"{o['theme']} {_signed(o['move_pct'])}" for o in shocks if o is not s
                      and o["theme"] != PORTFOLIO]
            found.append({**s, "date": day.isoformat(), "kind": "shock", "key": s["theme"],
                          "name": s["theme"], "held": True, "role": None, "weight_pct": None,
                          "same_day": others})
    return found


def _signed(value: str | None) -> str:
    if value is None:
        return "–"
    n = Decimal(value)
    return f"{'+' if n > 0 else '−' if n < 0 else ''}{abs(n):.1f}%"


def _str(value: Decimal | None) -> str | None:
    return None if value is None else str(round(value, 2))
