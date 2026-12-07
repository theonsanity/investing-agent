"""Local development server: the real API on a persistent local Postgres and free market data.

    uv run python -m investing_agent.dev     # http://127.0.0.1:8000
"""

from __future__ import annotations

from pathlib import Path

import pgserver
import sqlalchemy as sa
import uvicorn

from investing_agent.app import create_app
from investing_agent.config import (berlin_now, event_dates_from_env, explainer_from_env,
                                    reader_from_env)
from investing_agent.live import FolderBlobs
from investing_agent.market_yahoo import YahooMarket
from investing_agent.store import create_schema
from investing_agent.storylines import GoogleNews

DATA_DIR = Path(__file__).resolve().parents[2] / ".data" / "postgres"
SNAPSHOT_DIR = DATA_DIR.parent / "snapshots"


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    server = pgserver.get_server(DATA_DIR)  # type: ignore[attr-defined]
    engine = sa.create_engine(server.get_uri().replace("postgresql://", "postgresql+psycopg://"))
    create_schema(engine)
    uvicorn.run(create_app(engine, YahooMarket(), clock=berlin_now,
                           blobs=FolderBlobs(SNAPSHOT_DIR),
                           event_dates=event_dates_from_env(),
                           explainer=explainer_from_env(),
                           news=GoogleNews(), reader=reader_from_env()),
                host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
