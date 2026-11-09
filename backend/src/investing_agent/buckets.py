"""Bucket classifier (spec §3): fixed rules on SWS discount and growth, first match wins."""

from __future__ import annotations

from investing_agent.book import Sws
from investing_agent.inputs import Bucket, Profile, Thresholds

LABELS: dict[str, str] = {
    "Prime": "👑 Prime", "DeepValue": "🟢 Deep Value", "GrowthCompounder": "🚀 Growth Compounder",
    "CoreHold": "🔵 Core Hold", "Speculative": "⚡ Speculative", "ETF": "ETF",
}


def classify(etf: bool, profile: Profile | None, sws: Sws | None,
             limits: Thresholds) -> Bucket | None:
    """None when a stock has no SWS numbers to classify it by."""
    if etf:
        return "ETF"
    if profile is not None and profile.speculative:
        return "Speculative"
    if sws is None:
        return None
    rules = limits.bucket_rules
    if (sws.health_score is not None and sws.health_score <= rules.speculative_max_health
            and sws.profitable is False):
        return "Speculative"
    discount, growth = sws.discount_pct, sws.growth_pct
    if discount > rules.prime_discount and growth > rules.growth_over:
        return "Prime"
    if growth > rules.growth_over:
        return "GrowthCompounder"
    if discount > rules.deep_value_discount and growth < rules.deep_value_growth_under:
        return "DeepValue"
    if discount > rules.deep_value_discount:  # gap zone: growth between the two lines
        gap = limits.gap_zone
        return gap.above if discount > gap.prime_like_discount else gap.below
    return "CoreHold"
