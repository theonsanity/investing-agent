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
