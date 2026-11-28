"""The signal: Strong Buy, Buy, Hold, Sell or Strong Sell for any scored stock.

Built like the published multi-factor ratings (Seeking Alpha Quant Ratings, Schwab Equity
Ratings, Stock Rover): three factors are weighted into one number, which maps to a five-step
scale, and one very bad factor caps the result.

- Quality: the 30-point score (quality gate included)
- Valuation: the discount to fair value (SWS's, else the analysts' target)
- Trend: the price against its 50- and 200-day averages

A valuation-and-quality view, not advice: it says how attractive a stock looks now, so a held
stock rated Sell is a stock to look at again, not one to sell blindly.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

Signal = Literal["strong_buy", "buy", "hold", "sell", "strong_sell"]
LABELS: dict[Signal, str] = {"strong_buy": "Strong Buy", "buy": "Buy", "hold": "Hold",
                             "sell": "Sell", "strong_sell": "Strong Sell"}
ORDER: dict[Signal, int] = {"strong_buy": 4, "buy": 3, "hold": 2, "sell": 1, "strong_sell": 0}


def quality_points(total: int) -> int:
    return 2 if total >= 22 else 1 if total >= 18 else 0 if total >= 12 else -2


def valuation_points(discount_pct: Decimal | None) -> int:
    """Points for the discount to fair value; no figure counts as neutral."""
    if discount_pct is None:
        return 0
    if discount_pct >= 20:
        return 2
    if discount_pct >= 10:
        return 1
    if discount_pct >= 0:
        return 0
    return -1 if discount_pct >= -10 else -2


def trend_points(trend: str | None) -> int:
    return 1 if trend == "up" else -1 if trend == "down" else 0


def signal(total: int, gate: str, trend: str | None, discount_pct: Decimal | None
           ) -> tuple[Signal | None, int, list[str]]:
    """(signal, points from -5 to +5, the reasons). No signal without enough data. Caps: a
    stock failing the quality gate is never better than Hold; one in a downtrend never better
    than Buy; Strong Buy needs the gate passed and a price below fair value."""
    if gate == "not_enough_data":
        return None, 0, ["not enough company data"]
    points = quality_points(total) + valuation_points(discount_pct) + trend_points(trend)
    result: Signal = ("strong_buy" if points >= 4 else "buy" if points >= 2
                      else "hold" if points >= -1 else "sell" if points >= -3 else "strong_sell")
    reasons = [f"score {total}/30"]
    if discount_pct is not None:
        reasons.append(f"{abs(discount_pct):.0f}% {'below' if discount_pct >= 0 else 'above'} fair value")
    if trend:
        reasons.append({"up": "uptrend", "down": "downtrend", "sideways": "sideways"}[trend])
    if gate == "fail" and ORDER[result] > ORDER["hold"]:
        result = "hold"
        reasons.append("capped at Hold: fails the quality gate")
    if trend == "down" and ORDER[result] > ORDER["buy"]:
        result = "buy"
        reasons.append("capped at Buy: the trend is falling")
    if result == "strong_buy" and (discount_pct is None or discount_pct < 0):
        result = "buy"
        reasons.append("capped at Buy: not below fair value")
    return result, points, reasons
