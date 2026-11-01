"""Phase 5: the annual review and the running cost. Every 12 months the paper portfolio is
compared with the same money in the benchmark ETF over the same period, after fees, tax as if
both were sold on the last day, and the agent's running cost. Dividends are left out on both
sides: the benchmark ETF reinvests them in its price, so this slightly favours the benchmark."""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any, Literal, Protocol

from investing_agent import alerts, journal, tax
from investing_agent.mail import Email
from investing_agent.market import MarketData
from investing_agent.scalable import FLOW_TYPES, BrokerRow, asset_class, readable_names

TRADE_FEE = Decimal("0.99")
TAX_RATE = tax.KAPEST_RATE * (1 + tax.SOLI_RATE)
LEVEL = Decimal(1)  # within this many points a year counts as level
COST_TARGET, COST_CAP = Decimal("0.5"), Decimal(1)  # % of the portfolio a year
CENT = Decimal("0.01")

Verdict = Literal["ahead", "level", "behind"]


class RunningCosts(Protocol):
    def monthly(self, start: date, end: date) -> dict[date, Decimal] | None:
        """EUR by first day of the month, for the months in [start, end); None on failure."""
        ...


def add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    year, month = index // 12, index % 12 + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def year_of_costs(costs: Mapping[date, Decimal], today: date) -> Decimal | None:
    """The finished months of the last year, scaled to twelve; None without any."""
    this_month = today.replace(day=1)
    finished = [v for m, v in costs.items() if add_months(this_month, -12) <= m < this_month]
    return sum(finished, Decimal(0)) / len(finished) * 12 if finished else None


def cost_status(pct: Decimal | None) -> str | None:
    if pct is None:
        return None
    return ("above cap" if pct > COST_CAP else "above target" if pct > COST_TARGET
            else "within target")


def verdict_of(gap_pct: Decimal) -> Verdict:
    return "ahead" if gap_pct > LEVEL else "behind" if gap_pct < -LEVEL else "level"


def _tax_on(taxable: Decimal) -> Decimal:
    return max(taxable, Decimal(0)) * TAX_RATE


def _side(value: Decimal, fees: Decimal, tax_due: Decimal) -> dict[str, str]:
    return {name: str(amount.quantize(CENT)) for name, amount in (
        ("value", value), ("fees", fees), ("tax", tax_due), ("after", value - fees - tax_due))}


def build(rows: list[BrokerRow], market: MarketData, benchmark: str, since: date, start: date,
          end: date, recs: list[tuple[date, journal.Recommendation]],
          costs: Mapping[date, Decimal], fee: Decimal, previous: str | None) -> dict[str, Any] | None:
    """The review of [start, end]; None until the benchmark has prices for it."""
    first_price = journal.price_on(market, benchmark, start)
    last_price = journal.price_on(market, benchmark, end)
    if first_price is None or last_price is None:
        return None
    flows = [r for r in rows if r.type in FLOW_TYPES and start < r.on <= end]
    days = (end - start).days

    held_then, cash_then = journal.paper_holdings(rows, market, since, recs, start)
    held_now, cash_now = journal.paper_holdings(rows, market, since, recs, end)
    worth_then = {i: q * (journal.price_on(market, i, start) or Decimal(0))
                  for i, q in held_then.items()}
    worth_now = {i: q * (journal.price_on(market, i, end) or Decimal(0))
                 for i, q in held_now.items()}
    capital_then = sum(worth_then.values(), Decimal(0)) + cash_then
    paper_value = sum(worth_now.values(), Decimal(0)) + cash_now

    gains = {i: worth_now.get(i, Decimal(0)) - worth_then.get(i, Decimal(0))
             for i in worth_then.keys() | worth_now.keys()}
    trades = 0
    for on, rec in recs:
        trades += start <= on < end
        price = journal.price_on(market, rec.isin, on)
        if not start < on <= end or price is None:
            continue
        if rec.side == "buy" and rec.amount:
            gains[rec.isin] = gains.get(rec.isin, Decimal(0)) - rec.amount
        elif rec.side == "sell" and rec.shares:
            gains[rec.isin] = gains.get(rec.isin, Decimal(0)) + rec.shares * price
    names = readable_names(rows)
    paper_fees = trades * fee
    taxable = sum((gain * (1 - asset_class(i, names.get(i, "")).teilfreistellung)
                   for i, gain in gains.items()), Decimal(0)) - paper_fees
    paper = _side(paper_value, paper_fees, _tax_on(taxable))

    units = capital_then / first_price
    weighted = capital_then
    for flow in flows:
        price = journal.price_on(market, benchmark, flow.on)
        if price is None:
            return None
        units += flow.amount / price
        weighted += flow.amount * Decimal((end - flow.on).days) / days
    fund_value = units * last_price
    fund_fees = len(flows) * fee
    gain = fund_value - capital_then - sum((f.amount for f in flows), Decimal(0))
    fund = _side(fund_value, fund_fees,
                 _tax_on(gain * (1 - tax.AssetClass.EQUITY_ETF.teilfreistellung) - fund_fees))

    cost = sum((v for m, v in costs.items() if start <= m < end), Decimal(0))
    gap = Decimal(paper["after"]) - cost - Decimal(fund["after"])
    gap_pct = gap / weighted * 100 * Decimal(365) / days if weighted else Decimal(0)
    verdict = verdict_of(gap_pct.quantize(CENT))
    return {"start": start.isoformat(), "end": end.isoformat(), "paper": paper, "benchmark": fund,
            "running_cost": str(cost.quantize(CENT)), "gap": str(gap.quantize(CENT)),
            "gap_pct": str(gap_pct.quantize(CENT)), "verdict": verdict,
            "recommend_switch_off": verdict == "behind" and previous == "behind"}


ACTIONS = {"ahead": "Keep the agent's picks and timing; expanding them can be considered.",
           "level": "Keep running, with no increase in costs.",
           "behind": "Keep running for now: picks and timing switch off only after two reviews "
                     "in a row behind."}


def email(r: dict[str, Any], label: str) -> Email:
    points = abs(Decimal(r["gap_pct"]))
    head = (f"level with {label}" if r["verdict"] == "level"
            else f"{points} points a year {r['verdict']} {label}")
    action = ("Behind for the second review in a row: the rule says to switch off picks and "
              "timing and keep the co-pilot. Nothing changes until you decide on the Journal "
              "screen." if r["recommend_switch_off"] else ACTIONS[r["verdict"]])

    def side(name: str, s: dict[str, str]) -> str:
        return (f"{name}: €{Decimal(s['value']):,.2f}, less fees €{Decimal(s['fees']):,.2f} and "
                f"tax €{Decimal(s['tax']):,.2f} = €{Decimal(s['after']):,.2f}")

    body = "\n".join((
        f"{r['start']} to {r['end']}.", "",
        side("Following the agent", r["paper"]), side(label, r["benchmark"]),
        f"Running cost of the agent: €{Decimal(r['running_cost']):,.2f}",
        f"Difference: €{Decimal(r['gap']):,.2f} ({r['gap_pct']} points a year)", "",
        action))
    return Email(f"Annual review: the agent is {head}", body + alerts.DISCLAIMER)
