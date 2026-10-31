"""AWS Lambda entry points. Both share one app instance per warm container."""

from __future__ import annotations

from typing import Any

from mangum import Mangum

from investing_agent.app import create_app
from investing_agent.config import berlin_now, engine_from_env, mailer_from_env
from investing_agent.market_yahoo import YahooMarket
from investing_agent.store import metadata

_engine = engine_from_env()
metadata.create_all(_engine)  # idempotent: creates missing tables only
app = create_app(_engine, YahooMarket(), mailer_from_env(), berlin_now)

api = Mangum(app, api_gateway_base_path="/api", lifespan="off")


def jobs(event: dict[str, Any], _context: object) -> dict[str, Any]:
    """Scheduler entry point: {"jobs": ["refresh-market", "price-alerts"]} runs them in order."""
    results: dict[str, Any] = {}
    for name in event.get("jobs", []):
        results[name] = app.state.jobs[name]()
    return results
