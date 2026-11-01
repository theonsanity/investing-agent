"""Phase 2b: the decision journal and the two comparison portfolios.

- The agent's recommendations are the saved monthly plans: the ETF part as one buy of the
  target ETF, the stock part split equally across the eligible holdings, and the trims.
- A real trade of the same instrument and direction within MATCH_WINDOW of a
  recommendation follows it; later trades are the investor's own ideas.
- The paper portfolio copies the real one when the first plan is saved and afterwards only
  does what the agent recommended (at that day's close, no fees). The benchmark puts every
  deposit and withdrawal into the benchmark ETF on its day.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from investing_agent.market import MarketData, close_on_or_before
from investing_agent.plan import Plan
from investing_agent.risk import RiskView, split_ratios
from investing_agent.scalable import FLOW_TYPES, POSITION_TYPES, BrokerRow, cash_change, holdings

MATCH_WINDOW = timedelta(days=7)
CENT = Decimal("0.01")


@dataclass(frozen=True)
class Recommendation:
    isin: str
    name: str
    side: str  # buy | sell
    amount: Decimal | None  # EUR, buys
    shares: Decimal | None  # sells


def from_plan(plan: Plan, view: RiskView, benchmark: str) -> list[Recommendation]:
    by_name = {p.name: p for p in view.positions}
    target = by_name.get(plan.etf_target)
    recs = []
    if plan.etf > 0:
        recs.append(Recommendation(target.isin if target else benchmark, plan.etf_target,
                                   "buy", plan.etf, None))
    if plan.eligible_stocks and plan.stocks > 0:
        each = (plan.stocks / len(plan.eligible_stocks)).quantize(CENT)
        recs += [Recommendation(by_name[n].isin, n, "buy", each, None) for n in plan.eligible_stocks]
    recs += [Recommendation(by_name[t.name].isin, t.name, "sell", None, t.shares) for t in plan.trims]
    return recs


@dataclass(frozen=True)
class Stored:
    id: int
    on: date
    isin: str
    side: str
    status: str  # open | ignored | modified, as set by the investor


def match(recs: list[Stored], rows: list[BrokerRow], since: date | None
          ) -> tuple[dict[int, BrokerRow], list[BrokerRow]]:
    """Which trade followed each recommendation, and the trades that followed none."""
    trades = [r for r in rows if r.type in ("Buy", "Sell") and since and r.on >= since]
    followed: dict[int, BrokerRow] = {}
    used: set[str] = set()
    for rec in sorted(recs, key=lambda r: r.on):
        for t in trades:
            side = "buy" if t.type == "Buy" else "sell"
            if (t.reference not in used and t.isin == rec.isin and side == rec.side
                    and rec.on <= t.on <= rec.on + MATCH_WINDOW):
                followed[rec.id] = t
                used.add(t.reference)
                break
    return followed, [t for t in trades if t.reference not in used]


@dataclass(frozen=True)
class Performance:
    contributions: Decimal
    securities: Decimal
    cash: Decimal
    benchmark: Decimal | None
    paper: Decimal | None


def price_on(market: MarketData, isin: str, on: date) -> Decimal | None:
    return close_on_or_before(market.daily_closes(isin, on - timedelta(days=10), on), on)


def _value(market: MarketData, quantity: dict[str, Decimal], as_of: date) -> Decimal:
    total = Decimal(0)
    for isin, q in quantity.items():
        price = price_on(market, isin, as_of)
        if price is not None and q:
            total += q * price
    return total


def paper_holdings(rows: list[BrokerRow], market: MarketData, since: date,
                   recs: list[tuple[date, Recommendation]], as_of: date
                   ) -> tuple[dict[str, Decimal], Decimal]:
    """What the paper portfolio holds on a day, and its cash."""
    upto = [r for r in rows if r.on <= as_of]
    flows = [r for r in upto if r.type in FLOW_TYPES]
    start = [r for r in rows if r.on <= since]
    quantity = {h.isin: h.quantity for h in holdings(start, since)}
    cash = sum((cash_change(r) for r in start), Decimal(0))
    cash += sum((r.amount for r in flows if r.on > since), Decimal(0))
    # Splits and bonus shares after the start happen to the paper holdings too: prices
    # are split-adjusted, so the share count has to follow.
    for isin, splits in split_ratios([r for r in upto if r.type in POSITION_TYPES]).items():
        for on, ratio in splits:
            if since < on <= as_of and isin in quantity:
                quantity[isin] *= ratio
    for on, rec in sorted(recs, key=lambda x: x[0]):
        price = price_on(market, rec.isin, on)
        if on > as_of or price is None:
            continue
        if rec.side == "buy" and rec.amount:
            quantity[rec.isin] = quantity.get(rec.isin, Decimal(0)) + rec.amount / price
            cash -= rec.amount
        elif rec.side == "sell" and rec.shares:
            quantity[rec.isin] = quantity.get(rec.isin, Decimal(0)) - rec.shares
            cash += rec.shares * price
    return quantity, cash


def performance(rows: list[BrokerRow], market: MarketData, benchmark: str, as_of: date,
                paper_since: date | None, recs: list[tuple[date, Recommendation]]) -> Performance:
    upto = [r for r in rows if r.on <= as_of]
    flows = [r for r in upto if r.type in FLOW_TYPES]
    real_cash = sum((cash_change(r) for r in upto), Decimal(0))
    real = {h.isin: h.quantity for h in holdings(upto, as_of)}

    units = Decimal(0)
    priced = True
    for flow in flows:
        price = price_on(market, benchmark, flow.on)
        if price is None:
            priced = False
            break
        units += flow.amount / price
    bench_price = price_on(market, benchmark, as_of)

    paper = None
    if paper_since is not None:
        quantity, cash = paper_holdings(rows, market, paper_since, recs, as_of)
        paper = _value(market, quantity, as_of) + cash

    return Performance(
        contributions=sum((f.amount for f in flows), Decimal(0)),
        securities=_value(market, real, as_of), cash=real_cash,
        benchmark=units * bench_price if priced and bench_price is not None else None,
        paper=paper)
