"""The one comparison kept: my portfolio against putting every deposit into an MSCI World ETF.

The benchmark buys the ETF with every deposit on its day and sells it with every withdrawal,
so both sides had the same money at the same time.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from investing_agent.market import MarketData, close_on_or_before
from investing_agent.scalable import FLOW_TYPES, BrokerRow, cash_change, holdings


@dataclass(frozen=True)
class Performance:
    contributions: Decimal  # net deposits
    securities: Decimal
    cash: Decimal
    benchmark: Decimal | None  # None until the ETF has prices for every deposit day


def price_on(market: MarketData, isin: str, on: date) -> Decimal | None:
    return close_on_or_before(market.daily_closes(isin, on - timedelta(days=10), on), on)


def performance(rows: list[BrokerRow], market: MarketData, benchmark: str,
                as_of: date) -> Performance:
    upto = [r for r in rows if r.on <= as_of]
    flows = [r for r in upto if r.type in FLOW_TYPES]
    securities = Decimal(0)
    for h in holdings(upto, as_of):
        price = price_on(market, h.isin, as_of)
        if price is not None:
            securities += h.quantity * price
    units, priced = Decimal(0), True
    for flow in flows:
        price = price_on(market, benchmark, flow.on)
        if price is None:
            priced = False
            break
        units += flow.amount / price
    bench_price = price_on(market, benchmark, as_of)
    return Performance(
        contributions=sum((f.amount for f in flows), Decimal(0)), securities=securities,
        cash=sum((cash_change(r) for r in upto), Decimal(0)),
        benchmark=units * bench_price if priced and bench_price is not None else None)
