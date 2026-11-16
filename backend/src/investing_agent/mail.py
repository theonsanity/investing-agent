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
    screen: str = "today"  # the app screen the email's link opens (#rules, #holdings, …)


def text(email: Email, app_url: str | None) -> str:
    """The body as sent: with a one-click link to the screen when the app's address is known."""
    if not app_url:
        return email.body
    return f"{email.body}\n\nOpen in the app: {app_url.rstrip('/')}/#{email.screen}"


class EmailSender(Protocol):
    def send(self, email: Email) -> None: ...


class LogSender:
    """Until SES is set up: write emails to the log instead of sending them."""

    def __init__(self, app_url: str | None = None) -> None:
        self.app_url = app_url

    def send(self, email: Email) -> None:
        log.info("email: %s\n%s", email.subject, text(email, self.app_url))


class SesSender:
    """Amazon SES. In the SES sandbox both addresses must be verified identities."""

    def __init__(self, sender: str, recipient: str, app_url: str | None = None,
                 region: str = "eu-central-1") -> None:
        import boto3  # type: ignore[import-untyped]

        self.client = boto3.client("sesv2", region_name=region)
        self.sender, self.recipient, self.app_url = sender, recipient, app_url

    def send(self, email: Email) -> None:
        self.client.send_email(
            FromEmailAddress=self.sender,
            Destination={"ToAddresses": [self.recipient]},
            Content={"Simple": {"Subject": {"Data": email.subject, "Charset": "UTF-8"},
                                "Body": {"Text": {"Data": text(email, self.app_url), "Charset": "UTF-8"}}}},
        )
