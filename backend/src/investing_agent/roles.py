"""Roles (what kind of company a stock is) and the valuation signal (is now a time to add).

A role comes from the stock's score (five categories of 0-6 points) and its earnings
history; it stays put while prices move, and changes only after several weekly scorings
agree, or when you override it. The valuation signal moves every day and never changes the
role. Themes and countries come from the curated seed, or else from Yahoo's industry.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from investing_agent.inputs import Profile, Role, Thresholds
from investing_agent.market import Fundamentals
from investing_agent.scores import Score

ROLES: tuple[Role, ...] = ("Compounder", "Growth", "Cyclical", "Value", "Steady",
                           "Speculative", "ETF")
LABELS: dict[str, str] = {
    "Compounder": "🏛 Compounder", "Growth": "🚀 Growth", "Cyclical": "🔄 Cyclical",
    "Value": "🧱 Value", "Steady": "🔵 Steady", "Speculative": "⚡ Speculative", "ETF": "ETF",
    "Unclassified": "Unclassified",
}
Zone = Literal["buy_zone", "fair", "expensive", "unknown"]


def cyclical(company: Fundamentals, profile: Profile | None, limits: Thresholds) -> bool:
    """A business that shrinks in downturns: in one year, revenue fell by more than
    cyclical_revenue_drop_pct while operating profit fell by more than cyclical_drop_pct (or
    into a loss). Yahoo keeps about four years, which can miss a whole cycle, so sub-themes
    known to be cyclical (memory chips, chip equipment) count too."""
    if profile is not None and profile.sub in limits.role_rules.cyclical_subthemes:
        return True
    r = limits.role_rules
    revenue, profit = company.series("revenue"), company.series("operating_income")
    for year in range(1, min(len(revenue), len(profit))):
        rev_before, rev_after = revenue[year - 1], revenue[year]
        before, after = profit[year - 1], profit[year]
        if None in (rev_before, rev_after, before, after):
            continue
        assert rev_before is not None and rev_after is not None
        assert before is not None and after is not None
        sales_fell = rev_before > 0 and (rev_before - rev_after) / rev_before \
            > r.cyclical_revenue_drop_pct / 100
        profit_fell = before > 0 and (after <= 0 or (before - after) / before
                                      > r.cyclical_drop_pct / 100)
        if sales_fell and profit_fell:
            return True
    return False


def propose(etf: bool, profile: Profile | None, company: Fundamentals | None,
            score: Score | None, limits: Thresholds) -> Role | None:
    """The role the data points to; None when there is not enough data to tell."""
    if etf:
        return "ETF"
    if profile is not None and profile.speculative:
        return "Speculative"
    if company is None or score is None or score.gate == "not_enough_data":
        return None
    r = limits.role_rules
    if score.gate == "fail":
        return "Speculative"
    if cyclical(company, profile, limits):
        return "Cyclical"
    if (score.axis("health") >= r.compounder_health and score.axis("past") >= r.compounder_past
            and score.total >= r.compounder_total):
        return "Compounder"
    if score.axis("growth") >= r.growth_min:
        return "Growth"
    if score.axis("value") >= r.value_min and score.axis("growth") <= r.value_growth_max:
        return "Value"
    return "Steady"


def next_role(current: Role | None, pending: Role | None, streak: int, proposed: Role | None,
              limits: Thresholds) -> tuple[Role | None, Role | None, int]:
    """One weekly scoring: (role, pending role, weeks in a row it was proposed). A different
    proposal takes over only after role_change_weeks scorings in a row."""
    if proposed is None:
        return current, None, 0
    if current is None:
        return proposed, None, 0
    if proposed == current:
        return current, None, 0
    weeks = streak + 1 if proposed == pending else 1
    if weeks >= limits.role_change_weeks:
        return proposed, None, 0
    return current, proposed, weeks


@dataclass(frozen=True)
class Signal:
    zone: Zone
    discount_pct: Decimal | None  # to fair value: + below it, − above it
    falling: bool  # the score's trend is down: wait for it to turn before adding


def signal(discount: Decimal | None, trend: str | None, limits: Thresholds) -> Signal:
    if discount is None:
        zone: Zone = "unknown"
    elif discount >= limits.valuation_signal.buy_zone_discount:
        zone = "buy_zone"
    elif discount >= 0:
        zone = "fair"
    else:
        zone = "expensive"
    return Signal(zone, discount, trend == "down")


# --- Themes and countries from Yahoo's industry and headquarters ---

# Yahoo industry → (theme, sub-theme). The AI build-out gets its own theme, as in the seed map.
INDUSTRIES: dict[str, tuple[str, str]] = {
    "Semiconductors": ("ai_infra", "semiconductors"),
    "Semiconductor Equipment & Materials": ("ai_infra", "equipment"),
    "Computer Hardware": ("ai_infra", "hardware"),
    "Communication Equipment": ("ai_infra", "networking"),
    "Electronic Components": ("ai_infra", "components"),
    "Scientific & Technical Instruments": ("ai_infra", "instruments"),
    "Software - Infrastructure": ("software", "infrastructure"),
    "Software - Application": ("software", "application"),
    "Information Technology Services": ("software", "it_services"),
    "Internet Content & Information": ("internet", "content"),
    "Internet Retail": ("internet", "ecommerce"),
    "Electronic Gaming & Multimedia": ("internet", "gaming"),
    "Drug Manufacturers - General": ("healthcare", "pharma"),
    "Drug Manufacturers - Specialty & Generic": ("healthcare", "pharma"),
    "Biotechnology": ("healthcare", "biotech"),
    "Medical Devices": ("healthcare", "medtech"),
    "Medical Instruments & Supplies": ("healthcare", "medtech"),
    "Diagnostics & Research": ("healthcare", "diagnostics"),
    "Healthcare Plans": ("healthcare", "insurance"),
    "Banks - Diversified": ("financials", "banks"),
    "Banks - Regional": ("financials", "banks"),
    "Capital Markets": ("financials", "capital_markets"),
    "Credit Services": ("financials", "payments"),
    "Insurance - Diversified": ("financials", "insurance"),
    "Asset Management": ("financials", "asset_management"),
    "Aerospace & Defense": ("defense", "defense"),
    "Auto Manufacturers": ("autos", "carmakers"),
    "Auto Parts": ("autos", "parts"),
    "Utilities - Regulated Electric": ("power", "utilities"),
    "Utilities - Renewable": ("power", "renewables"),
    "Utilities - Independent Power Producers": ("power", "generation"),
    "Oil & Gas Integrated": ("energy", "oil_gas"),
    "Oil & Gas E&P": ("energy", "oil_gas"),
    "Specialty Industrial Machinery": ("industrials", "machinery"),
    "Engineering & Construction": ("industrials", "construction"),
    "Electrical Equipment & Parts": ("industrials", "electrical"),
    "Specialty Chemicals": ("materials", "chemicals"),
    "Gold": ("materials", "gold"),
    "Apparel Retail": ("consumer", "apparel"),
    "Apparel Manufacturing": ("consumer", "apparel"),
    "Footwear & Accessories": ("consumer", "apparel"),
    "Restaurants": ("consumer", "restaurants"),
    "Beverages - Non-Alcoholic": ("consumer", "staples"),
    "Household & Personal Products": ("consumer", "staples"),
    "Discount Stores": ("consumer", "retail"),
    "Specialty Retail": ("consumer", "retail"),
    "Telecom Services": ("telecom", "telecom"),
    "Entertainment": ("media", "entertainment"),
    "Travel Services": ("consumer", "travel"),
}
COUNTRIES = {
    "United States": "US", "Canada": "CA", "Germany": "DE", "France": "FR",
    "Netherlands": "NL", "United Kingdom": "GB", "Switzerland": "CH", "Denmark": "DK",
    "Sweden": "SE", "Norway": "NO", "Finland": "FI", "Ireland": "IE", "Italy": "IT",
    "Spain": "ES", "Belgium": "BE", "Austria": "AT", "Luxembourg": "LU", "Japan": "JP",
    "China": "CN", "Hong Kong": "CN", "Taiwan": "TW", "South Korea": "KR", "Korea": "KR",
    "Singapore": "SG", "India": "IN", "Israel": "IL", "Australia": "AU", "Brazil": "BR",
    "Uruguay": "UY", "Argentina": "AR", "Mexico": "MX",
}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def auto_profile(company: Fundamentals | None, isin: str) -> Profile | None:
    """Theme, sub-theme and country from Yahoo's industry and headquarters; the sector when
    the industry is not in the table, the ISIN's country prefix when the country is unknown."""
    if company is None or not (company.industry or company.sector):
        return None
    theme, sub = INDUSTRIES.get(company.industry or "", (
        _slug(company.sector or "other"), _slug(company.industry or company.sector or "other")))
    country = COUNTRIES.get(company.country or "", isin[:2])
    return Profile(theme=theme, sub=sub, country=country)
