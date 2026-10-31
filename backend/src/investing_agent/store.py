"""Postgres schema. Broker rows are stored as imported; everything else is derived."""

import sqlalchemy as sa

metadata = sa.MetaData()

broker_rows = sa.Table(
    "broker_rows", metadata,
    sa.Column("reference", sa.Text, primary_key=True),  # Scalable's own id: de-duplicates re-uploads
    sa.Column("on", sa.Date, nullable=False),
    sa.Column("at", sa.Time, nullable=False),
    sa.Column("type", sa.Text, nullable=False),
    sa.Column("isin", sa.Text, nullable=False),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("shares", sa.Numeric, nullable=False),
    sa.Column("price", sa.Numeric, nullable=False),
    sa.Column("amount", sa.Numeric, nullable=False),
    sa.Column("fee", sa.Numeric, nullable=False),
    sa.Column("tax", sa.Numeric, nullable=False),
)

settings = sa.Table(
    "settings", metadata,
    sa.Column("key", sa.Text, primary_key=True),
    sa.Column("value", sa.Text, nullable=False),
)
