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

alert_steps = sa.Table(
    "alert_steps", metadata,  # last ±threshold step alerted per holding (0 = back in range)
    sa.Column("isin", sa.Text, primary_key=True),
    sa.Column("step", sa.Integer, nullable=False),
)

alert_thresholds = sa.Table(
    "alert_thresholds", metadata,  # per-stock alert step in %, overriding the default
    sa.Column("isin", sa.Text, primary_key=True),
    sa.Column("step", sa.Numeric, nullable=False),
)

uploads = sa.Table(
    "uploads", metadata,  # when each broker export was uploaded, for the staleness warning
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("at", sa.DateTime, nullable=False),
)

market_series = sa.Table(
    "market_series", metadata,  # one row per instrument once its data has been fetched
    sa.Column("isin", sa.Text, primary_key=True),
    # daily closes in EUR, split-adjusted as the source gives them: {"2025-06-02": "123.4"}.
    # One compact row per instrument: screens read every instrument at once, and the RDS
    # Data API makes one query per row set, not per row, the cheap path.
    sa.Column("closes", sa.Text, nullable=False),
    sa.Column("sector", sa.Text, nullable=True),
    sa.Column("earnings", sa.Text, nullable=False),  # ISO dates, comma-separated
)

market_fundamentals = sa.Table(
    "market_fundamentals", metadata,  # Fundamentals as JSON ("null" when the source has none)
    sa.Column("isin", sa.Text, primary_key=True),
    sa.Column("data", sa.Text, nullable=False),
)

watchlist = sa.Table(
    "watchlist", metadata,  # instruments followed without holding them
    sa.Column("isin", sa.Text, primary_key=True),
)

recommendations = sa.Table(
    "recommendations", metadata,  # the decision journal: what the agent recommended
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("month", sa.Text, nullable=False),  # "2025-06": one saved plan per month
    sa.Column("on", sa.Date, nullable=False),
    sa.Column("isin", sa.Text, nullable=False),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("side", sa.Text, nullable=False),  # buy | sell
    sa.Column("amount", sa.Numeric, nullable=True),  # EUR, for buys
    sa.Column("shares", sa.Numeric, nullable=True),  # for sells (trims)
    sa.Column("status", sa.Text, nullable=False),  # open | ignored | modified (set by the investor)
    sa.Column("note", sa.Text, nullable=False),
)

paper_start = sa.Table(
    "paper_start", metadata,  # the real portfolio copied when the first plan was saved
    sa.Column("id", sa.Integer, primary_key=True),  # always 1
    sa.Column("on", sa.Date, nullable=False),
)

trend_state = sa.Table(
    "trend_state", metadata,  # last evening's trend per scored stock, to notice turns
    sa.Column("isin", sa.Text, primary_key=True),
    sa.Column("trend", sa.Text, nullable=True),
    sa.Column("strong_but_falling", sa.Boolean, nullable=False),
)

market_events = sa.Table(
    "market_events", metadata,  # earnings reports per instrument (JSON list), with the series
    sa.Column("isin", sa.Text, primary_key=True),
    sa.Column("events", sa.Text, nullable=False),
)

instruments = sa.Table(
    "instruments", metadata,  # the screener's universe: ISINs tradable on gettex/Xetra
    sa.Column("isin", sa.Text, primary_key=True),
    sa.Column("listed", sa.Boolean, nullable=False),  # in the latest tradable list
    sa.Column("stock", sa.Boolean),  # None until classified
    sa.Column("name", sa.Text),
    sa.Column("tickers", sa.Text),  # comma-separated, as the market data source found them
    sa.Column("market_cap", sa.Numeric),  # EUR
    sa.Column("capped_on", sa.Date),
    sa.Column("sector", sa.Text),
    sa.Column("total", sa.Integer),
    sa.Column("gate", sa.Text),
    sa.Column("trend", sa.Text),
    sa.Column("axes", sa.Text),  # JSON
    sa.Column("pe", sa.Numeric),  # for sector medians
    sa.Column("revenue_cagr", sa.Numeric),
    sa.Column("scored_on", sa.Date),
)

briefing_state = sa.Table(
    "briefing_state", metadata,  # score and trend per stock at the last weekly briefing
    sa.Column("isin", sa.Text, primary_key=True),
    sa.Column("total", sa.Integer),
    sa.Column("trend", sa.Text),
)

briefings = sa.Table(
    "briefings", metadata,  # the AI summary of each weekly briefing, for the dashboard
    sa.Column("on", sa.Date, primary_key=True),
    sa.Column("summary", sa.Text, nullable=False),
    sa.Column("focus", sa.Text, nullable=False),  # JSON list
)

backtests = sa.Table(
    "backtests", metadata,  # results of each run of the backtests, for the dashboard
    sa.Column("run_on", sa.Date, primary_key=True),
    sa.Column("results", sa.Text, nullable=False),  # JSON
)

running_costs = sa.Table(
    "running_costs", metadata,  # what the account cost per calendar month, in EUR
    sa.Column("month", sa.Date, primary_key=True),
    sa.Column("eur", sa.Numeric, nullable=False),
)

reviews = sa.Table(
    "reviews", metadata,  # the annual reviews of the agent against the benchmark
    sa.Column("end", sa.Date, primary_key=True),
    sa.Column("verdict", sa.Text, nullable=False),
    sa.Column("results", sa.Text, nullable=False),  # JSON
    sa.Column("switch_off", sa.Boolean),  # the investor's decision; None: not decided
)

reported = sa.Table(
    "reported", metadata,  # earnings reports already covered in a post-earnings email
    sa.Column("isin", sa.Text, primary_key=True),
    sa.Column("on", sa.Date, primary_key=True),
)

previewed = sa.Table(
    "previewed", metadata,  # earnings reports already announced in a pre-earnings email
    sa.Column("isin", sa.Text, primary_key=True),
    sa.Column("on", sa.Date, primary_key=True),
)
