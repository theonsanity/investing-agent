"""Layer 1 (fundamentals) and Layer 2 (trend), as decided for Phase 2:

- five axes x six pass/fail checks, 0-30 in total; a check without data is unknown and
  scores nothing, so `known` says how much of the score rests on data;
- the gate rules a stock out of buy suggestions when the total is under 12 or financial
  health under 2, and stays undecided with fewer than half of the checks known;
- the trend compares the price with its 50- and 200-day averages.

Sector comparisons use peers from the investor's own holdings and watchlist (at least
three) until the full universe arrives in Phase 4.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from statistics import median

from investing_agent.market import Fundamentals

AXES = ("value", "growth", "past", "health", "dividends")
GATE_TOTAL, GATE_HEALTH, STRONG = 12, 2, 18
MIN_PEERS = 3


@dataclass(frozen=True)
class Check:
    axis: str
    label: str
    passed: bool | None  # None: no data
    detail: str


@dataclass(frozen=True)
class Score:
    checks: list[Check]

    def axis(self, name: str) -> int:
        return sum(1 for c in self.checks if c.axis == name and c.passed)

    @property
    def total(self) -> int:
        return sum(1 for c in self.checks if c.passed)

    @property
    def known(self) -> int:
        return sum(1 for c in self.checks if c.passed is not None)

    @property
    def gate(self) -> str:
        if self.known < len(self.checks) / 2:
            return "not_enough_data"
        return "fail" if self.total < GATE_TOTAL or self.axis("health") < GATE_HEALTH else "pass"


@dataclass(frozen=True)
class Peers:
    """Sector medians from at least MIN_PEERS other companies; None otherwise."""
    pe: Decimal | None
    revenue_cagr: Decimal | None

    @staticmethod
    def of(company: Fundamentals, others: Sequence[Fundamentals]) -> Peers:
        same = [o for o in others if o.sector and o.sector == company.sector]
        pes = [o.pe for o in same if o.pe is not None and o.pe > 0]
        growth = [g for o in same if (g := revenue_cagr(o)) is not None]
        return Peers(Decimal(median(pes)) if len(pes) >= MIN_PEERS else None,
                     Decimal(median(growth)) if len(growth) >= MIN_PEERS else None)


def _last(values: Sequence[Decimal | None], back: int = 0) -> Decimal | None:
    present = [v for v in values]
    return present[-1 - back] if len(present) > back else None


def _cagr(first: Decimal | None, last: Decimal | None, years: int) -> Decimal | None:
    if first is None or last is None or first <= 0 or last <= 0 or years <= 0:
        return None
    return Decimal(float(last / first) ** (1 / years) - 1)


def revenue_cagr(f: Fundamentals) -> Decimal | None:
    revenue = f.series("revenue")
    return _cagr(_last(revenue, 3), _last(revenue), 3) if len(revenue) >= 4 else None


def _ratio(numerator: Decimal | None, denominator: Decimal | None) -> Decimal | None:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return numerator / denominator


def _pct(value: Decimal | None) -> str:
    return "no data" if value is None else f"{value * 100:.1f}%"


def _x(value: Decimal | None) -> str:
    return "no data" if value is None else f"{value:.1f}x"


def _check(axis: str, label: str, value: Decimal | None, test: Callable[[Decimal], bool],
           shown: Callable[[Decimal | None], str]) -> Check:
    return Check(axis, label, None if value is None else test(value), shown(value))


def score(f: Fundamentals | None, peers: Peers = Peers(None, None)) -> Score:
    if f is None:
        return Score([Check(axis, f"{axis} data", None, "no data")
                      for axis in AXES for _ in range(6)])
    s = f.series
    net_income, fcf, revenue, eps = (_last(s("net_income")), _last(s("free_cash_flow")),
                                     _last(s("revenue")), _last(s("eps")))
    margins = [_ratio(o, r) for o, r in zip(s("operating_income"), s("revenue"))]
    pe_average = (Decimal(sum(p for p in f.pe_history if p is not None))
                  / len([p for p in f.pe_history if p is not None])
                  if any(p is not None for p in f.pe_history) else None)
    p_fcf = (f.pe * net_income / fcf
             if f.pe is not None and net_income is not None and fcf and fcf > 0 else None)
    debt, cash, ebitda = _last(s("total_debt")), _last(s("cash")), _last(s("ebitda"))
    interest = _last(s("interest_expense"))
    def first_known(metric: str) -> tuple[int, Decimal] | None:
        """(years before the latest, value) of the oldest figure, if at least 2 years back."""
        values = s(metric)
        for i, v in enumerate(values):
            if v is not None and len(values) - 1 - i >= 2:
                return len(values) - 1 - i, v
        return None

    shares_start = first_known("shares")
    dilution = (_cagr(shares_start[1], _last(s("shares")), shares_start[0])
                if shares_start else None)
    debt_start = first_known("total_debt")
    dps = [f.dividends_per_share[y] for y in sorted(f.dividends_per_share)][-6:]
    dividends_paid = _last(s("dividends_paid"))
    pays = bool(dps) and dps[-1] > 0

    checks = [
        _check("value", "P/E below its 4-year average", _ratio(f.pe, pe_average),
               lambda r: r < 1, lambda r: "no data" if r is None
               else f"P/E {f.pe:.1f} vs average {pe_average:.1f}"),
        _check("value", "P/E below its sector median", _ratio(f.pe, peers.pe), lambda r: r < 1,
               lambda r: "fewer than 3 peers" if r is None else f"P/E {f.pe:.1f} vs {peers.pe:.1f}"),
        _check("value", "Price to free cash flow below 25", p_fcf, lambda v: v < 25, _x),
        _check("value", "PEG below 1.5", f.peg, lambda v: v < Decimal("1.5"), _x),
        _check("value", "EV/EBITDA below 15", f.ev_ebitda, lambda v: v < 15, _x),
        _check("value", "Price below the analysts' target", _ratio(f.price, f.target_price),
               lambda r: r < 1, lambda r: "no data" if r is None
               else f"{f.price:.2f} vs target {f.target_price:.2f}"),

        _check("growth", "Revenue growth next year above 8%", f.revenue_growth_next,
               lambda v: v > Decimal("0.08"), _pct),
        _check("growth", "EPS growth next year above 10%", f.eps_growth_next,
               lambda v: v > Decimal("0.10"), _pct),
        _check("growth", "Revenue growth over 3 years above 8% a year", revenue_cagr(f),
               lambda v: v > Decimal("0.08"), _pct),
        _check("growth", "EPS growth over 3 years above 10% a year",
               _cagr(_last(s("eps"), 3), eps, 3) if len(s("eps")) >= 4 else None,
               lambda v: v > Decimal("0.10"), _pct),
        _check("growth", "Revenue growing faster than its sector",
               None if peers.revenue_cagr is None or revenue_cagr(f) is None
               else revenue_cagr(f) - peers.revenue_cagr,  # type: ignore[operator]
               lambda v: v > 0, lambda v: "fewer than 3 peers" if v is None
               else f"{_pct(revenue_cagr(f))} vs {_pct(peers.revenue_cagr)}"),
        _check("growth", "Operating margin wider than 3 years ago",
               None if len(margins) < 4 or margins[-1] is None or margins[-4] is None
               else margins[-1] - margins[-4],
               lambda v: v > 0, lambda v: "no data" if v is None
               else f"{_pct(margins[-1])} vs {_pct(margins[-4])}"),

        _check("past", "EPS up on the year before",
               None if eps is None or _last(s("eps"), 1) is None else eps - _last(s("eps"), 1),  # type: ignore[operator]
               lambda v: v > 0, lambda v: "no data" if v is None else f"{eps} vs {_last(s('eps'), 1)}"),
        _check("past", "Return on equity above 15%", _ratio(net_income, _last(s("equity"))),
               lambda v: v > Decimal("0.15"), _pct),
        _check("past", "Return on invested capital above 10%",
               _ratio(net_income, _last(s("invested_capital"))), lambda v: v > Decimal("0.10"), _pct),
        _check("past", "Profitable in 4 of the last 5 years",
               None if not [v for v in s("net_income")[-5:] if v is not None]
               else Decimal(sum(1 for v in s("net_income")[-5:] if v is not None and v > 0)),
               lambda n: n >= min(4, len([v for v in s("net_income")[-5:] if v is not None])),
               lambda n: "no data" if n is None else f"{n} profitable years"),
        _check("past", "Operating margin above 15%", margins[-1] if margins else None,
               lambda v: v > Decimal("0.15"), _pct),
        _check("past", "Positive free cash flow 3 years running",
               None if len([v for v in s("free_cash_flow")[-3:] if v is not None]) < 3
               else min(v for v in s("free_cash_flow")[-3:] if v is not None),
               lambda v: v > 0, lambda v: "no data" if v is None else "yes" if v > 0 else "no"),

        _check("health", "Net debt below 2x EBITDA",
               None if debt is None or cash is None or not ebitda else (debt - cash) / ebitda,
               lambda v: v < 2, lambda v: "no data" if v is None else "net cash" if v < 0 else _x(v)),
        _check("health", "Current ratio above 1",
               _ratio(_last(s("current_assets")), _last(s("current_liabilities"))),
               lambda v: v > 1, lambda v: "no data" if v is None else f"{v:.2f}"),
        _check("health", "Interest cover above 5x",
               None if _last(s("operating_income")) is None
               else Decimal(999) if not interest else _last(s("operating_income")) / interest,  # type: ignore[operator]
               lambda v: v > 5, lambda v: "no data" if v is None
               else "no interest" if v == 999 else _x(v)),
        _check("health", "Debt lower than at the start of the period",
               None if debt_start is None or debt is None else debt - debt_start[1],
               lambda v: v < 0 or debt == 0, lambda v: "no data" if v is None
               or debt_start is None else f"{debt_start[1]:,.0f} → {debt:,.0f}"),
        _check("health", "Operating cash flow covers 20% of debt",
               None if debt is None or _last(s("operating_cash_flow")) is None
               else Decimal(999) if debt == 0 else _last(s("operating_cash_flow")) / debt,  # type: ignore[operator]
               lambda v: v > Decimal("0.2"), lambda v: "no data" if v is None
               else "no debt" if v == 999 else _pct(v)),
        _check("health", "Share count not diluted by over 3% a year", dilution,
               lambda v: v < Decimal("0.03"), _pct),

        Check("dividends", "Pays a dividend", pays if dps else None,
              f"{dps[-1]:.2f} per share" if pays else "no dividend"),
        _check("dividends", "Dividend yield above 1.5%", f.dividend_yield if pays else Decimal(0),
               lambda v: v > Decimal("0.015"), _pct),
        _check("dividends", "Payout below 70% of profit",
               _ratio(dividends_paid, net_income) if pays else None,
               lambda v: Decimal(0) <= v < Decimal("0.7"), _pct),
        _check("dividends", "Dividend covered by free cash flow",
               _ratio(dividends_paid, fcf) if pays and fcf and fcf > 0 else None,
               lambda v: v <= 1, _pct),
        Check("dividends", "No dividend cut in 5 years",
              all(b >= a * Decimal("0.95") for a, b in zip(dps, dps[1:])) if pays and len(dps) >= 2 else None,
              f"{len(dps)} years of history" if dps else "no dividend"),
        Check("dividends", "Dividend higher than 5 years ago",
              dps[-1] > dps[0] if pays and len(dps) >= 6 else None,
              f"{dps[0]:.2f} → {dps[-1]:.2f}" if len(dps) >= 2 else "no dividend"),
    ]
    if not pays:  # a company without a dividend fails the axis rather than lacking data
        checks = [replace_passed(c, False) if c.axis == "dividends" else c for c in checks]
    return Score(checks)


def replace_passed(check: Check, passed: bool) -> Check:
    return Check(check.axis, check.label, passed, check.detail)


def trend(closes: dict[date, Decimal]) -> str | None:
    """'up': price > 50-day > 200-day average; 'down': the reverse; else 'sideways'."""
    prices = [closes[d] for d in sorted(closes)]
    if len(prices) < 200:
        return None
    price, ma50, ma200 = prices[-1], sum(prices[-50:]) / 50, sum(prices[-200:]) / 200
    if price > ma50 > ma200:
        return "up"
    if price < ma50 < ma200:
        return "down"
    return "sideways"
