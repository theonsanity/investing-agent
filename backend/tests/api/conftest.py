"""Seam A: the backend application boundary, called in-process.

Real Postgres (embedded via pgserver, no Docker needed); external services faked.
"""

import tempfile
from collections.abc import Iterator

import pgserver
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from investing_agent.app import create_app
from investing_agent.store import metadata


@pytest.fixture(scope="session")
def engine() -> Iterator[sa.Engine]:
    server = pgserver.get_server(tempfile.mkdtemp(), cleanup_mode="stop")  # type: ignore[attr-defined]
    uri = server.get_uri().replace("postgresql://", "postgresql+psycopg://")
    yield sa.create_engine(uri)


@pytest.fixture
def client(engine: sa.Engine) -> TestClient:
    metadata.drop_all(engine)
    metadata.create_all(engine)
    return TestClient(create_app(engine))


HEADER = "date;time;status;reference;description;assetType;type;isin;shares;price;amount;fee;tax;currency"


def scalable_csv(*rows: str) -> bytes:
    """A Scalable Capital broker export: semicolons, German decimal commas."""
    return "\n".join([HEADER, *rows]).encode()


def upload(client: TestClient, csv: bytes) -> dict[str, object]:
    response = client.post("/imports/scalable", files={"file": ("export.csv", csv, "text/csv")})
    assert response.status_code == 200, response.text
    result: dict[str, object] = response.json()
    return result
