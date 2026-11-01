"""Yahoo sometimes returns a row without a close: such a day is not a price."""

from datetime import date
from decimal import Decimal

import pandas as pd
import pytest

from investing_agent import market_yahoo
from investing_agent.market_yahoo import YahooMarket


class Ticker:
    def __init__(self, symbol: str) -> None:
        pass

    def history(self, start: str, auto_adjust: bool) -> pd.DataFrame:
        days = pd.to_datetime(["2026-10-28", "2026-10-29", "2026-10-30"])
        return pd.DataFrame({"Close": [10.0, float("nan"), 12.0]}, index=days)


def test_a_day_without_a_close_is_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(market_yahoo.yf, "Ticker", Ticker)
    market = YahooMarket()
    market.remember("X", ("X.DE",))
    assert market.daily_closes("X", date(2026, 10, 1), date(2026, 10, 31)) == {
        date(2026, 10, 28): Decimal("10.0"), date(2026, 10, 30): Decimal("12.0")}
