"""Trading audit: judge each past buy and sell by what happened afterwards.

- A buy is compared with putting the same money into the benchmark ETF instead.
- A sell is compared with holding on: a later drop means selling helped.
Each trade is tagged with what likely triggered it, so habits can be judged as groups.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from investing_agent.market import MarketData, close_on_or_before
from investing_agent.scalable import BrokerRow

LOOKBACK = timedelta(days=28)  # ≈ 20 trading days
EARNINGS_WINDOW = timedelta(days=7)  # trades up to a week after a report
PRE_EARNINGS_WINDOW = timedelta(days=3)  # trades up to three days before a report
HORIZON = timedelta(days=90)
TRIGGER_MOVE = Decimal(10)  # percent, like the ±10% price alerts


@dataclass(frozen=True)
class AuditedTrade:
    on: date
    isin: str
    name: str
    side: str  # "buy" | "sell"
    trigger: str
    move_before: Decimal | None  # % change in the LOOKBACK before the trade
    after_90_days: Decimal | None  # % change from the trade price, None while pending
    benchmark_after_90_days: Decimal | None  # buys only
    edge: Decimal | None  # percentage points in my favour; None while pending


def _change(start: Decimal | None, end: Decimal | None) -> Decimal | None:
    return None if not start or end is None else (end / start - 1) * 100


def _trigger(side: str, on: date, move: Decimal | None, earnings: list[date]) -> str:
    if any(on < day <= on + PRE_EARNINGS_WINDOW for day in earnings):
        return "before_earnings"
    if any(on - EARNINGS_WINDOW <= day <= on for day in earnings):
        return "after_earnings"
    if move is not None and side == "sell" and move >= TRIGGER_MOVE:
        return "sold_after_rise"
    if move is not None and side == "buy" and move <= -TRIGGER_MOVE:
        return "bought_after_drop"
    return "other"


def audit(rows: list[BrokerRow], market: MarketData, benchmark: str,
          as_of: date) -> list[AuditedTrade]:
    trades = [r for r in rows if r.type in ("Buy", "Sell")]
    audited = []
    for row in trades:
        side = "buy" if row.type == "Buy" else "sell"
        closes = market.daily_closes(row.isin, row.on - LOOKBACK - timedelta(days=7),
                                     row.on + HORIZON)
        # Measure from the trade day's close, not the execution price: price sources
        # adjust past closes for later splits, while the export keeps the real price.
        at_trade = close_on_or_before(closes, row.on)
        move = _change(close_on_or_before(closes, row.on - LOOKBACK), at_trade)
        after = None
        if row.on + HORIZON <= as_of:
            after = _change(at_trade, close_on_or_before(closes, row.on + HORIZON))
        bench = edge = None
        if after is not None and side == "buy":
            bench_closes = market.daily_closes(benchmark, row.on - timedelta(days=7),
                                               row.on + HORIZON)
            bench = _change(close_on_or_before(bench_closes, row.on),
                            close_on_or_before(bench_closes, row.on + HORIZON))
            edge = None if bench is None else after - bench
        elif after is not None:
            edge = -after
        audited.append(AuditedTrade(row.on, row.isin, row.name, side,
                                    _trigger(side, row.on, move, market.earnings_dates(row.isin)),
                                    move, after, bench, edge))
    return audited


@dataclass(frozen=True)
class HabitSummary:
    side: str
    trigger: str
    trades: int
    judged: int  # trades old enough to have a 90-day outcome
    hit_rate: Decimal | None  # % of judged trades with a positive edge
    average_edge: Decimal | None  # percentage points


def summarize(trades: list[AuditedTrade]) -> list[HabitSummary]:
    groups: dict[tuple[str, str], list[AuditedTrade]] = {}
    for trade in trades:
        groups.setdefault((trade.side, trade.trigger), []).append(trade)
    summaries = []
    for (side, trigger), group in sorted(groups.items()):
        edges = [t.edge for t in group if t.edge is not None]
        summaries.append(HabitSummary(
            side, trigger, len(group), len(edges),
            Decimal(100) * sum(1 for e in edges if e > 0) / len(edges) if edges else None,
            sum(edges, Decimal(0)) / len(edges) if edges else None))
    return summaries
