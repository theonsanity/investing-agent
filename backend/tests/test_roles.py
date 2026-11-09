"""Roles from the score and earnings history, the weekly role change, and auto themes."""

from decimal import Decimal

import pytest

from investing_agent.inputs import Profile, Role, thresholds
from investing_agent.market import Fundamentals
from investing_agent.roles import auto_profile, cyclical, next_role, propose, signal
from investing_agent.scores import Check, Score

AXES = ("value", "growth", "past", "health", "dividends")


def score(**points: int) -> Score:
    """A score with the given points per category (out of 6) and data for every check."""
    checks = []
    for axis in AXES:
        got = points.get(axis, 2)
        checks += [Check(axis, f"{axis} {n}", n < got, "") for n in range(6)]
    return Score(checks)


def company(*profit: int, revenue: tuple[int, ...] | None = None,
            industry: str | None = "Semiconductors",
            country: str | None = "United States") -> Fundamentals:
    """Operating profit per year (and revenue, steady by default)."""
    sales = revenue or tuple(1000 + 10 * n for n in range(len(profit)))
    return Fundamentals("Example", "Technology", list(range(2021, 2021 + len(profit))),
                        {"operating_income": [Decimal(v) for v in profit],
                         "revenue": [Decimal(v) for v in sales]},
                        industry=industry, country=country)


STEADY_EARNINGS = company(100, 110, 120, 130)


@pytest.mark.parametrize(("points", "earnings", "role"), [
    ({"health": 5, "past": 5, "growth": 4, "value": 3, "dividends": 3}, STEADY_EARNINGS,
     "Compounder"),  # total 20
    ({"health": 5, "past": 5, "growth": 4, "value": 3},
     company(100, 40, 120, 130, revenue=(1000, 700, 1100, 1200)), "Cyclical"),
    ({"health": 5, "past": 5, "growth": 4, "value": 3},
     company(100, -5, 120, 130, revenue=(1000, 800, 1100, 1200)), "Cyclical"),
    ({"health": 3, "past": 3, "growth": 5}, STEADY_EARNINGS, "Growth"),
    ({"health": 3, "past": 3, "growth": 2, "value": 5}, STEADY_EARNINGS, "Value"),
    ({"health": 3, "past": 3, "growth": 2, "value": 2}, STEADY_EARNINGS, "Steady"),
    ({"health": 1, "past": 5, "growth": 5, "value": 5}, STEADY_EARNINGS, "Speculative"),
    ({"health": 2, "past": 1, "growth": 1, "value": 1, "dividends": 0}, STEADY_EARNINGS,
     "Speculative"),  # total under 12: fails the quality gate
])
def test_roles_follow_the_score(points: dict[str, int], earnings: Fundamentals, role: str) -> None:
    assert propose(False, None, earnings, score(**points), thresholds()) == role


def test_etfs_flags_and_missing_data() -> None:
    limits = thresholds()
    flagged = Profile(theme="ai_infra", sub="gpu_cloud", country="US", speculative=True)
    assert propose(True, None, None, None, limits) == "ETF"
    assert propose(False, flagged, STEADY_EARNINGS, score(health=6), limits) == "Speculative"
    assert propose(False, None, None, None, limits) is None


def test_cyclical_means_sales_and_profit_falling_together() -> None:
    limits = thresholds()
    # SK Hynix 2023: revenue −27%, operating profit into a loss.
    assert cyclical(company(68, -77, 235, 472, revenue=(446, 328, 662, 971)), None, limits)
    # AppLovin 2023: revenue fell (a business sold) but profit rose.
    assert not cyclical(company(0, 8, 19, 42, revenue=(28, 18, 32, 55)), None, limits)
    # Palantir: early losses, then steady growth.
    assert not cyclical(company(-2, 1, 3, 14, revenue=(19, 22, 29, 45)), None, limits)
    # A one-off tax charge leaves operating profit alone (Broadcom 2024).
    assert not cyclical(company(148, 162, 135, 260), None, limits)


def test_memory_and_chip_equipment_are_cyclical_by_their_sub_theme() -> None:
    memory = Profile(theme="ai_infra", sub="memory", country="US")
    # Micron's four years start at the 2023 loss: the data alone sees only a boom.
    assert cyclical(company(-54, 13, 98, 993, revenue=(155, 251, 374, 1332)), memory,
                    thresholds())


def test_a_new_role_takes_over_after_four_weeks_in_a_row() -> None:
    limits = thresholds()
    state: tuple[Role | None, Role | None, int] = ("Growth", None, 0)
    for week in range(1, 4):
        state = next_role(*state, "Compounder", limits)
        assert state == ("Growth", "Compounder", week)
    assert next_role(*state, "Compounder", limits) == ("Compounder", None, 0)

    interrupted = next_role("Growth", "Compounder", 3, "Value", limits)
    assert interrupted == ("Growth", "Value", 1)
    assert next_role("Growth", "Compounder", 2, "Growth", limits) == ("Growth", None, 0)
    assert next_role(None, None, 0, "Steady", limits) == ("Steady", None, 0)


def test_the_valuation_signal() -> None:
    limits = thresholds()
    assert signal(Decimal(25), "up", limits).zone == "buy_zone"
    assert signal(Decimal(5), None, limits).zone == "fair"
    assert signal(Decimal(-3), None, limits).zone == "expensive"
    assert signal(None, "down", limits) .zone == "unknown"
    assert signal(Decimal(25), "down", limits).falling


def test_themes_come_from_the_industry_and_headquarters() -> None:
    chip = auto_profile(company(1, industry="Semiconductors", country="Taiwan"), "US8740391003")
    assert chip == Profile(theme="ai_infra", sub="semiconductors", country="TW")

    odd = auto_profile(company(1, industry="Leisure", country=None), "DE0001234567")
    assert odd == Profile(theme="technology", sub="leisure", country="DE")
    assert auto_profile(None, "US0000000000") is None
