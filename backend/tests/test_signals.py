"""The signal: quality, valuation and trend weighted into Strong Buy … Strong Sell, with caps."""

from decimal import Decimal as D

from investing_agent.signals import signal


def test_a_strong_cheap_rising_stock_is_a_strong_buy() -> None:
    label, points, _ = signal(26, "pass", "up", D("25"))
    assert (label, points) == ("strong_buy", 5)


def test_a_good_stock_without_a_fair_value_is_a_buy() -> None:
    assert signal(23, "pass", "up", None)[0] == "buy"  # 2 + 0 + 1


def test_a_middling_stock_is_a_hold() -> None:
    assert signal(15, "pass", "sideways", D("5"))[0] == "hold"


def test_an_expensive_falling_stock_is_a_sell() -> None:
    assert signal(15, "pass", "down", D("-15"))[0] == "sell"  # 0 - 2 - 1


def test_a_weak_expensive_falling_stock_is_a_strong_sell() -> None:
    assert signal(8, "fail", "down", D("-20"))[0] == "strong_sell"  # -2 - 2 - 1


def test_failing_the_quality_gate_caps_the_signal_at_hold() -> None:
    label, _, reasons = signal(26, "fail", "up", D("30"))  # high total, but health failed
    assert label == "hold" and any("quality gate" in r for r in reasons)


def test_a_downtrend_caps_the_signal_at_buy() -> None:
    label, _, reasons = signal(28, "pass", "down", D("30"))  # 2 + 2 - 1 = 3
    assert label == "buy"
    label, _, _ = signal(28, "pass", "up", D("30"))
    assert label == "strong_buy"
    assert not any("capped" in r for r in reasons)


def test_strong_buy_needs_a_price_below_fair_value() -> None:
    assert signal(28, "pass", "up", None)[0] == "buy"  # 2 + 0 + 1 = 3, no cap needed
    assert signal(28, "pass", "up", D("-1"))[0] == "buy"


def test_without_enough_data_there_is_no_signal() -> None:
    assert signal(0, "not_enough_data", None, None)[0] is None
