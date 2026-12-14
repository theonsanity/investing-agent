"""The one comparison kept: my portfolio against putting every deposit into an MSCI World ETF.

The benchmark buys the ETF with every deposit on its day and sells it with every withdrawal,
so both sides had the same money at the same time.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from investing_agent.market import MarketData, close_on_or_before
from investing_agent.risk import CashAnchor, cash_steps
from investing_agent.scalable import BrokerRow, holdings


@dataclass(frozen=True)
class Performance:
    contributions: Decimal  # net deposits
    securities: Decimal
    cash: Decimal
    benchmark: Decimal | None  # None until the ETF has prices for every deposit day


def price_on(market: MarketData, isin: str, on: date) -> Decimal | None:
    return close_on_or_before(market.daily_closes(isin, on - timedelta(days=10), on), on)


def performance(rows: list[BrokerRow], market: MarketData, benchmark: str,
                as_of: date, anchor: CashAnchor | None = None) -> Performance:
    """The benchmark buys the ETF with all money that comes in and sells it with all money
    that goes out (see `risk.cash_steps`), on the same days as your account."""
    upto = [r for r in rows if r.on <= as_of]
    securities = Decimal(0)
    for h in holdings(upto, as_of):
        price = price_on(market, h.isin, as_of)
        if price is not None:
            securities += h.quantity * price
    steps = list(cash_steps(upto, as_of, anchor))
    flows = [s for s in steps if s.flow]
    units, priced = Decimal(0), True
    for flow in flows:
        price = price_on(market, benchmark, flow.on)
        if price is None:
            priced = False
            break
        units += flow.flow / price
    bench_price = price_on(market, benchmark, as_of)
    return Performance(
        contributions=sum((f.flow for f in flows), Decimal(0)), securities=securities,
        cash=sum((s.change for s in steps), Decimal(0)),
        benchmark=units * bench_price if priced and bench_price is not None else None)
