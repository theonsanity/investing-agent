"""Monthly plan for new cash. Rule-based until fundamentals scores exist (Phase 2):
it decides the ETF / stock split and which holdings are fine to add to, not new picks.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, Decimal

from investing_agent import tax
from investing_agent.risk import RiskView
from investing_agent.scalable import BrokerRow, tax_transactions
from investing_agent.tax import AssetClass

WARNING_SHIFT = Decimal(25)  # ETF share points added per kind of warning
BROAD_ETF_WORDS = ("world", "all country", "acwi", "ftse all-world")  # global, diversified
CONCENTRATION = ("position_limit", "sector_limit")


@dataclass(frozen=True)
class Trim:
    name: str
    shares: Decimal
    proceeds: Decimal
    tax_due: Decimal
    net_proceeds: Decimal


@dataclass(frozen=True)
class Plan:
    etf: Decimal
    stocks: Decimal
    etf_target: str
    eligible_stocks: list[str]
    trims: list[Trim]
    reasons: list[str]


def monthly(amount: Decimal, view: RiskView, rows: list[BrokerRow], position_limit: Decimal,
            allowance: Decimal, benchmark: str, as_of: date, picks_off: bool = False) -> Plan:
    etfs = [p for p in view.positions if p.asset is not AssetClass.STOCK and p.value]
    etf_weight = sum((p.weight or Decimal(0) for p in etfs), Decimal(0))
    reasons = [f"ETFs are {etf_weight:.1f}% of the portfolio today; new cash keeps that mix."]
    share = etf_weight
    kinds = {w.kind for w in view.warnings}
    if kinds & set(CONCENTRATION):
        share += WARNING_SHIFT
        flagged = ", ".join(w.subject for w in view.warnings if w.kind in CONCENTRATION)
        reasons.append(f"+{WARNING_SHIFT:.0f} points to ETFs: concentration in {flagged}.")
    if "drawdown_warning" in kinds:
        share += WARNING_SHIFT
        reasons.append(f"+{WARNING_SHIFT:.0f} points to ETFs: portfolio is "
                       f"{view.drawdown:.1f}% below its peak.")
    if view.defensive:
        share = Decimal(100)
        reasons.append(f"Defensive mode: portfolio is {view.drawdown:.1f}% below its peak, "
                       "so all new cash goes to the ETF.")
    if picks_off:
        share = Decimal(100)
        reasons.append("Stock picks are switched off after the annual review, "
                       "so all new cash goes to the ETF.")
    share = min(share, Decimal(100))
    etf = (amount * share / 100).quantize(Decimal("0.01"))

    blocked = {w.subject for w in view.warnings
               if w.kind in ("position_limit", "thesis_check", "sector_limit")}
    eligible = sorted(p.name for p in view.positions
                      if p.asset is AssetClass.STOCK and p.value is not None
                      and p.name not in blocked and p.sector not in blocked)
    if picks_off:
        eligible = []
    # New ETF money goes to the benchmark or a broad world ETF already held, not a sector ETF.
    broad = [p for p in etfs if p.isin == benchmark
             or any(word in p.name.lower() for word in BROAD_ETF_WORDS)]
    target = max(broad, key=lambda p: p.value or Decimal(0), default=None)

    trims = []
    events = tax_transactions(rows)
    for p in view.positions:
        if p.asset is not AssetClass.STOCK or not p.value or (p.weight or 0) <= position_limit:
            continue
        # The new cash dilutes the position too, so only trim what it can't fix.
        price = p.value / p.quantity
        excess = p.value - (view.total_value + amount) * position_limit / 100
        if excess <= 0:
            continue
        shares = min((excess / price).to_integral_value(rounding=ROUND_CEILING), p.quantity)
        sale = tax.simulate_sale(events, p.isin, shares, price, as_of, allowance=allowance)
        trims.append(Trim(p.name, shares, shares * price, sale.tax_due, sale.net_proceeds))
    return Plan(etf, amount - etf, target.name if target else benchmark,
                eligible, trims, reasons)
