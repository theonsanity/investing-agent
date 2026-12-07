"""Runtime configuration from environment variables, shared by the dev server and Lambda.

Database, one of:
  DATABASE_URL                                   any SQLAlchemy URL (local Postgres)
  AURORA_CLUSTER_ARN + AURORA_SECRET_ARN (+ AURORA_DATABASE, default "investing")
                                                 Aurora through the RDS Data API (no VPC)
Email: ALERT_EMAIL_FROM + ALERT_EMAIL_TO send through SES; without them emails are logged.
APP_URL: the web app's address; emails then end with a link straight to the right screen.
SEC_CONTACT_EMAIL: SEC EDGAR asks for a contact in the User-Agent; without it, no press releases.
FRED_API_KEY, or FRED_API_KEY_PARAMETER (an SSM SecureString name): the FRED key for US data
release dates on the calendar; without it, the calendar has Fed and ECB dates only.
BEDROCK_MODEL: the Claude model (a Bedrock model or inference-profile id) that writes one line
on the likely reason for a theme shock; without it, shocks show their headlines only.
"""

from __future__ import annotations

import os
from datetime import datetime
from zoneinfo import ZoneInfo

import sqlalchemy as sa

from investing_agent.macro import LiveSource
from investing_agent.mail import EmailSender, LogSender, SesSender
from investing_agent.sec import Edgar
from investing_agent.shocks import BedrockExplainer
from investing_agent.storylines import BedrockReader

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
    app_url = os.environ.get("APP_URL")
    return SesSender(sender, recipient, app_url) if sender and recipient else LogSender(app_url)


def edgar_from_env() -> Edgar | None:
    contact = os.environ.get("SEC_CONTACT_EMAIL")
    return Edgar(contact) if contact else None


def fred_key_from_env() -> str | None:
    """The FRED key: from the environment, else from SSM Parameter Store (read when the
    first US release dates are fetched, so the API never waits for it)."""
    if key := os.environ.get("FRED_API_KEY"):
        return key
    if name := os.environ.get("FRED_API_KEY_PARAMETER"):
        import boto3  # type: ignore[import-untyped]

        value: str = boto3.client("ssm").get_parameter(
            Name=name, WithDecryption=True)["Parameter"]["Value"]
        return value
    return None


def event_dates_from_env() -> LiveSource:
    return LiveSource(fred_key_from_env)


def explainer_from_env() -> BedrockExplainer | None:
    model = os.environ.get("BEDROCK_MODEL")
    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "eu-central-1"
    return BedrockExplainer(model, region) if model else None


def reader_from_env() -> BedrockReader | None:
    """Claude for the storylines: the same Bedrock model as for the shocks."""
    model = os.environ.get("BEDROCK_MODEL")
    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "eu-central-1"
    return BedrockReader(model, region) if model else None


def berlin_now() -> datetime:
    """Local wall-clock time without tzinfo: dates and upload times as the investor sees them."""
    return datetime.now(BERLIN).replace(tzinfo=None)
