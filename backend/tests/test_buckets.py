"""Bucket classifier: the spec's Phase 2 cases."""

from datetime import date
from decimal import Decimal

import pytest

from investing_agent.book import Sws
from investing_agent.buckets import classify
from investing_agent.inputs import Profile, SwsRow, thresholds


def sws(discount: str, growth: str, health: int | None = None,
        profitable: bool | None = None) -> Sws:
    return Sws(date(2026, 10, 1), Decimal(discount), Decimal(growth), health_score=health,
               profitable=profitable)


@pytest.mark.parametrize(("name", "discount", "growth", "bucket"), [
    ("CLS", "33.5", "35.8", "Prime"),
    ("NVDA", "25", "26.7", "GrowthCompounder"),
    ("AMZN", "44.4", "6.8", "DeepValue"),
    ("APP", "54.1", "19.5", "DeepValue"),  # gap zone, discount over 30
    ("LLY", "29.9", "17.0", "CoreHold"),  # gap zone, discount up to 30
    ("MSFT", "-6", "14.1", "CoreHold"),
])
def test_spec_cases(name: str, discount: str, growth: str, bucket: str) -> None:
    assert classify(False, None, sws(discount, growth), thresholds()) == bucket, name


def test_decimal_input_is_read_as_a_percentage() -> None:
    row = SwsRow(ticker="CLS", discount_pct=Decimal("0.335"), growth_pct=Decimal("0.358"))
    found = Sws(date(2026, 10, 1), row.discount_pct, row.growth_pct)

    assert classify(False, None, found, thresholds()) == "Prime"


def test_speculative_comes_first() -> None:
    limits = thresholds()
    flagged = Profile(theme="ai_infra", sub="gpu_cloud", country="US", speculative=True)

    assert classify(False, flagged, sws("40", "40"), limits) == "Speculative"
    assert classify(False, None, sws("40", "40", health=2, profitable=False), limits) == "Speculative"
    assert classify(False, None, sws("40", "40", health=2, profitable=True), limits) == "Prime"
    assert classify(False, None, sws("40", "40", health=3, profitable=False), limits) == "Prime"


def test_etfs_and_missing_numbers() -> None:
    assert classify(True, None, None, thresholds()) == "ETF"
    assert classify(False, None, None, thresholds()) is None
