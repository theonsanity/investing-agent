"""AWS Lambda entry points. Both share one app instance per warm container."""

from __future__ import annotations

import time
from typing import Any

import sqlalchemy as sa
from mangum import Mangum

from investing_agent.app import DB_FREE_JOBS, create_app
from investing_agent.config import (berlin_now, edgar_from_env, engine_from_env,
                                    event_dates_from_env, explainer_from_env,
                                    mailer_from_env, reader_from_env)
from investing_agent.live import blobs_from_env
from investing_agent.market_yahoo import YahooMarket
from investing_agent.store import create_schema
from investing_agent.storylines import GoogleNews
from investing_agent.venues import ScalableVenues

_engine = engine_from_env()


def _refresh_in_background() -> None:
    """After an upload: fetch prices for any new stocks, match them to tickers and rewrite
    the live check's snapshot, without waiting."""
    import json
    import os

    import boto3  # type: ignore[import-untyped]

    if name := os.environ.get("JOBS_FUNCTION_NAME"):
        boto3.client("lambda").invoke(FunctionName=name, InvocationType="Event", Payload=json.dumps(
            {"jobs": ["refresh-market", "match-tickers", "snapshot"]}))


app = create_app(_engine, YahooMarket(edgar=edgar_from_env()), mailer_from_env(), berlin_now,
                 _refresh_in_background, blobs=blobs_from_env(), venues=ScalableVenues(),
                 event_dates=event_dates_from_env(), explainer=explainer_from_env(),
                 news=GoogleNews(), reader=reader_from_env())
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
        create_schema(_engine)  # idempotent: missing tables and newly added columns
        _schema_ready = True
    _awake_until = time.monotonic() + 60


def api(event: dict[str, Any], context: object) -> dict[str, Any]:
    _wake(patience=24)  # API Gateway gives up after 30 s
    response: dict[str, Any] = _handler(event, context)  # type: ignore[arg-type]
    return response


def jobs(event: dict[str, Any], _context: object) -> dict[str, Any]:
    """Scheduler entry point: {"jobs": ["refresh-market", "evening-check"]} runs them in
    order. The live check runs without waking the database."""
    names = event.get("jobs", [])
    if not set(names) <= DB_FREE_JOBS:
        _wake(patience=120)
    results: dict[str, Any] = {}
    for name in names:
        results[name] = app.state.jobs[name]()
    return results
