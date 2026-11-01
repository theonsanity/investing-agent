"""Phase 4b: the dashboard shows the newest backtest, always marked as indicative only."""

import json
from datetime import date

import sqlalchemy as sa
from fastapi.testclient import TestClient

from investing_agent.store import backtests


def test_the_newest_backtest_is_shown_as_indicative_only(
        client: TestClient, engine: sa.Engine) -> None:
    assert client.get("/backtests").json() is None

    with engine.begin() as db:
        db.execute(backtests.insert(), [
            {"run_on": date(2026, 1, 1), "results": json.dumps({"beliefs": {"old": 1}})},
            {"run_on": date(2026, 11, 1), "results": json.dumps({"beliefs": {"new": 1}})}])

    assert client.get("/backtests").json() == {
        "run_on": "2026-11-01", "indicative_only": True, "beliefs": {"new": 1}}
