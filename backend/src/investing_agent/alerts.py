"""Price alerts: an email each time a holding moves another full step (default 10%) from my
average buy price or the previous close. The app adds the analyst's view to each email."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal

from investing_agent.analyst import MoveView
from investing_agent.mail import Email
from investing_agent.market import MarketData, close_on_or_before
from investing_agent.scalable import BrokerRow, holdings, tax_transactions
from investing_agent.tax import average_cost

RECENT = timedelta(days=7)


@dataclass(frozen=True)
class Alert:
    isin: str
    step: int  # whole thresholds away from the reference; sign = direction
    email: Email
    name: str = ""
    move: Decimal = Decimal(0)  # % from the reference
    reference: str = ""
    price: Decimal = Decimal(0)
    shares: Decimal = Decimal(0)


BUY_PRICE, PREVIOUS_CLOSE = "buy_price", "previous_close"
REFERENCE_TEXT = {BUY_PRICE: "from your buy price", PREVIOUS_CLOSE: "since the previous close"}


def check(rows: list[BrokerRow], market: MarketData, last_steps: dict[str, int],
          thresholds: dict[str, Decimal], default_threshold: Decimal, reference: str,
          today: date) -> tuple[list[Alert], dict[str, int]]:
    """Alerts for holdings that reached a new step, and the step to remember per holding.

    A step is alerted once; it re-arms only when the price comes back within half a step
    of the reference, so hovering around a line or falling back to a lower step is quiet.
    Raises ValueError when the imported history is incomplete (a sell without its buy).
    """
    cost = average_cost(tax_transactions(rows)) if reference == BUY_PRICE else {}
    alerts, steps = [], {}
    for h in holdings(rows, today):
        steps[h.isin] = last = last_steps.get(h.isin, 0)
        closes = market.daily_closes(h.isin, today - 2 * RECENT, today)
        price = close_on_or_before(closes, today, RECENT)
        if reference == BUY_PRICE:
            base = cost.get(h.isin)
        else:
            latest = max((d for d in closes if d <= today), default=None)
            base = None if latest is None else close_on_or_before(
                closes, latest - timedelta(days=1), RECENT)
        if price is None or not base:
            continue  # keep the remembered step until a price arrives
        threshold = thresholds.get(h.isin, default_threshold)
        move = (price / base - 1) * 100
        step = int((move / threshold).to_integral_value(rounding=ROUND_DOWN))
        if abs(move) < threshold / 2:
            steps[h.isin] = 0
        elif step != 0 and (step * last < 0 or abs(step) > abs(last)):
            steps[h.isin] = step
            direction = "up" if move > 0 else "down"
            alerts.append(Alert(h.isin, step, Email(
                f"{h.name} is {direction} {abs(move):.1f}% {REFERENCE_TEXT[reference]}",
                f"{h.name} ({h.isin}) closed at {price:.2f} EUR on {today}.\n"
                f"Reference: {base:.2f} EUR ({REFERENCE_TEXT[reference]}); "
                f"you hold {h.quantity.normalize():f} shares.\n"
                f"Alert step: every {threshold:.0f}%."),
                h.name, move, REFERENCE_TEXT[reference], price, h.quantity))
    return alerts, steps


MAX_SEPARATE = 3  # more alerts than this in one run arrive as a single email


def emails(found: list[Alert], note: str = "") -> list[Email]:
    """One email per alert, or one combined email when many arrive at once
    (the first run over a whole portfolio, or a market-wide move)."""
    if len(found) <= MAX_SEPARATE:
        return [Email(a.email.subject, a.email.body + note) for a in found]
    lines = "\n".join(f"- {a.email.subject}" for a in found)
    return [Email(f"{len(found)} price alerts", lines + note)]


DISCLAIMER = "\n\nNot financial advice: suggestions only, you decide."


def with_view(alert: Alert, view: MoveView | None, tax_line: str) -> Alert:
    """The alert email with the analyst's view (or a note that there is none) and the tax."""
    if view is None:
        analysis = "\n\nNo analysis available this time."
    else:
        analysis = (f"\n\nWhy: {view.why}\n"
                    f"Thesis: {view.thesis}. Suggestion: {view.action}. {view.reason}\n"
                    f"Risk to watch: {view.risk}")
    body = alert.email.body + analysis + f"\n{tax_line}" + DISCLAIMER
    return Alert(alert.isin, alert.step, Email(alert.email.subject, body), alert.name,
                 alert.move, alert.reference, alert.price, alert.shares)
