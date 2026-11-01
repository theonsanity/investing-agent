"""Backtests of belief #1 (quality dips recover) and belief #2 (quality stocks that fall on
their results recover), as decided for Phase 4b. Always "indicative only": prices of delisted
companies are missing, so every group is flattered; compare with the control group, the same
stocks bought each January. The rules were fixed before any result was seen.

Quality uses the past and health checks of the real score, from SEC filings as known at the
time. The value and growth checks need old analyst estimates, which aren't available free."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict, deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

from investing_agent import scores
from investing_agent.market import Fundamentals

DIP = 0.20  # below the 52-week high
REARM = 0.10  # a new dip only once the price is back this close to the high
EARNINGS_DROP = 0.05
MIN_HISTORY = 200  # trading days before a dip counts
TREND_WAIT = timedelta(days=365)
QUALITY_AXES = ("past", "health")
MIN_KNOWN, STRONG, WEAK = 8, 8, 4  # of the 12 checks
MIN_CAP = 1e9  # EUR, at the time
MONTHS = {3: 91, 6: 183, 12: 365, 24: 730}  # calendar days
STALE = timedelta(days=10)  # a price older than this means the stock stopped trading
FILINGS_STALE = timedelta(days=548)  # nothing filed for 18 months: the company is gone
SLOTS, HOLD, CAPITAL = 20, timedelta(days=365), 70_000.0
FEE, SPREAD, TAX, FUND_EXEMPT = 0.99, 0.0015, 0.26375, 0.30  # Teilfreistellung for equity funds
CLOSE = time(16, 0)
NEW_YORK = ZoneInfo("America/New_York")

Facts = Mapping[str, Sequence[Mapping[str, Any]]]
CONCEPTS: dict[str, tuple[str, ...]] = {
    "revenue": ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
                "SalesRevenueNet"),
    "eps": ("EarningsPerShareDiluted",),
    "net_income": ("NetIncomeLoss",),
    "operating_income": ("OperatingIncomeLoss",),
    "depreciation": ("DepreciationDepletionAndAmortization", "DepreciationAndAmortization"),
    "interest_expense": ("InterestExpense", "InterestExpenseDebt"),
    "long_term_debt": ("LongTermDebt",),
    "debt_noncurrent": ("LongTermDebtNoncurrent",),
    "debt_current": ("LongTermDebtCurrent",),
    "cash": ("CashAndCashEquivalentsAtCarryingValue",),
    "current_assets": ("AssetsCurrent",),
    "current_liabilities": ("LiabilitiesCurrent",),
    "equity": ("StockholdersEquity",),
    "shares": ("WeightedAverageNumberOfDilutedSharesOutstanding",),
    "operating_cash_flow": ("NetCashProvidedByUsedInOperatingActivities",),
    "capex": ("PaymentsToAcquirePropertyPlantAndEquipment",),
    "dividends_paid": ("PaymentsOfDividends", "PaymentsOfDividendsCommonStock"),
}


class Prices:
    """Closing prices by day, in EUR including dividends."""

    def __init__(self, closes: Mapping[date, float]) -> None:
        self.days = sorted(closes)
        self.values = [closes[d] for d in self.days]

    def on(self, day: date) -> float | None:
        """The close on or just before that day; None if the stock wasn't trading then."""
        at = bisect_right(self.days, day) - 1
        return self.values[at] if at >= 0 and day - self.days[at] <= STALE else None


@dataclass(frozen=True)
class Entry:
    day: date
    price: float
    target: float  # the level the price fell from: back here is recovered
    sell_on: date | None = None  # otherwise held for a year


@dataclass(frozen=True)
class Outcome:
    day: date
    returns: dict[int, float]  # % by months held
    excess: dict[int, float]  # % against the benchmark
    recovered_after_days: int | None
    measured_24: bool = field(default=False)


def _figures(rows: Sequence[Mapping[str, Any]], as_of: date) -> dict[date, Decimal]:
    """Annual figures by fiscal year end, each as last filed on or before as_of."""
    found: dict[date, tuple[str, Decimal]] = {}
    for row in rows:
        if not str(row["form"]).startswith("10-K") or date.fromisoformat(row["filed"]) > as_of:
            continue
        end = date.fromisoformat(row["end"])
        if "start" in row and not 350 <= (end - date.fromisoformat(row["start"])).days <= 380:
            continue  # a quarter inside the annual report
        if end not in found or row["filed"] >= found[end][0]:
            found[end] = (row["filed"], Decimal(str(row["val"])))
    return {end: value for end, (_, value) in found.items()}


def known_at(facts: Facts, as_of: date, splits: Mapping[date, float]) -> Fundamentals | None:
    """What the annual reports filed so far said, with share counts adjusted for the splits
    since. None if there are none, or the company stopped reporting."""
    figures: dict[str, dict[date, Decimal]] = {}
    for metric, concepts in CONCEPTS.items():
        figures[metric] = {}
        for concept in reversed(concepts):  # the first concept wins
            figures[metric] |= _figures(facts.get(concept, ()), as_of)
    ends = sorted(set(figures["revenue"]) | set(figures["net_income"]))[-6:]
    if not ends or as_of - ends[-1] > FILINGS_STALE:
        return None

    def split_since(end: date) -> Decimal:
        factor = Decimal(1)
        for day, ratio in splits.items():
            if end < day <= as_of:
                factor *= Decimal(str(ratio))
        return factor

    def series(metric: str) -> list[Decimal | None]:
        return [figures[metric].get(end) for end in ends]

    def add(*values: Decimal | None) -> Decimal | None:
        return None if any(v is None for v in values) else sum((v for v in values if v is not None), Decimal(0))

    debt = [d if d is not None else add(n, c) for d, n, c in zip(
        series("long_term_debt"), series("debt_noncurrent"), series("debt_current"))]
    annual = {m: series(m) for m in CONCEPTS}
    annual["shares"] = [None if s is None else s * split_since(e)
                        for s, e in zip(series("shares"), ends)]
    annual["eps"] = [None if v is None else v / split_since(e)
                     for v, e in zip(series("eps"), ends)]
    annual["total_debt"] = debt
    annual["ebitda"] = [add(o, d) for o, d in zip(series("operating_income"),
                                                  series("depreciation"))]
    annual["free_cash_flow"] = [None if o is None or c is None else o - c for o, c in zip(
        series("operating_cash_flow"), series("capex"))]
    annual["invested_capital"] = [None if e is None or d is None or c is None else e + d - c
                                  for e, d, c in zip(series("equity"), debt, series("cash"))]
    return Fundamentals(name="", sector=None, years=[e.year for e in ends], annual=annual)


def quality(company: Fundamentals | None) -> str | None:
    """'strong', 'middle' or 'weak'; None with too few checks known."""
    checks = [c for c in scores.score(company).checks if c.axis in QUALITY_AXES]
    known = [c for c in checks if c.passed is not None]
    if company is None or len(known) < MIN_KNOWN:
        return None
    passed = sum(1 for c in known if c.passed)
    return "strong" if passed >= STRONG else "weak" if passed <= WEAK else "middle"


def market_cap(company: Fundamentals, price: float, as_of: date,
               splits: Mapping[date, float]) -> float | None:
    """Today's prices are adjusted for every later split, so the shares must be too."""
    shares = next((s for s in reversed(company.series("shares")) if s is not None), None)
    if shares is None:
        return None
    factor = 1.0
    for day, ratio in splits.items():
        if day > as_of:
            factor *= ratio
    return float(shares) * factor * price


def dips(prices: Prices) -> list[Entry]:
    """Each first close 20% or more below the 52-week high."""
    found: list[Entry] = []
    window: deque[tuple[date, float]] = deque()  # falling closes: the high is at the left
    armed = True
    for count, (day, close) in enumerate(zip(prices.days, prices.values), 1):
        while window and window[-1][1] <= close:
            window.pop()
        window.append((day, close))
        while day - window[0][0] > timedelta(days=365):
            window.popleft()
        high = window[0][1]
        if armed and count >= MIN_HISTORY and close <= high * (1 - DIP):
            found.append(Entry(day, close, high))
            armed = False
        elif close >= high * (1 - REARM):
            armed = True
    return found


def yearly(prices: Prices, start: date = date.min) -> list[Entry]:
    """The control group: bought on the first trading day of each year, from start."""
    found: list[Entry] = []
    for day, close in zip(prices.days, prices.values):
        if day >= start and (not found or day.year != found[-1].day.year):
            found.append(Entry(day, close, close, date(day.year + 1, 1, 1)))
    return found


def after_trend_turns(prices: Prices, dip: Entry) -> Entry | None:
    """The app's rule for a falling stock: buy when price > 50-day > 200-day average."""
    at = bisect_right(prices.days, dip.day)
    for i in range(max(at, MIN_HISTORY), len(prices.days)):
        if prices.days[i] - dip.day > TREND_WAIT:
            return None
        ma50 = sum(prices.values[i - 49:i + 1]) / 50
        ma200 = sum(prices.values[i - 199:i + 1]) / 200
        if prices.values[i] > ma50 > ma200:
            return Entry(prices.days[i], prices.values[i], dip.target)
    return None


def earnings_drops(prices: Prices, accepted: Iterable[datetime]) -> list[Entry]:
    """Results (filing time in UTC) followed by a fall of 5% or more in the first session that
    could react: the filing day, or the next one if it came after the US close."""
    found: list[Entry] = []
    for moment in accepted:
        local = moment.replace(tzinfo=UTC).astimezone(NEW_YORK)
        at = bisect_left(prices.days, local.date() + timedelta(days=local.time() >= CLOSE))
        if at == 0 or at >= len(prices.days):
            continue
        before, after = prices.values[at - 1], prices.values[at]
        if after <= before * (1 - EARNINGS_DROP):
            found.append(Entry(prices.days[at], after, before))
    return found


def outcome(entry: Entry, stock: Prices, benchmark: Prices) -> Outcome:
    returns: dict[int, float] = {}
    excess: dict[int, float] = {}
    start = benchmark.on(entry.day)
    for months, days in MONTHS.items():
        end_day = entry.day + timedelta(days=days)
        price, index = stock.on(end_day), benchmark.on(end_day)
        if price is None:
            continue
        returns[months] = (price / entry.price - 1) * 100
        if index is not None and start:
            excess[months] = returns[months] - (index / start - 1) * 100
    recovered = None
    at = bisect_right(stock.days, entry.day)
    for day, close in zip(stock.days[at:], stock.values[at:]):
        if (day - entry.day).days > MONTHS[24]:
            break
        if close >= entry.target:
            recovered = (day - entry.day).days
            break
    measured = stock.on(entry.day + timedelta(days=MONTHS[24])) is not None
    return Outcome(entry.day, returns, excess, recovered, measured)


def summary(outcomes: Sequence[Outcome]) -> dict[str, Any]:
    months: dict[str, dict[str, float | int]] = {}
    for held in MONTHS:
        excess = sorted(o.excess[held] for o in outcomes if held in o.excess)
        if not excess:
            continue
        months[str(held)] = {
            "events": len(excess),
            "median_return": round(median(o.returns[held] for o in outcomes
                                          if held in o.excess), 1),
            "median_excess": round(median(excess), 1),
            "beat_benchmark": round(sum(1 for e in excess if e > 0) / len(excess) * 100, 1),
            "worst_tenth": round(excess[len(excess) // 10], 1)}
    measured = [o for o in outcomes if o.measured_24]
    recovery = [o.recovered_after_days for o in measured if o.recovered_after_days is not None]

    def recovered_within(days: int) -> float | None:
        if not measured:
            return None
        return round(sum(1 for r in recovery if r <= days) / len(measured) * 100, 1)

    years: dict[int, list[float]] = defaultdict(list)
    for o in outcomes:
        if 12 in o.excess:
            years[o.day.year].append(o.excess[12])
    return {"events": len(outcomes), "months": months,
            "recovered_12m": recovered_within(MONTHS[12]),
            "recovered_24m": recovered_within(MONTHS[24]),
            "median_days_to_recover": int(median(recovery)) if recovery else None,
            "by_year": {str(y): round(median(v), 1) for y, v in sorted(years.items())}}


def _taxed(gain: float, pot: float) -> tuple[float, float]:
    """(tax, losses left to carry forward) for one year's realised gain."""
    net = gain - pot
    return (net * TAX, 0.0) if net > 0 else (0.0, -net)


def tax_on_gains(by_year: Mapping[int, float]) -> float:
    tax, pot = 0.0, 0.0
    for year in sorted(by_year):
        due, pot = _taxed(by_year[year], pot)
        tax += due
    return tax


def _max_drawdown(values: Iterable[float]) -> float:
    peak, worst = 0.0, 0.0
    for value in values:
        peak = max(peak, value)
        worst = min(worst, value / peak - 1)
    return round(worst * 100, 1)


@dataclass
class _Holding:
    ticker: str
    shares: float
    cost: float
    sell_on: date


def _run(entries: Sequence[tuple[str, Entry]], stocks: Mapping[str, Prices], benchmark: Prices,
         capital: float, slots: int, taxed: bool) -> dict[str, Any]:
    pending = sorted(entries, key=lambda e: e[1].day)
    cash, pot, year_gain, sold, trades = capital, 0.0, 0.0, 0.0, 0
    open_: list[_Holding] = []
    curve: list[float] = []
    invested: list[float] = []
    next_entry = 0

    def worth(holding: _Holding, day: date) -> float:
        prices = stocks[holding.ticker]
        return holding.shares * (prices.on(day) or prices.values[-1])

    def sell(holding: _Holding, day: date) -> None:
        nonlocal cash, year_gain, sold, trades
        value = worth(holding, day)
        proceeds = value * (1 - SPREAD) - FEE
        cash += proceeds
        year_gain += proceeds - holding.cost
        sold += value
        trades += 1
        open_.remove(holding)

    def pay_tax() -> None:
        nonlocal cash, pot, year_gain
        due, pot = _taxed(year_gain, pot)
        year_gain = 0.0
        if taxed:
            cash -= due

    previous = benchmark.days[0]
    for day in benchmark.days:
        if day.year != previous.year:
            pay_tax()
        previous = day
        for holding in list(open_):
            prices = stocks[holding.ticker]
            if day >= holding.sell_on or prices.on(day) is None:
                sell(holding, day)
        while next_entry < len(pending) and pending[next_entry][1].day <= day:
            ticker, entry = pending[next_entry]
            next_entry += 1
            price = stocks[ticker].on(day)
            if (price is None or len(open_) >= slots or day - entry.day > STALE
                    or any(h.ticker == ticker for h in open_)):
                continue
            equity = cash + sum(worth(h, day) for h in open_)
            amount = min(equity / slots, cash)
            spend = amount * (1 - SPREAD) - FEE
            if spend <= 0:
                continue
            cash -= amount
            open_.append(_Holding(ticker, spend / price, amount, entry.sell_on or day + HOLD))
            trades += 1
        held = sum(worth(h, day) for h in open_)
        curve.append(cash + held)
        invested.append(held / curve[-1] * 100 if curve[-1] > 0 else 0)
    for holding in list(open_):
        sell(holding, benchmark.days[-1])
    pay_tax()
    return {"end": cash, "curve": curve, "sold": sold, "trades": trades,
            "invested": sum(invested) / len(invested) if invested else 0.0}


def _cagr(start: float, end: float, years: float) -> float:
    return round(((end / start) ** (1 / years) - 1) * 100, 2) if years > 0 and end > 0 else 0.0


def simulate(entries: Sequence[tuple[str, Entry]], stocks: Mapping[str, Prices],
             benchmark: Prices, capital: float = CAPITAL, slots: int = SLOTS) -> dict[str, Any]:
    """Buy each event while a slot is free, sell after a year: return next to fees, tax,
    turnover and drawdown, against buying the benchmark once. Uninvested cash earns nothing."""
    before = _run(entries, stocks, benchmark, capital, slots, taxed=False)
    after = _run(entries, stocks, benchmark, capital, slots, taxed=True)
    years = (benchmark.days[-1] - benchmark.days[0]).days / 365
    first, last = benchmark.values[0], benchmark.values[-1]
    fund_end = capital * last / first
    fund_tax = max(0.0, fund_end - capital) * (1 - FUND_EXEMPT) * TAX
    average = sum(before["curve"]) / len(before["curve"])
    cagr, cagr_after = _cagr(capital, before["end"], years), _cagr(capital, after["end"], years)
    return {"years": round(years, 1),
            "end_value": round(before["end"], 2),
            "end_value_after_tax": round(after["end"], 2),
            "cagr": cagr,
            "cagr_after_tax": cagr_after,
            "benchmark_cagr": _cagr(capital, fund_end, years),
            "benchmark_cagr_after_tax": _cagr(capital, fund_end - fund_tax, years),
            "tax_drag_pct_a_year": round(cagr - cagr_after, 2),
            "turnover": round(before["sold"] / years / average * 100, 1) if years else 0.0,
            "trades_per_year": round(before["trades"] / years, 2) if years else 0.0,
            "average_invested": round(before["invested"], 1),
            "max_drawdown": _max_drawdown(before["curve"]),
            "benchmark_max_drawdown": _max_drawdown(benchmark.values)}
