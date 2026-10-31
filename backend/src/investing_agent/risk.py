"""Risk view: position weights and limit warnings. Warnings never block anything."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from investing_agent.market import MarketData, close_on_or_before
from investing_agent.scalable import (POSITION_TYPES, BrokerRow, holdings,
                                      without_round_trip_transfers)
from investing_agent.tax import AssetClass


RECENT = timedelta(days=7)  # a price older than this counts as missing


@dataclass(frozen=True)
class Limits:
    position: Decimal = Decimal(10)  # % of portfolio, single stocks only
    sector: Decimal = Decimal(35)  # % of portfolio
    thesis_check: Decimal = Decimal(20)  # % below a stock's peak since purchase
    drawdown_warning: Decimal = Decimal(15)  # % below the portfolio's peak
    drawdown_limit: Decimal = Decimal(25)  # % below the peak: switch to defensive suggestions


ETF_SECTOR = "Diversified (ETFs)"
UNKNOWN_SECTOR = "Unknown"


@dataclass(frozen=True)
class Position:
    isin: str
    name: str
    quantity: Decimal
    asset: AssetClass
    value: Decimal | None  # EUR; None when no recent price
    weight: Decimal | None  # % of priced portfolio value
    sector: str


@dataclass(frozen=True)
class Warning:
    kind: str
    subject: str
    value: Decimal
    limit: Decimal


@dataclass(frozen=True)
class RiskView:
    total_value: Decimal
    positions: list[Position]
    sectors: list[tuple[str, Decimal]]  # (sector, % of portfolio), largest first
    drawdown: Decimal | None  # % below the portfolio's performance peak (≤ 0)
    defensive: bool  # drawdown at or past the limit
    warnings: list[Warning]


def assess(rows: list[BrokerRow], market: MarketData, limits: Limits, as_of: date) -> RiskView:
    held = holdings(rows, as_of)
    priced = []
    for h in held:
        close = close_on_or_before(market.daily_closes(h.isin, as_of - RECENT, as_of), as_of)
        priced.append((h, None if close is None else h.quantity * close))
    total = sum((v for _, v in priced if v is not None), Decimal(0))
    positions = sorted(
        (Position(h.isin, h.name, h.quantity, h.asset, v,
                  None if v is None or not total else v / total * 100,
                  ETF_SECTOR if h.asset is not AssetClass.STOCK
                  else market.sector(h.isin) or UNKNOWN_SECTOR) for h, v in priced),
        key=lambda p: p.value or Decimal(0), reverse=True)
    warnings = [Warning("position_limit", p.name, p.weight, limits.position)
                for p in positions
                if p.asset is AssetClass.STOCK and p.weight is not None
                and p.weight > limits.position]

    sector_weight: dict[str, Decimal] = {}
    for p in positions:
        if p.weight is not None:
            sector_weight[p.sector] = sector_weight.get(p.sector, Decimal(0)) + p.weight
    sectors = sorted(sector_weight.items(), key=lambda item: item[1], reverse=True)
    warnings += [Warning("sector_limit", sector, weight, limits.sector)
                 for sector, weight in sectors
                 if sector not in (ETF_SECTOR, UNKNOWN_SECTOR) and weight > limits.sector]

    for h in held:
        if h.asset is not AssetClass.STOCK:
            continue
        held_since = _held_since(rows, h.isin, as_of)
        closes = market.daily_closes(h.isin, held_since, as_of)
        now = close_on_or_before(closes, as_of, RECENT)
        if now is None or not closes:
            continue
        fall = (now / max(closes.values()) - 1) * 100
        if fall <= -limits.thesis_check:
            warnings.append(Warning("thesis_check", h.name, fall, -limits.thesis_check))

    drawdown = _drawdown(rows, market, as_of)
    defensive = False
    if drawdown is not None and drawdown <= -limits.drawdown_limit:
        defensive = True
        warnings.append(Warning("drawdown_limit", "Portfolio", drawdown, -limits.drawdown_limit))
    elif drawdown is not None and drawdown <= -limits.drawdown_warning:
        warnings.append(Warning("drawdown_warning", "Portfolio", drawdown,
                                -limits.drawdown_warning))
    return RiskView(total, positions, sectors, drawdown, defensive, warnings)


def _held_since(rows: list[BrokerRow], isin: str, as_of: date) -> date:
    """Start of the current holding period: the last time the position opened from zero."""
    quantity, since = Decimal(0), as_of
    for row in without_round_trip_transfers(rows):
        if row.isin == isin and row.type in POSITION_TYPES and row.on <= as_of:
            if quantity <= 0 < quantity + row.share_change:
                since = row.on
            quantity += row.share_change
    return since


def _split_ratios(rows: list[BrokerRow]) -> dict[str, list[tuple[date, Decimal]]]:
    """Per ISIN, the share ratio of each split or bonus issue, from the net of that day's
    corporate action rows (their order within the day is arbitrary)."""
    held: dict[str, Decimal] = {}
    day_change: dict[tuple[str, date], Decimal] = {}
    ratios: dict[str, list[tuple[date, Decimal]]] = {}
    for row in rows:
        if row.type == "Corporate action":
            key = (row.isin, row.on)
            day_change[key] = day_change.get(key, Decimal(0)) + row.share_change
            continue
        for (isin, day), change in list(day_change.items()):
            before = held.get(isin, Decimal(0))
            if before > 0 and before + change > 0:
                ratios.setdefault(isin, []).append((day, (before + change) / before))
            held[isin] = before + change
            del day_change[(isin, day)]
        held[row.isin] = held.get(row.isin, Decimal(0)) + row.share_change
    for (isin, day), change in day_change.items():
        before = held.get(isin, Decimal(0))
        if before > 0 and before + change > 0:
            ratios.setdefault(isin, []).append((day, (before + change) / before))
    return ratios


def _drawdown(rows: list[BrokerRow], market: MarketData, as_of: date) -> Decimal | None:
    """Current % below the peak of a time-weighted performance index, so deposits and
    new buys don't count as gains.

    Prices are split-adjusted, so quantities before a split are scaled by its ratio to
    keep value = shares × price continuous. Money enters as a flow when bought, when a
    holding gets its first price, and through ISIN changes; none of these move the index.
    """
    trades = [r for r in without_round_trip_transfers(rows)
              if r.on <= as_of and r.type in POSITION_TYPES]
    if not trades:
        return None
    start = trades[0].on
    closes = {isin: market.daily_closes(isin, start, as_of) for isin in {r.isin for r in trades}}
    closes = {isin: c for isin, c in closes.items() if c}
    if not closes:
        return None
    later_splits = _split_ratios(trades)

    def adjusted(isin: str, quantity: Decimal, on: date, before_splits: bool = False) -> Decimal:
        """Quantity in today's share units; `before_splits` also applies splits of `on`."""
        factor = Decimal(1)
        for day, ratio in later_splits.get(isin, []):
            if day > on or (before_splits and day == on):
                factor *= ratio
        return quantity * factor

    quantity: dict[str, Decimal] = {}
    last: dict[str, Decimal] = {}
    pending = iter(trades)
    upcoming = next(pending, None)
    index = peak = Decimal(1)
    previous_value = Decimal(0)
    for day in sorted({d for c in closes.values() for d in c}):
        priced_before = set(last)
        for isin, c in closes.items():
            if day in c:
                last[isin] = c[day]
        flow = Decimal(0)
        before_actions: dict[str, Decimal] = {}
        while upcoming is not None and upcoming.on <= day:
            row, upcoming = upcoming, next(pending, None)
            if row.type == "Corporate action":
                before_actions.setdefault(row.isin, quantity.get(row.isin, Decimal(0)))
            elif row.isin in priced_before:  # unpriced: valued when its first price arrives
                flow += row.share_change * row.price
            quantity[row.isin] = quantity.get(row.isin, Decimal(0)) + row.share_change
        # Corporate actions: a split keeps the value (net 0); an ISIN change moves it.
        for isin, before in before_actions.items():
            if isin in priced_before:
                flow += (adjusted(isin, quantity[isin], day)
                         - adjusted(isin, before, day, before_splits=True)) * last[isin]
        for isin in set(last) - priced_before:
            flow += adjusted(isin, quantity.get(isin, Decimal(0)), day) * last[isin]
        value = sum((adjusted(i, q, day) * last[i] for i, q in quantity.items() if i in last),
                    Decimal(0))
        if previous_value > 0:
            index *= (value - flow) / previous_value
            peak = max(peak, index)
        previous_value = value
    return (index / peak - 1) * 100
