"""What the AWS account costs, from Cost Explorer: the whole account, so the Bedrock analyst and
everything else is counted. Each query costs $0.01, so it runs once a week."""

from __future__ import annotations

import csv
import io
import logging
from datetime import date
from decimal import Decimal

import boto3  # type: ignore[import-untyped]
import requests

from investing_agent.market_yahoo import ECB_USD

log = logging.getLogger(__name__)


class CostExplorer:
    def monthly(self, start: date, end: date) -> dict[date, Decimal] | None:
        try:
            lines = csv.DictReader(io.StringIO(requests.get(ECB_USD, timeout=30).text))
            rates = sorted((r["TIME_PERIOD"], Decimal(r["OBS_VALUE"]))
                           for r in lines if r.get("OBS_VALUE"))
            client = boto3.client("ce", region_name="us-east-1")  # a global service
            found = client.get_cost_and_usage(
                TimePeriod={"Start": start.isoformat(), "End": end.isoformat()},
                Granularity="MONTHLY", Metrics=["UnblendedCost"])
        except Exception as error:  # noqa: BLE001 - network and AWS errors alike: try next week
            log.warning("Running cost unavailable: %s", error)
            return None
        usd_per_eur = rates[-1][1]  # today's rate: close enough for a cost of a few euros
        return {date.fromisoformat(m["TimePeriod"]["Start"]):
                Decimal(m["Total"]["UnblendedCost"]["Amount"]) / usd_per_eur
                for m in found["ResultsByTime"]}
