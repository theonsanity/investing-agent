"""Portfolio drawdown: how far below its performance peak the portfolio is (rule R12)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from investing_agent.market import MarketData
from investing_agent.scalable import (FLOW_TYPES, IPO_TYPES, POSITION_TYPES, TRANSFER_TYPES,
                                      BrokerRow, cash_change, without_round_trip_transfers)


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


@dataclass(frozen=True)
class CashAnchor:
    """The cash you see in the Scalable app (broker and savings together), entered by hand."""
    on: date
    amount: Decimal


@dataclass(frozen=True)
class CashStep:
    on: date
    row: BrokerRow | None  # None: the entered cash replacing the export's estimate
    change: Decimal  # effect on cash
    flow: Decimal  # money in (+) or out (−) of the account: not a gain or a loss


def cash_steps(rows: list[BrokerRow], as_of: date,
               anchor: CashAnchor | None = None) -> Iterator[CashStep]:
    """Every row up to `as_of` with its effect on cash, in date order.

    Without an anchor, cash is the broker account's, as far as the export shows it: cash
    transfers to the savings account are money leaving, and a row that would take cash below
    zero means money came in that the export doesn't show (a deposit, not debt).
    With an anchor, cash is the amount you entered on its day; the gap to the export's
    estimate is money in or out. After that day, transfers between broker and savings
    account move nothing, and the export's other rows move your cash.
    """
    if anchor is not None and anchor.on > as_of:
        anchor = None
    cash, after = Decimal(0), False
    for row in rows:
        if row.on > as_of:
            break
        if anchor is not None and not after and row.on > anchor.on:
            yield CashStep(anchor.on, None, anchor.amount - cash, anchor.amount - cash)
            cash, after = anchor.amount, True
        if after and row.type in TRANSFER_TYPES:
            yield CashStep(row.on, row, Decimal(0), Decimal(0))
            continue
        change = cash_change(row)
        flow = change if row.type in FLOW_TYPES else Decimal(0)
        cash += change
        if cash < 0:
            flow -= cash
            change -= cash
            cash = Decimal(0)
        yield CashStep(row.on, row, change, flow)
    if anchor is not None and not after:
        yield CashStep(anchor.on, None, anchor.amount - cash, anchor.amount - cash)


def cash_balance(rows: list[BrokerRow], as_of: date,
                 anchor: CashAnchor | None = None) -> Decimal:
    """Cash on `as_of` (see `cash_steps`)."""
    return sum((s.change for s in cash_steps(rows, as_of, anchor)), Decimal(0))


def drawdown(rows: list[BrokerRow], market: MarketData, as_of: date,
             anchor: CashAnchor | None = None) -> Decimal | None:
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
    pending = cash_steps(rows, as_of, anchor)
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
            step, upcoming = upcoming, next(pending, None)
            cash += step.change
            flow += step.flow
            row = step.row
            if row is None:
                continue
            # The row's own cash: a shortfall it caused is already in step.flow.
            change = cash_change(row)
            if row.type in IPO_TYPES:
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
