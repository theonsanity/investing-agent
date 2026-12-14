"""Portfolio drawdown: how far below its performance peak the portfolio is (rule R12)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from investing_agent.market import MarketData
from investing_agent.scalable import (FLOW_TYPES, IPO_TYPES, POSITION_TYPES, BrokerRow, cash_change,
                                      without_round_trip_transfers)


def split_ratios(rows: list[BrokerRow]) -> dict[str, list[tuple[date, Decimal]]]:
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


def cash_balance(rows: list[BrokerRow], as_of: date) -> Decimal:
    """Cash in the broker account on `as_of`, row by row in date order. A row that would take
    it below zero means money came in that the export doesn't show; the balance stays at zero
    rather than counting debt, so later sale proceeds still show up as cash."""
    cash = Decimal(0)
    for row in rows:
        if row.on <= as_of:
            cash = max(cash + cash_change(row), Decimal(0))
    return cash


def drawdown(rows: list[BrokerRow], market: MarketData, as_of: date) -> Decimal | None:
    """Current % below the peak of a time-weighted performance index of the whole account,
    positions plus cash, so deposits and withdrawals don't count as gains or losses, and
    money kept as cash after a sale doesn't fall with the market.

    Prices are split-adjusted, so quantities before a split are scaled by its ratio to
    keep value = shares × price continuous. Money enters as a flow when deposited, when a
    holding gets its first price (its buy left cash as a flow out), and through ISIN changes
    and custody transfers; none of these move the index.
    """
    rows = [r for r in without_round_trip_transfers(rows) if r.on <= as_of]
    trades = [r for r in rows if r.type in POSITION_TYPES]
    if not trades:
        return None
    start = trades[0].on
    closes = {isin: market.daily_closes(isin, start, as_of) for isin in {r.isin for r in trades}}
    closes = {isin: c for isin, c in closes.items() if c}
    if not closes:
        return None
    later_splits = split_ratios(trades)

    def adjusted(isin: str, quantity: Decimal, on: date, before_splits: bool = False) -> Decimal:
        """Quantity in today's share units; `before_splits` also applies splits of `on`."""
        factor = Decimal(1)
        for day, ratio in later_splits.get(isin, []):
            if day > on or (before_splits and day == on):
                factor *= ratio
        return quantity * factor

    quantity: dict[str, Decimal] = {}
    last: dict[str, Decimal] = {}
    cash = Decimal(0)
    pending = iter(rows)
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
            change = cash_change(row)
            if row.type in FLOW_TYPES or row.type in IPO_TYPES:
                # An IPO payment leaves cash for shares not valued yet: their first price
                # brings the money back in.
                flow += change
            elif row.type in POSITION_TYPES:
                if row.type == "Corporate action":
                    before_actions.setdefault(row.isin, quantity.get(row.isin, Decimal(0)))
                elif row.isin not in priced_before:
                    # Not valued yet: the cash it moves leaves the account's value until its
                    # first price brings the position in.
                    flow += change
                else:
                    # Shares in at the trade price, cash out: zero for a trade paid from the
                    # account (fees aside), the value itself for a custody transfer.
                    flow += row.share_change * row.price + change
                quantity[row.isin] = quantity.get(row.isin, Decimal(0)) + row.share_change
            cash += change
            if cash < 0:  # money the export doesn't show: count it as a deposit
                flow -= cash
                cash = Decimal(0)
        # Corporate actions: a split keeps the value (net 0); an ISIN change moves it.
        for isin, before in before_actions.items():
            if isin in priced_before:
                flow += (adjusted(isin, quantity[isin], day)
                         - adjusted(isin, before, day, before_splits=True)) * last[isin]
        for isin in set(last) - priced_before:
            flow += adjusted(isin, quantity.get(isin, Decimal(0)), day) * last[isin]
        value = cash + sum((adjusted(i, q, day) * last[i] for i, q in quantity.items()
                            if i in last), Decimal(0))
        if previous_value > 0:
            index *= (value - flow) / previous_value
            peak = max(peak, index)
        previous_value = value
    return (index / peak - 1) * 100
