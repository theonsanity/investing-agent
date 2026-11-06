"""AWS Lambda entry points. Both share one app instance per warm container."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from mangum import Mangum

from investing_agent import earnings
from investing_agent.analyst import BedrockAnalyst
from investing_agent.app import create_app
from investing_agent.costs import CostExplorer
from investing_agent.config import berlin_now, edgar_from_env, engine_from_env, mailer_from_env
from investing_agent.market_yahoo import YahooMarket
from investing_agent.store import metadata
from investing_agent.venues import ScalableVenues

_engine = engine_from_env()


def _refresh_in_background() -> None:
    """After an upload: fetch prices and fundamentals for any new stocks without waiting."""
    import json
    import os

    import boto3  # type: ignore[import-untyped]

    if name := os.environ.get("JOBS_FUNCTION_NAME"):
        boto3.client("lambda").invoke(FunctionName=name, InvocationType="Event", Payload=json.dumps(
            {"jobs": ["refresh-market", "refresh-fundamentals"]}))


def _switch_watcher(start: datetime | None) -> None:
    """Disable the earnings watcher's schedule (None), or enable it with the UTC moment its
    checks begin in its input. UpdateSchedule replaces the whole definition, so the current
    one is read and sent back with only the state and input changed."""
    import json
    import os

    import boto3

    if not (name := os.environ.get("WATCHER_SCHEDULE")):
        return
    client = boto3.client("scheduler")
    current = client.get_schedule(Name=name)
    state = "DISABLED" if start is None else "ENABLED"
    payload: dict[str, Any] = {"jobs": ["earnings-watch"]}
    if start is not None:
        payload["from"] = start.isoformat()
    target = {**current["Target"], "Input": json.dumps(payload)}
    if current["State"] == state and (start is None or current["Target"].get("Input") == target["Input"]):
        return
    keep = ("GroupName", "ScheduleExpression", "ScheduleExpressionTimezone", "FlexibleTimeWindow",
            "Description", "StartDate", "EndDate", "KmsKeyArn", "ActionAfterCompletion")
    client.update_schedule(Name=name, State=state, Target=target,
                           **{k: current[k] for k in keep if k in current})


app = create_app(_engine, YahooMarket(edgar=edgar_from_env()), mailer_from_env(), berlin_now,
                 _refresh_in_background, analyst=BedrockAnalyst(), switch_watcher=_switch_watcher,
                 venues=ScalableVenues(), costs=CostExplorer())
_handler = Mangum(app, api_gateway_base_path="/api", lifespan="off")
_awake_until = 0.0
_schema_ready = False


def _wake(patience: float) -> None:
    """Aurora pauses after 10 idle minutes and answers 'resuming' for ~15 s while it wakes.
    Wait for it here, so requests don't fail; checked at most once a minute."""
    global _awake_until, _schema_ready
    if time.monotonic() < _awake_until:
        return
    deadline = time.monotonic() + patience
    while True:
        try:
            with _engine.connect() as db:
                db.execute(sa.text("select 1"))
            break
        except Exception as error:  # noqa: BLE001 - the driver wraps the AWS error
            if "DatabaseResuming" not in str(error) or time.monotonic() > deadline:
                raise
            time.sleep(2)
    if not _schema_ready:
        metadata.create_all(_engine)  # idempotent: creates missing tables only
        _schema_ready = True
    _awake_until = time.monotonic() + 60


def api(event: dict[str, Any], context: object) -> dict[str, Any]:
    _wake(patience=24)  # API Gateway gives up after 30 s
    response: dict[str, Any] = _handler(event, context)  # type: ignore[arg-type]
    return response


def jobs(event: dict[str, Any], _context: object) -> dict[str, Any]:
    """Scheduler entry point: {"jobs": ["refresh-market", "price-alerts"]} runs them in order."""
    if earnings.too_early(event.get("from"), datetime.now(UTC).replace(tzinfo=None)):
        return {"waiting until": event["from"]}
    _wake(patience=120)
    results: dict[str, Any] = {}
    for name in event.get("jobs", []):
        results[name] = app.state.jobs[name]()
    return results
