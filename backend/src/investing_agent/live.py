"""Rule alerts: the live check during market hours and the evening run.

The live check must not wake the database (Aurora pauses when idle). It reads the book from
a snapshot file the evening run writes, re-prices it from live quotes, runs the rules prices
can break and emails what is new. The alert state lives next to the snapshot.

Emails go out only for change: a rule and subject alerts once, again only when it gets more
severe, and the evening run reports what cleared. So a stock moving around a line sends one
email, not ten.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from investing_agent import book as books
from investing_agent.mail import Email, EmailSender
from investing_agent.market import MarketData
from investing_agent.rules import FOOTER, OPTIONS_NOTE, PRICE_RULES, RULE_NAMES, SEVERITY, Finding, Review, evaluate

SNAPSHOT = "snapshot.json"
ALERTS = "alerts.json"
QUOTES = "quotes.json"  # the latest live quotes, for the screens between closes
ICON = {"BREACH": "🔴", "WARN": "🟡", "OK": "🟢"}


class Blobs(Protocol):
    """A tiny file store: S3 in production, a folder in development, memory in tests."""

    def get(self, name: str) -> bytes | None: ...

    def put(self, name: str, data: bytes) -> None: ...


class MemoryBlobs:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def get(self, name: str) -> bytes | None:
        return self.files.get(name)

    def put(self, name: str, data: bytes) -> None:
        self.files[name] = data


class FolderBlobs:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def get(self, name: str) -> bytes | None:
        path = self.folder / name
        return path.read_bytes() if path.exists() else None

    def put(self, name: str, data: bytes) -> None:
        (self.folder / name).write_bytes(data)


class S3Blobs:
    def __init__(self, bucket: str) -> None:
        import boto3  # type: ignore[import-untyped]

        self.client, self.bucket = boto3.client("s3"), bucket

    def get(self, name: str) -> bytes | None:
        try:
            data: bytes = self.client.get_object(Bucket=self.bucket, Key=name)["Body"].read()
        except self.client.exceptions.NoSuchKey:
            return None
        return data

    def put(self, name: str, data: bytes) -> None:
        self.client.put_object(Bucket=self.bucket, Key=name, Body=data)


def blobs_from_env() -> Blobs:
    if bucket := os.environ.get("SNAPSHOT_BUCKET"):
        return S3Blobs(bucket)
    return FolderBlobs(Path(os.environ.get("SNAPSHOT_FOLDER", ".snapshots")))


def alert_state(blobs: Blobs) -> dict[str, str]:
    data = blobs.get(ALERTS)
    found: dict[str, str] = json.loads(data) if data else {}
    return found


def line(f: Finding) -> str:
    head = f"{ICON[f.status]} {f.rule} {RULE_NAMES[f.rule]}: {f.message}"
    return "\n".join([head, *(f"   → {o}" for o in f.options)])


def email(new: list[Finding], cleared: list[str], priced_at: str | None) -> Email:
    breaches = sum(1 for f in new if f.status == "BREACH")
    warnings = sum(1 for f in new if f.status == "WARN")
    parts = [f"{ICON['BREACH']} {breaches} breach{'es' if breaches != 1 else ''}"] if breaches else []
    if warnings:
        parts.append(f"{ICON['WARN']} {warnings} warning{'s' if warnings != 1 else ''}")
    if cleared:
        parts.append(f"{ICON['OK']} {len(cleared)} cleared")
    body = [line(f) for f in sorted(new, key=lambda f: (-SEVERITY[f.status], f.rule))]
    if any(f.options for f in new):
        body += ["", OPTIONS_NOTE]
    if cleared:
        body += ["", "Cleared:"] + [f"{ICON['OK']} {key.replace(':', ' ', 1)}" for key in cleared]
    if priced_at:
        body += ["", f"Prices: {priced_at}."]
    body += ["", FOOTER]
    return Email(f"Portfolio rules: {', '.join(parts)}", "\n".join(body), screen="rules")


def latest_quotes(blobs: Blobs) -> tuple[datetime, dict[str, Decimal]] | None:
    """When the last live check ran (Berlin time) and the EUR prices it saw."""
    data = blobs.get(QUOTES)
    if not data:
        return None
    found = json.loads(data)
    return (datetime.fromisoformat(found["at"]),
            {isin: Decimal(price) for isin, price in found["prices"].items()})


def write_snapshot(blobs: Blobs, book: books.Book) -> None:
    blobs.put(SNAPSHOT, books.to_json(book))


def live_check(blobs: Blobs, market: MarketData, mailer: EmailSender,
               clock: Callable[[], datetime]) -> dict[str, Any]:
    """Every 5 minutes in market hours. Never touches the database."""
    data = blobs.get(SNAPSHOT)
    if data is None:
        return {"checked": False, "reason": "no snapshot yet"}
    book = books.from_json(data)
    isins = sorted({line.isin for p in book.positions for line in p.lines})
    prices = market.live_prices(isins)
    if not prices:
        return {"checked": False, "reason": "no live prices"}
    now = clock()
    blobs.put(QUOTES, json.dumps({"at": now.isoformat(timespec="minutes"),
                                  "prices": {i: str(p) for i, p in prices.items()}}).encode())
    review = evaluate(book.repriced(prices, f"live quotes at {now:%H:%M} Berlin, "
                                            f"may lag up to 15 minutes"))
    state = alert_state(blobs)
    new = [f for f in review.findings if f.rule in PRICE_RULES and f.status != "OK"
           and SEVERITY[f.status] > SEVERITY[state.get(f.key, "OK")]]
    if new:
        mailer.send(email(new, [], review.book.priced_at))
        state.update({f.key: f.status for f in new})
        blobs.put(ALERTS, json.dumps(state).encode())
    return {"checked": True, "priced": len(prices), "alerted": [f.key for f in new]}


def evening(blobs: Blobs, review: Review, mailer: EmailSender) -> dict[str, Any]:
    """After the close: email what the live checks missed and what cleared, then make the
    closing findings the new alert state."""
    state = alert_state(blobs)
    current = {f.key: f for f in review.findings if f.status != "OK"}
    new = [f for key, f in current.items() if SEVERITY[f.status] > SEVERITY[state.get(key, "OK")]]
    cleared = sorted(key for key in state if key not in current)
    if new or cleared:
        mailer.send(email(new, cleared, review.book.priced_at))
    blobs.put(ALERTS, json.dumps({k: f.status for k, f in current.items()}).encode())
    write_snapshot(blobs, replace(review.book, first_flagged=review.first_flagged,
                                  review_due=review.review_due, brake_since=review.brake_since))
    return {"alerted": [f.key for f in new], "cleared": cleared}
