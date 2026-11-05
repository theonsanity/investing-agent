"""Yahoo sometimes returns a row without a close: such a day is not a price."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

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


HYNIX_GDR = "US78392B1070"
NVIDIA_CDR = "CA67080A1093"


class ListedTicker:
    asked: list[str] = []

    def __init__(self, symbol: str) -> None:
        self.asked.append(symbol)

    def history(self, start: str, auto_adjust: bool) -> pd.DataFrame:
        return pd.DataFrame({"Close": [44.52]}, index=pd.to_datetime(["2026-11-04"]))


class Rates:
    """ECB rates per euro, by the currency named in the requested URL."""

    def __init__(self) -> None:
        self.urls: list[str] = []

    def __call__(self, url: str, timeout: int) -> SimpleNamespace:
        self.urls.append(url)
        rate = "1.59" if ".CAD.EUR." in url else "1.17"
        return SimpleNamespace(text=f"TIME_PERIOD,OBS_VALUE\n2026-11-04,{rate}\n")


@pytest.fixture
def rates(monkeypatch: pytest.MonkeyPatch) -> Rates:
    found = Rates()
    ListedTicker.asked = []
    monkeypatch.setattr(market_yahoo.yf, "Ticker", ListedTicker)
    monkeypatch.setattr(market_yahoo.requests, "get", found)
    return found


def close(market: YahooMarket, isin: str) -> Decimal:
    return market.daily_closes(isin, date(2026, 11, 1), date(2026, 11, 5))[date(2026, 11, 4)]


def test_the_hynix_gdr_is_priced_from_frankfurt_in_euros(rates: Rates) -> None:
    assert close(YahooMarket(), HYNIX_GDR) == Decimal("44.52")
    assert ListedTicker.asked == ["HY9H.F"]
    assert rates.urls == []


def test_the_nvidia_cdr_is_priced_from_toronto_converted_from_canadian_dollars(
        rates: Rates) -> None:
    assert close(YahooMarket(), NVIDIA_CDR) == Decimal("44.52") / Decimal("1.59")
    assert ListedTicker.asked == ["NVDA.TO"]


def test_a_fixed_listing_survives_what_the_universe_job_remembers(rates: Rates) -> None:
    market = YahooMarket()
    market.remember(HYNIX_GDR, ())
    assert close(market, HYNIX_GDR) == Decimal("44.52")


def test_a_us_listing_is_still_converted_from_dollars(rates: Rates) -> None:
    market = YahooMarket()
    market.remember("X", ("X",))
    assert close(market, "X") == Decimal("44.52") / Decimal("1.17")
