"""Outgoing email. Production sends through Amazon SES; tests record what would be sent."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Email:
    subject: str
    body: str


class EmailSender(Protocol):
    def send(self, email: Email) -> None: ...


class LogSender:
    """Until SES is set up: write emails to the log instead of sending them."""

    def send(self, email: Email) -> None:
        log.info("email: %s\n%s", email.subject, email.body)


class SesSender:
    """Amazon SES. In the SES sandbox both addresses must be verified identities."""

    def __init__(self, sender: str, recipient: str, region: str = "eu-central-1") -> None:
        import boto3  # type: ignore[import-untyped]

        self.client = boto3.client("sesv2", region_name=region)
        self.sender, self.recipient = sender, recipient

    def send(self, email: Email) -> None:
        self.client.send_email(
            FromEmailAddress=self.sender,
            Destination={"ToAddresses": [self.recipient]},
            Content={"Simple": {"Subject": {"Data": email.subject, "Charset": "UTF-8"},
                                "Body": {"Text": {"Data": email.body, "Charset": "UTF-8"}}}},
        )
