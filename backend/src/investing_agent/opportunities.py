"""Opportunities: held and watched stocks trading well below fair value, by level, with the
reasons. The other side of the rule alerts: those say when to act defensively, these when a
stock you like is on sale. A valuation signal, not advice to buy."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from investing_agent.inputs import Thresholds
from investing_agent.mail import Email
from investing_agent.scores import STRONG

Level = Literal["strong", "buy", "wait"]
RANK: dict[str | None, int] = {None: 0, "wait": 1, "buy": 2, "strong": 3}
LABEL = {"strong": "🟢🟢 Strong opportunity", "buy": "🟢 Buy zone", "wait": "⏳ Cheap, but wait"}
SOURCE = {"SWS": "SWS fair value", "Yahoo": "analysts' target, est.", "analysts": "analysts' target"}


@dataclass(frozen=True)
class Candidate:
    isin: str
    key: str  # ticker for holdings, name for the watchlist
    name: str
    held: bool
    discount_pct: Decimal | None  # below fair value, +; above it, −
    source: str | None  # SWS, Yahoo (estimated, holdings) or analysts (watchlist)
    trend: str | None  # up, sideways, down
    score: int | None
    gate: str | None  # pass, fail, not_enough_data
    weight_pct: Decimal | None = None
    role: str | None = None
    rule_flags: tuple[str, ...] = ()  # rules with a warning or breach on it, "R2 Position size"


def level(c: Candidate, limits: Thresholds) -> tuple[Level | None, list[str]]:
    """None outside the buy zone. Inside it: strong when far enough below fair value with a
    strong score and nothing against it, buy when nothing is against it, wait when something
    is."""
    v = limits.valuation_signal
    if c.discount_pct is None or c.discount_pct < v.buy_zone_discount:
        return None, []
    reasons = [f"{c.discount_pct:.0f}% below its {SOURCE.get(c.source or '', 'fair value')}"]
    against = []
    if c.trend == "down":
        against.append("the price trend is falling: wait for it to turn")
    if c.gate == "fail":
        against.append("its score fails the quality gate: cheap for a reason?")
    if c.held and c.rule_flags:
        against.append(f"{' and '.join(c.rule_flags)} flag{'s' if len(c.rule_flags) == 1 else ''}"
                       f" it: no new money for now")
    if against:
        return "wait", reasons + against
    if c.score is not None and c.gate != "not_enough_data":
        reasons.append(f"score {c.score}/30" + (", trend up" if c.trend == "up" else ""))
    if c.discount_pct >= v.strong_discount and c.gate == "pass" and (c.score or 0) >= STRONG:
        return "strong", reasons
    return "buy", reasons


def rows(candidates: list[Candidate], limits: Thresholds) -> list[dict[str, Any]]:
    found = []
    for c in candidates:
        lvl, reasons = level(c, limits)
        if lvl is None:
            continue
        found.append({"isin": c.isin, "key": c.key, "name": c.name, "held": c.held,
                      "level": lvl, "discount_pct": f"{c.discount_pct:.1f}",
                      "source": c.source, "trend": c.trend, "score": c.score, "gate": c.gate,
                      "weight_pct": None if c.weight_pct is None else f"{c.weight_pct:.1f}",
                      "role": c.role, "reasons": reasons})
    return sorted(found, key=lambda r: (-RANK[r["level"]], -Decimal(r["discount_pct"])))


def changes(now: list[dict[str, Any]], before: dict[str, str]) -> list[dict[str, Any]]:
    """Opportunities that are new or moved up a level since the last email."""
    return [r for r in now if RANK[r["level"]] > RANK.get(before.get(r["isin"]), 0)]


def email(new: list[dict[str, Any]], footer: str) -> Email | None:
    if not new:
        return None
    counts = [f"{sum(1 for r in new if r['level'] == lvl)} {words}"
              for lvl, words in (("strong", "strong"), ("buy", "in the buy zone"),
                                 ("wait", "cheap but wait"))
              if any(r["level"] == lvl for r in new)]
    body = []
    for r in new:
        stake = (f"You hold {r['weight_pct']}%" + (f" ({r['role']})" if r["role"] else "")
                 if r["held"] else "On your watchlist")
        body.append(f"{LABEL[r['level']]}: {r['key']}"
                    + (f" {r['name']}" if r["name"] != r["key"] else ""))
        body.append(f"  {'; '.join(r['reasons'])}. {stake}.")
        body.append("")
    body.append("A valuation signal, not a buy order: run it through Check a trade first. " + footer)
    return Email(f"Opportunities: {', '.join(counts)}", "\n".join(body), screen="today")
