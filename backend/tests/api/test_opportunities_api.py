"""Opportunities through the API: holdings in the buy zone, and the evening email."""

from fastapi.testclient import TestClient

from .conftest import Outbox
from .test_rules_api import portfolio  # noqa: F401 - the fixture


def test_holdings_in_the_buy_zone_are_listed_and_emailed_once(
        portfolio: TestClient, outbox: Outbox) -> None:  # noqa: F811
    portfolio.post("/inputs/sws", json={"pulled_on": "2026-10-01", "rows": [
        {"ticker": "NVDA", "discount_pct": "45", "growth_pct": "30"},
        {"ticker": "MU", "discount_pct": "30", "growth_pct": "20"}]})
    outbox.sent.clear()

    found = portfolio.get("/opportunities").json()["rows"]

    # Both are cheap, but both are near or over their size limits (R2: NVDA 9%, Micron 11%),
    # so the rules say no new money: wait.
    assert [(r["key"], r["level"], r["discount_pct"]) for r in found] == [
        ("NVDA", "wait", "45.0"), ("MU", "wait", "30.0")]
    assert found[0]["reasons"] == ["45% below its SWS fair value",
                                   "R2 Single-name cap flags it: no new money for now"]

    assert portfolio.post("/jobs/opportunities").json()["emailed"] == ["NVDA", "MU"]
    assert outbox.sent[-1].subject == "Opportunities: 2 cheap but wait"
    assert portfolio.post("/jobs/opportunities").json()["emailed"] == []
