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


market_events = sa.Table(
    "market_events", metadata,  # earnings reports per instrument (JSON list), with the series
    sa.Column("isin", sa.Text, primary_key=True),
    sa.Column("events", sa.Text, nullable=False),
)


market_dividends = sa.Table(
    "market_dividends", metadata,  # DividendEvents per instrument (JSON list), for the calendar
    sa.Column("isin", sa.Text, primary_key=True),
    sa.Column("events", sa.Text, nullable=False),
)


# --- Scores: the watchlist and the screener's universe. ---

watchlist = sa.Table(
    "watchlist", metadata,  # instruments followed without holding them
    sa.Column("isin", sa.Text, primary_key=True),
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
    sa.Column("analyst_discount", sa.Numeric),  # % below the analysts' mean target (+ = below)
)

macro_events = sa.Table(
    "macro_events", metadata,  # central-bank decisions and US data releases, past and announced
    sa.Column("kind", sa.Text, primary_key=True),  # fomc, ecb, cpi, jobs, pce, gdp
    sa.Column("day", sa.Date, primary_key=True),
)

macro_readings = sa.Table(
    "macro_readings", metadata,  # what each market event was about: rates and data values
    sa.Column("kind", sa.Text, primary_key=True),  # fomc, ecb, cpi, jobs, pce, gdp
    sa.Column("day", sa.Date, primary_key=True),  # the event day
    sa.Column("data", sa.Text, nullable=False),  # JSON: {"before": reading, "after": reading}
)

theme_shocks = sa.Table(
    "theme_shocks", metadata,  # days a theme moved far more than normal, with headlines
    sa.Column("day", sa.Date, primary_key=True),
    sa.Column("theme", sa.Text, primary_key=True),  # or "portfolio"
    sa.Column("data", sa.Text, nullable=False),  # JSON: move, normal, movers, headlines, reason
)

storylines = sa.Table(
    "storylines", metadata,  # topics that build up over days; seeded, then edited or proposed
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("about", sa.Text, nullable=False),
    sa.Column("query", sa.Text, nullable=False),  # Google News search
    sa.Column("impacts", sa.Text, nullable=False),  # JSON: {theme or sub-theme: up|down}
    sa.Column("status", sa.Text, nullable=False),  # active, proposed (by Claude), stopped
    sa.Column("origin", sa.Text, nullable=False),  # seed, claude, you
    sa.Column("created", sa.Date, nullable=False),
)

storyline_days = sa.Table(
    "storyline_days", metadata,  # one storyline's headline count on one complete day
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("day", sa.Date, primary_key=True),
    sa.Column("count", sa.Integer, nullable=False),
    sa.Column("headlines", sa.Text, nullable=False),  # JSON: the newest few
    sa.Column("heat", sa.Text, nullable=True),  # as worked out in the evening after the day
    sa.Column("summary", sa.Text, nullable=True),  # Claude's line, when it was hot
)

# Columns added after a table was first created: create_all only creates missing tables.
_ADDED_COLUMNS = ("ALTER TABLE instruments ADD COLUMN IF NOT EXISTS analyst_discount NUMERIC",)


def create_schema(engine: sa.Engine) -> None:
    """Create missing tables and add columns introduced since; safe to run on every start."""
    metadata.create_all(engine)
    with engine.begin() as db:
        for statement in _ADDED_COLUMNS:
            db.execute(sa.text(statement))

# --- Inputs for the 12 portfolio rules. Rules work on logical positions named by ticker. ---

position_tickers = sa.Table(
    "position_tickers", metadata,  # ISIN → logical position; NVIDIA's share and CDR share one
    sa.Column("isin", sa.Text, primary_key=True),
    sa.Column("ticker", sa.Text, nullable=False),
)

profiles = sa.Table(
    "profiles", metadata,  # per logical position: theme, sub-theme and country (R5–R7)
    sa.Column("ticker", sa.Text, primary_key=True),
    sa.Column("theme", sa.Text, nullable=False),
    sa.Column("sub", sa.Text, nullable=False),
    sa.Column("country", sa.Text, nullable=False),  # ISO 3166 alpha-2
    sa.Column("speculative", sa.Boolean, nullable=False),  # forces the Speculative bucket
    sa.Column("scalable_tag", sa.Text, nullable=True),  # the bucket tagged in Scalable
)

lookthrough = sa.Table(
    "lookthrough", metadata,  # share of an ETF counted toward a theme (R5), 0–1
    sa.Column("ticker", sa.Text, primary_key=True),
    sa.Column("theme", sa.Text, primary_key=True),
    sa.Column("weight", sa.Numeric, nullable=False),
)

sws_values = sa.Table(
    "sws_values", metadata,  # Simply Wall St numbers as entered, one row per pull
    sa.Column("ticker", sa.Text, primary_key=True),
    sa.Column("pulled_on", sa.Date, primary_key=True),
    sa.Column("discount_pct", sa.Numeric, nullable=False),  # + = below fair value
    sa.Column("growth_pct", sa.Numeric, nullable=False),  # forecast annual earnings growth
    sa.Column("weekly_vol_pct", sa.Numeric, nullable=True),
    sa.Column("health_score", sa.Integer, nullable=True),  # 0–6
    sa.Column("future_score", sa.Integer, nullable=True),  # 0–6
    sa.Column("analyst_count", sa.Integer, nullable=True),
    sa.Column("profitable", sa.Boolean, nullable=True),
)

sws_snapshot = sa.Table(
    "sws_snapshot", metadata,  # the latest row of an SWS portfolio export, per ISIN
    sa.Column("isin", sa.Text, primary_key=True),
    sa.Column("pulled_on", sa.Date, nullable=False),
    sa.Column("symbol", sa.Text, nullable=False),  # SWS's listing code, e.g. MSF, AMAD.F
    sa.Column("company", sa.Text, nullable=False),
    sa.Column("data", sa.Text, nullable=False),  # JSON: valuation, growth, snowflake, dividends
)

ratings = sa.Table(
    "ratings", metadata,  # rating history: R9 needs the rating on the day of each buy
    sa.Column("ticker", sa.Text, primary_key=True),
    sa.Column("updated", sa.Date, primary_key=True),
    sa.Column("rating", sa.Text, nullable=False),
    sa.Column("note", sa.Text, nullable=False),
)

rule_state = sa.Table(
    "rule_state", metadata,  # dates rules carry from one run to the next
    sa.Column("rule_id", sa.Text, primary_key=True),
    sa.Column("ticker", sa.Text, primary_key=True),
    sa.Column("first_flagged", sa.Date, nullable=True),  # R3: under the minimum since
    sa.Column("review_due", sa.Date, nullable=True),  # R8: written thesis review due by
)  # R12 keeps its brake start as first_flagged under ticker "PORTFOLIO"

roles_table = sa.Table(
    "roles", metadata,  # each stock's role, changed only by a run of weekly scorings or by hand
    sa.Column("ticker", sa.Text, primary_key=True),
    sa.Column("role", sa.Text, nullable=True),  # in force
    sa.Column("pending", sa.Text, nullable=True),  # a different role the scorings point to
    sa.Column("streak", sa.Integer, nullable=False),  # weekly scorings in a row for `pending`
    sa.Column("override", sa.Text, nullable=True),  # set by hand; wins over the data
)
