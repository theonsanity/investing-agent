"""Weekly briefing (Phase 3d): the week in one email on Saturday morning, and on the dashboard.
The app gathers the figures; this module words them."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from investing_agent import alerts, earnings
from investing_agent.analyst import WeeklyView
from investing_agent.mail import Email
from investing_agent.market import EarningsEvent
from investing_agent.risk import Warning

AHEAD = 5  # trading days of reports listed
MOVERS = 3  # biggest moves listed each way in the email


def week(today: date) -> tuple[date, date]:
    """From the last trading day on or before today, back one week."""
    end = today
    while end.weekday() >= 5:
        end -= timedelta(days=1)
    return end - timedelta(days=7), end


def risk_sentence(w: Warning) -> str:
    if w.kind == "position_limit":
        return f"{w.subject} is {w.value:.1f}% of the portfolio (limit {w.limit:.1f}%)."
    if w.kind == "sector_limit":
        return f"{w.subject} is {w.value:.1f}% of the portfolio (sector limit {w.limit:.1f}%)."
    if w.kind == "thesis_check":
        return (f"{w.subject} is {abs(w.value):.1f}% below its peak since you bought it: "
                "time for a thesis check.")
    if w.kind == "drawdown_limit":
        return (f"The portfolio is {abs(w.value):.1f}% below its peak (limit "
                f"{abs(w.limit):.1f}%): suggestions turn defensive.")
    return f"The portfolio is {abs(w.value):.1f}% below its peak (warning at {abs(w.limit):.1f}%)."


def when(event: EarningsEvent) -> str:
    moment = earnings.local(event)
    return (f"{earnings.short_date(moment.date())}, {moment:%H:%M} CET "
            f"({earnings.session(moment)})")


def _signed(value: str | None, suffix: str = "%") -> str:
    if value is None:
        return "n/a"
    return f"{'+' if Decimal(value) >= 0 else ''}{value}{suffix}"


def text(b: dict[str, Any], benchmark: str) -> str:
    """Everything but the AI summary: what the analyst reads and the email's main part."""
    change = Decimal(b["change"]) if b["change"] is not None else None
    lines = [f"Portfolio: €{Decimal(b['value']):,.2f}"
             + ("" if change is None else
                f", {'+' if change >= 0 else '−'}€{abs(change):,.2f} "
                f"({_signed(b['change_pct'])}) this week")
             + f"; {benchmark} {_signed(b['benchmark_pct'])}."]
    if b["drawdown"] is not None:
        lines[0] += f" Below the peak: {b['drawdown']}%."
    sections = ["\n".join(lines)]
    movers = b["movers"]
    picked = movers[:MOVERS] + [m for m in movers[-MOVERS:] if m not in movers[:MOVERS]]
    if picked:
        sections.append("Biggest moves:\n" + "\n".join(
            f"- {m['name']}: {_signed(m['change_pct'])}" for m in picked))
    if b["changes"]:
        sections.append("What changed:\n" + "\n".join(
            f"- {c['name']}: {c['what']}" for c in b["changes"]))
    if b["risks"]:
        sections.append("Risks:\n" + "\n".join(f"- {r}" for r in b["risks"]))
    if b["ahead"]:
        sections.append("Reports next week:\n" + "\n".join(
            f"- {a['name']}: {a['when']}" for a in b["ahead"]))
    if b.get("candidates"):
        sections.append("New candidates (not held or watched):\n" + "\n".join(
            f"- {c['name']} ({c['isin']}): {c['total']}/30, trend {c['trend']}"
            + (f", {c['sector']}" if c["sector"] else "")
            + (f", €{Decimal(c['market_cap']) / 10**9:,.0f} bn" if c["market_cap"] else "")
            for c in b["candidates"]))
    if b["tax"]:
        t = b["tax"]
        sections.append(f"Tax: Sparerpauschbetrag left for {t['year']}: "
                        f"€{Decimal(t['allowance_left']):,.2f}; tax due so far "
                        f"€{Decimal(t['tax_due']):,.2f}.")
    return "\n\n".join(sections)


def email(b: dict[str, Any], benchmark: str, view: WeeklyView | None) -> Email:
    subject = (f"Weekly briefing: portfolio {_signed(b['change_pct'])}, "
               f"{benchmark} {_signed(b['benchmark_pct'])}")
    head = ""
    if view:
        head = view.summary + "\n\n"
        if view.focus:
            head += "To look at:\n" + "\n".join(f"- {f}" for f in view.focus) + "\n\n"
    return Email(subject, head + text(b, benchmark) + alerts.DISCLAIMER)
