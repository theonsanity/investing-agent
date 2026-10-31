"""Runtime configuration from environment variables, shared by the dev server and Lambda.

Database, one of:
  DATABASE_URL                                   any SQLAlchemy URL (local Postgres)
  AURORA_CLUSTER_ARN + AURORA_SECRET_ARN (+ AURORA_DATABASE, default "investing")
                                                 Aurora through the RDS Data API (no VPC)
Email: ALERT_EMAIL_FROM + ALERT_EMAIL_TO send through SES; without them emails are logged.
"""

from __future__ import annotations

import os
from datetime import datetime
from zoneinfo import ZoneInfo

import sqlalchemy as sa

from investing_agent.mail import EmailSender, LogSender, SesSender

BERLIN = ZoneInfo("Europe/Berlin")


def engine_from_env() -> sa.Engine:
    if url := os.environ.get("DATABASE_URL"):
        return sa.create_engine(url)
    import sqlalchemy_aurora_data_api  # type: ignore[import-untyped]

    sqlalchemy_aurora_data_api.register_dialects()
    database = os.environ.get("AURORA_DATABASE", "investing")
    return sa.create_engine(
        f"postgresql+auroradataapi://:@/{database}",
        connect_args={"aurora_cluster_arn": os.environ["AURORA_CLUSTER_ARN"],
                      "secret_arn": os.environ["AURORA_SECRET_ARN"]})


def mailer_from_env() -> EmailSender:
    sender, recipient = os.environ.get("ALERT_EMAIL_FROM"), os.environ.get("ALERT_EMAIL_TO")
    return SesSender(sender, recipient) if sender and recipient else LogSender()


def berlin_now() -> datetime:
    """Local wall-clock time without tzinfo: dates and upload times as the investor sees them."""
    return datetime.now(BERLIN).replace(tzinfo=None)
