"""Bucket inputs estimated from Yahoo for stocks without SWS numbers."""

from datetime import date, timedelta
from decimal import Decimal

from investing_agent.book import estimate, weekly_vol
from investing_agent.buckets import classify
from investing_agent.inputs import thresholds
from investing_agent.market import Fundamentals

AS_OF = date(2026, 11, 9)


def alternating(move: str, weeks: int = 52) -> dict[date, Decimal]:
    """Weekly closes going up and down by `move` (a fraction) in turn."""
    closes, price = {}, Decimal(100)
    for n in range(weeks):
        price *= 1 + Decimal(move) * (1 if n % 2 else -1)
        closes[AS_OF - timedelta(weeks=weeks - n)] = price
    return closes


def test_weekly_volatility_is_the_spread_of_weekly_returns() -> None:
    calm, wild = weekly_vol(alternating("0.02")), weekly_vol(alternating("0.10"))
    assert calm is not None and wild is not None
    assert Decimal(1.5) < calm < Decimal(3) and Decimal(9) < wild < Decimal(13)
    assert weekly_vol(alternating("0.02", weeks=10)) is None  # too short to tell


def company(price: str, target: str | None, eps_growth: str | None,
            net_income: str = "100") -> Fundamentals:
    return Fundamentals("Example", "Technology", [2025], {"net_income": [Decimal(net_income)]},
                        price=Decimal(price), target_price=Decimal(target) if target else None,
                        eps_growth_next=Decimal(eps_growth) if eps_growth else None)


def test_a_cheap_fast_grower_is_estimated_prime() -> None:
    found = estimate(company("60", "100", "0.30"), alternating("0.03"), AS_OF)

    assert found is not None
    assert (found.discount_pct, found.growth_pct, found.source) == (Decimal(40), Decimal(30), "Yahoo")
    assert found.profitable is True
    assert classify(False, None, found, thresholds()) == "Prime"


def test_no_estimate_without_a_target_or_a_forecast() -> None:
    assert estimate(company("60", None, "0.3"), {}, AS_OF) is None
    assert estimate(company("60", "100", None), {}, AS_OF) is None
    assert estimate(None, {}, AS_OF) is None
