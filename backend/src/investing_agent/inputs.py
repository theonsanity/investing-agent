"""Inputs for the 12 portfolio rules: thresholds, theme map, SWS numbers and ratings.

Rules work on logical positions named by ticker. A holding's ISIN maps to one ticker, and
several ISINs may share it (NVIDIA's share and its CDR are one NVDA position).
Thresholds come from rules.yaml; everything else is entered on the Inputs screen.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import cache
from pathlib import Path
from typing import Any, Literal

import sqlalchemy as sa
import yaml
from fastapi import APIRouter, HTTPException, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from sqlalchemy.dialects.postgresql import insert

from investing_agent import sws_export
from investing_agent.market import Listing
from investing_agent.scalable import Holding
from investing_agent.store import (instruments, lookthrough, position_tickers, profiles, ratings,
                                   sws_snapshot, sws_values, watchlist)
from investing_agent.tax import AssetClass

RULES_FILE = Path(__file__).with_name("rules.yaml")
SEED_FILE = Path(__file__).with_name("themes_seed.yaml")

Role = Literal["Compounder", "Growth", "Cyclical", "Value", "Steady", "Speculative", "ETF"]
Rating = Literal["Strong Buy", "Buy", "Accumulate", "Hold", "Wait", "Sell", "Strong Sell",
                 "Avoid"]

# SWS percentages sometimes arrive as fractions (0.335 for 33.5%). A value this small or
# smaller is taken as a fraction and multiplied by 100 (spec §2.3).
FRACTION_LIMIT = Decimal("1.5")


# --- Thresholds (rules.yaml) ---

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Band(_Strict):
    warn_pct: Decimal
    breach_pct: Decimal

    @model_validator(mode="after")
    def _ordered(self) -> Band:
        if self.warn_pct > self.breach_pct:
            raise ValueError("warn_pct must not exceed breach_pct")
        return self


class SingleName(Band):
    trim_to_pct: Decimal


class CountryCap(Band):
    exclude: list[str]


class VolatilityStep(_Strict):
    max_weekly_vol: Decimal
    mult: Decimal = Field(gt=0, le=1)


class ThesisReview(_Strict):
    review_pct: Decimal
    exit_pct: Decimal
    spec_exit_pct: Decimal
    review_days: int = Field(gt=0)
    note_max_age_days: int = Field(gt=0)


class DrawdownBrake(_Strict):
    trigger_pct: Decimal
    release_pct: Decimal
    allowed_roles: list[Role]


class RoleRules(_Strict):
    compounder_health: int
    compounder_past: int
    compounder_total: int
    growth_min: int
    value_min: int
    value_growth_max: int
    cyclical_drop_pct: Decimal
    cyclical_revenue_drop_pct: Decimal
    cyclical_subthemes: list[str]


class RoleLimits(_Strict):
    max_eur: Decimal | None = None
    min_pct: Decimal | None = Field(default=None, ge=0, le=100)
    max_pct: Decimal | None = Field(default=None, ge=0, le=100)


class ValuationSignal(_Strict):
    buy_zone_discount: Decimal
    strong_discount: Decimal = Decimal(40)  # a strong opportunity: this far below fair value


class Thresholds(_Strict):
    single_name: SingleName
    min_position_eur: Decimal
    min_position_grace_days: int
    max_stocks: int
    volatility_multipliers: list[VolatilityStep] = Field(min_length=1)
    vol_tolerance_pct: Decimal
    theme_cap: Band
    subtheme_cap: Band
    country_cap: CountryCap
    thesis_review: ThesisReview
    cooloff_days: int
    tranche_fraction: Decimal = Field(gt=0, le=1)
    drawdown_brake: DrawdownBrake
    sws_stale_days: int
    history_days: int = Field(gt=0)
    role_rules: RoleRules
    role_change_weeks: int = Field(gt=0)
    roles: dict[Role, RoleLimits]
    valuation_signal: ValuationSignal

    @model_validator(mode="after")
    def _consistent(self) -> Thresholds:
        limits = [s.max_weekly_vol for s in self.volatility_multipliers]
        if limits != sorted(limits):
            raise ValueError("volatility_multipliers must be in ascending max_weekly_vol")
        missing = set(Role.__args__) - set(self.roles)  # type: ignore[attr-defined]
        if missing:
            raise ValueError(f"roles missing from rules.yaml: {', '.join(sorted(missing))}")
        return self


def load_thresholds(text: str) -> Thresholds:
    return Thresholds.model_validate(yaml.safe_load(text))


@cache
def thresholds() -> Thresholds:
    return load_thresholds(RULES_FILE.read_text())


# --- Entered data ---

def _ticker(value: str) -> str:
    cleaned = value.strip().upper()
    if not cleaned:
        raise ValueError("ticker is empty")
    return cleaned


def as_percent(value: Decimal) -> Decimal:
    """33.5 stays 33.5; 0.335 becomes 33.5."""
    return value * 100 if abs(value) <= FRACTION_LIMIT else value


class SwsRow(BaseModel):
    ticker: str
    discount_pct: Decimal  # + = below SWS fair value
    growth_pct: Decimal  # forecast annual earnings growth
    weekly_vol_pct: Decimal | None = Field(default=None, ge=0)
    health_score: int | None = Field(default=None, ge=0, le=6)
    future_score: int | None = Field(default=None, ge=0, le=6)
    analyst_count: int | None = Field(default=None, ge=0)
    profitable: bool | None = None

    _ticker = field_validator("ticker")(_ticker)

    @field_validator("discount_pct", "growth_pct")
    @classmethod
    def _percent(cls, value: Decimal) -> Decimal:
        return as_percent(value)


class SwsUpload(BaseModel):
    pulled_on: date
    rows: list[SwsRow] = Field(min_length=1)


class Profile(BaseModel):
    theme: str = Field(min_length=1)
    sub: str = Field(min_length=1)
    country: str = Field(pattern=r"^[A-Za-z]{2}$")
    speculative: bool = False
    scalable_tag: str | None = None  # no longer used: roles replaced the Scalable buckets

    @field_validator("theme", "sub")
    @classmethod
    def _name(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("country")
    @classmethod
    def _country(cls, value: str) -> str:
        return value.upper()


class Lookthrough(BaseModel):
    weights: dict[str, Decimal]  # theme → share of the ETF, 0–1

    @field_validator("weights")
    @classmethod
    def _shares(cls, weights: dict[str, Decimal]) -> dict[str, Decimal]:
        if any(not 0 <= w <= 1 for w in weights.values()):
            raise ValueError("each weight must be between 0 and 1")
        if sum(weights.values(), Decimal(0)) > 1:
            raise ValueError("weights must not add up to more than 1")
        return {theme.strip().lower(): w for theme, w in weights.items()}


class RatingEntry(BaseModel):
    rating: Rating
    updated: date | None = None  # default: today
    note: str = ""


ISIN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")


def looks_like_isin(text: str) -> bool:
    return bool(ISIN.match(text.strip().upper()))


class TickerEntry(BaseModel):
    ticker: str

    _ticker = field_validator("ticker")(_ticker)

    @field_validator("ticker")
    @classmethod
    def _not_an_isin(cls, value: str) -> str:
        if looks_like_isin(value):
            raise ValueError("that is an ISIN, not a ticker: enter the ticker, e.g. NVDA, or "
                             "leave it empty and press Match tickers")
        return value


# --- SWS CSV ---

def _cell(text: str | None) -> str | None:
    """Scalable-style quirks also show up in hand-made CSVs: '-12.50 and 12,50."""
    if text is None:
        return None
    cleaned = text.strip().lstrip("'").strip()
    return cleaned or None


def _number(text: str | None, decimal_comma: bool) -> Decimal | None:
    cleaned = _cell(text)
    if cleaned is None:
        return None
    cleaned = cleaned.rstrip("%").strip()
    if decimal_comma:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    try:
        return Decimal(cleaned)
    except InvalidOperation as error:
        raise ValueError(f"not a number: {text!r}") from error


def _flag(text: str | None) -> bool | None:
    cleaned = _cell(text)
    if cleaned is None:
        return None
    if cleaned.lower() in ("true", "yes", "y", "1", "ja"):
        return True
    if cleaned.lower() in ("false", "no", "n", "0", "nein"):
        return False
    raise ValueError(f"not yes/no: {text!r}")


SWS_NUMBERS = ("discount_pct", "growth_pct", "weekly_vol_pct", "health_score", "future_score",
               "analyst_count")


def parse_sws_csv(content: bytes) -> list[SwsRow]:
    """Columns: ticker, discount_pct, growth_pct, weekly_vol_pct, health_score, future_score,
    analyst_count, profitable (the last five optional). Comma or semicolon separated; with
    semicolons, numbers may use decimal commas."""
    text = content.decode("utf-8-sig")
    first = text.splitlines()[0] if text else ""
    delimiter = ";" if first.count(";") > first.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if reader.fieldnames is None or not {"ticker", "discount_pct", "growth_pct"} <= {
            f.strip().lower() for f in reader.fieldnames}:
        raise ValueError("the CSV needs the columns ticker, discount_pct and growth_pct")
    rows: list[SwsRow] = []
    for line, raw in enumerate(reader, start=2):
        record = {k.strip().lower(): v for k, v in raw.items() if k}
        if not _cell(record.get("ticker")):
            continue
        try:
            values: dict[str, Any] = {"ticker": _cell(record["ticker"])}
            for name in SWS_NUMBERS:
                values[name] = _number(record.get(name), delimiter == ";")
            values["profitable"] = _flag(record.get("profitable"))
            rows.append(SwsRow.model_validate(
                {k: v for k, v in values.items() if v is not None}))
        except (ValueError, ValidationError) as error:
            raise ValueError(f"line {line}: {error}") from error
    if not rows:
        raise ValueError("the CSV has no rows")
    return rows


# --- Seeding the theme map ---

@dataclass(frozen=True)
class SeedStock:
    profile: Profile
    isins: tuple[str, ...]


@dataclass(frozen=True)
class SeedEtf:
    match: str
    weights: dict[str, Decimal]


@dataclass(frozen=True)
class Seed:
    stocks: dict[str, SeedStock]
    etfs: dict[str, SeedEtf]


def load_seed(text: str) -> Seed:
    data = yaml.safe_load(text)
    stocks = {}
    for ticker, entry in data["stocks"].items():
        isins = tuple(entry.pop("isins", ()))
        stocks[_ticker(str(ticker))] = SeedStock(Profile.model_validate(entry), isins)
    etfs = {_ticker(label): SeedEtf(entry["match"],
                                    Lookthrough(weights=entry["lookthrough"]).weights)
            for label, entry in data["etfs"].items()}
    return Seed(stocks, etfs)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def match_ticker(holding: Holding, seed: Seed, listing: Listing | None) -> tuple[str | None, bool]:
    """(ticker, from the seed) for a holding. Seed ISINs first, then ETF names, then the
    tickers OpenFIGI reports: a seed ticker wins; otherwise the US ticker names the position."""
    for ticker, stock in seed.stocks.items():
        if holding.isin in stock.isins:
            return ticker, True
    if holding.asset is AssetClass.EQUITY_ETF:
        for label, etf in seed.etfs.items():
            if _words(etf.match) <= _words(holding.name):
                return label, True
        return None, False
    if listing is None:
        return None, False
    us = [t for t in listing.tickers if not t.endswith(".DE")]
    german = [t.removesuffix(".DE") for t in listing.tickers if t.endswith(".DE")]
    for candidate in (*us, *german):
        if candidate in seed.stocks:
            return candidate, True
    return (us[0], False) if us else (None, False)


# --- API ---

def _latest_by_ticker(rows: Sequence[sa.Row[Any]], when: str) -> dict[str, sa.Row[Any]]:
    latest: dict[str, sa.Row[Any]] = {}
    for row in sorted(rows, key=lambda r: getattr(r, when)):
        latest[row.ticker] = row
    return latest


def _text(value: Decimal | None) -> str | None:
    return None if value is None else f"{value.normalize():f}"


def router(engine: sa.Engine, holdings: Callable[[], list[Holding]],
           describe: Callable[[Sequence[str]], Mapping[str, Listing]],
           clock: Callable[[], datetime],
           on_change: Callable[[], None] = lambda: None
           ) -> tuple[APIRouter, Callable[[], dict[str, Any]]]:
    """`holdings` lists the open positions; `describe` looks ISINs up (OpenFIGI);
    `on_change` runs after every change, e.g. to rewrite the live check's snapshot.
    Also returns the ticker matching, for the scheduled jobs."""
    api = APIRouter(prefix="/inputs")

    @api.get("")
    def get_inputs() -> dict[str, Any]:
        limits = thresholds()
        today = clock().date()
        with engine.connect() as db:
            tickers = {r.isin: r.ticker for r in db.execute(sa.select(position_tickers))}
            profile_rows = db.execute(sa.select(profiles).order_by(profiles.c.ticker)).all()
            weights: dict[str, dict[str, str | None]] = {}
            for r in db.execute(sa.select(lookthrough).order_by(lookthrough.c.ticker,
                                                                 lookthrough.c.theme)):
                weights.setdefault(r.ticker, {})[r.theme] = _text(r.weight)
            sws = _latest_by_ticker(db.execute(sa.select(sws_values)).all(), "pulled_on")
            rated = _latest_by_ticker(db.execute(sa.select(ratings)).all(), "updated")
        known = {r.ticker for r in profile_rows} | set(weights)
        return {
            "thresholds": limits.model_dump(mode="json"),
            "positions": [{"isin": h.isin, "name": h.name, "ticker": tickers.get(h.isin),
                           "etf": h.asset is AssetClass.EQUITY_ETF,
                           "mapped": tickers.get(h.isin) in known}
                          for h in holdings()],
            "profiles": [{"ticker": r.ticker, "theme": r.theme, "sub": r.sub,
                          "country": r.country, "speculative": r.speculative,
                          "scalable_tag": r.scalable_tag} for r in profile_rows],
            "lookthrough": weights,
            "sws": [{"ticker": r.ticker, "pulled_on": r.pulled_on.isoformat(),
                     "discount_pct": _text(r.discount_pct), "growth_pct": _text(r.growth_pct),
                     "weekly_vol_pct": _text(r.weekly_vol_pct),
                     "health_score": r.health_score, "future_score": r.future_score,
                     "analyst_count": r.analyst_count, "profitable": r.profitable,
                     "stale": (today - r.pulled_on).days > limits.sws_stale_days}
                    for _, r in sorted(sws.items())],
            "ratings": [{"ticker": r.ticker, "rating": r.rating,
                         "updated": r.updated.isoformat(), "note": r.note}
                        for _, r in sorted(rated.items())],
            "sws_export": export_summary(),
        }

    def export_summary() -> dict[str, Any]:
        with engine.connect() as db:
            rows = db.execute(sa.select(sws_snapshot.c.pulled_on)).all()
        latest = max((r.pulled_on for r in rows), default=None)
        return {"companies": len(rows), "pulled_on": latest.isoformat() if latest else None,
                "stale": latest is not None
                and (clock().date() - latest).days > thresholds().sws_stale_days}

    @api.post("/sws/export")
    def post_sws_export(files: list[UploadFile],
                        pulled_on: date | None = Query(None)) -> dict[str, Any]:
        """One or more SWS portfolio exports. Each company row is matched to a holding or a
        watched stock by name and kept per ISIN; for holdings it also becomes the SWS numbers
        the rules use. Funds are skipped; share counts are ignored."""
        day = pulled_on or clock().date()
        rows: list[sws_export.ExportRow] = []
        for upload in files:
            try:
                rows += sws_export.parse(upload.file.read())
            except (ValueError, UnicodeDecodeError) as error:
                raise HTTPException(400, f"{upload.filename}: {error}") from error
        with engine.connect() as db:
            tickers = {r.isin: r.ticker for r in db.execute(sa.select(position_tickers))}
            watched = set(db.scalars(sa.select(watchlist.c.isin)))
            held = {h.isin: h.name for h in holdings()
                    if h.asset is not AssetClass.EQUITY_ETF}
            known = dict(db.execute(sa.select(instruments.c.isin, instruments.c.name).where(
                instruments.c.isin.in_(sorted(watched | set(held))))).all())
        names = {isin: [n for n in (held.get(isin), known.get(isin)) if n]
                 for isin in sorted(watched | set(held))}
        matched, unmatched = sws_export.match(rows, names)
        values: dict[str, dict[str, Any]] = {}
        for isin, row in matched.items():
            ticker = tickers.get(isin)
            if isin in held and ticker and row.discount_pct is not None \
                    and row.growth_pct is not None and ticker not in values:
                values[ticker] = {
                    "ticker": ticker, "pulled_on": day, "discount_pct": row.discount_pct,
                    "growth_pct": row.growth_pct, "weekly_vol_pct": None,
                    "health_score": row.snowflake["health"],
                    "future_score": row.snowflake["future"], "analyst_count": None,
                    "profitable": None if row.net_margin_pct is None else row.net_margin_pct > 0}
        with engine.begin() as db:
            for isin, row in matched.items():
                record = {"isin": isin, "pulled_on": day, "symbol": row.symbol,
                          "company": row.company, "data": json.dumps(row.to_json())}
                db.execute(insert(sws_snapshot).values(record).on_conflict_do_update(
                    index_elements=["isin"], set_=record))
            for value in values.values():
                db.execute(insert(sws_values).values(value).on_conflict_do_update(
                    index_elements=["ticker", "pulled_on"], set_=value))
        on_change()
        return {"matched": len(matched), "rules_numbers": len(values),
                "funds_skipped": sum(1 for r in rows if r.fund),
                "unmatched": sorted({f"{r.company} ({r.symbol})" for r in unmatched}),
                "missing": sorted(i for i in names if i not in matched)}

    @api.put("/tickers/{isin}")
    def put_ticker(isin: str, entry: TickerEntry) -> TickerEntry:
        with engine.begin() as db:
            db.execute(insert(position_tickers).values(isin=isin, ticker=entry.ticker)
                       .on_conflict_do_update(index_elements=["isin"],
                                              set_={"ticker": entry.ticker}))
        on_change()
        return entry

    @api.delete("/tickers/{isin}")
    def delete_ticker(isin: str) -> dict[str, str]:
        """Forget a holding's ticker; Match tickers then looks it up again."""
        with engine.begin() as db:
            db.execute(sa.delete(position_tickers).where(position_tickers.c.isin == isin))
        on_change()
        return {"isin": isin}

    @api.put("/profiles/{ticker}")
    def put_profile(ticker: str, profile: Profile) -> Profile:
        values = profile.model_dump()
        with engine.begin() as db:
            db.execute(insert(profiles).values(ticker=_ticker(ticker), **values)
                       .on_conflict_do_update(index_elements=["ticker"], set_=values))
        on_change()
        return profile

    @api.put("/lookthrough/{ticker}")
    def put_lookthrough(ticker: str, entry: Lookthrough) -> Lookthrough:
        with engine.begin() as db:
            db.execute(sa.delete(lookthrough).where(lookthrough.c.ticker == _ticker(ticker)))
            if entry.weights:
                db.execute(insert(lookthrough).values(
                    [{"ticker": _ticker(ticker), "theme": t, "weight": w}
                     for t, w in entry.weights.items()]))
        on_change()
        return entry

    def store_sws(upload: SwsUpload) -> dict[str, int]:
        values = [{**row.model_dump(), "pulled_on": upload.pulled_on} for row in upload.rows]
        tickers = [v["ticker"] for v in values]
        if len(set(tickers)) != len(tickers):
            raise HTTPException(400, "a ticker appears more than once")
        with engine.begin() as db:
            for value in values:
                db.execute(insert(sws_values).values(value).on_conflict_do_update(
                    index_elements=["ticker", "pulled_on"], set_=value))
        on_change()
        return {"stored": len(values)}

    @api.post("/sws")
    def post_sws(upload: SwsUpload) -> dict[str, int]:
        return store_sws(upload)

    @api.post("/sws/csv")
    def post_sws_csv(file: UploadFile, pulled_on: date = Query()) -> dict[str, int]:
        try:
            rows = parse_sws_csv(file.file.read())
        except (ValueError, UnicodeDecodeError) as error:
            raise HTTPException(400, str(error)) from error
        return store_sws(SwsUpload(pulled_on=pulled_on, rows=rows))

    @api.put("/ratings/{ticker}")
    def put_rating(ticker: str, entry: RatingEntry) -> dict[str, str]:
        updated = entry.updated or clock().date()
        values = {"rating": entry.rating, "note": entry.note}
        with engine.begin() as db:
            db.execute(insert(ratings).values(ticker=_ticker(ticker), updated=updated, **values)
                       .on_conflict_do_update(index_elements=["ticker", "updated"], set_=values))
        on_change()
        return {"ticker": _ticker(ticker), "updated": updated.isoformat(), **values}

    @api.post("/seed")
    def seed_inputs() -> dict[str, Any]:
        """Adds the starting theme map and matches unmapped holdings to tickers. Never
        overwrites a ticker entered by hand, except an ISIN saved as a ticker: that is no
        ticker, so it is matched again."""
        seed = load_seed(SEED_FILE.read_text())
        open_positions = holdings()
        with engine.connect() as db:
            known = {r.isin for r in db.execute(sa.select(position_tickers))
                     if not looks_like_isin(r.ticker)}
            weighted = {r.ticker for r in db.execute(sa.select(lookthrough.c.ticker))}
        todo = [h for h in open_positions if h.isin not in known]
        lookup = [h.isin for h in todo if h.asset is AssetClass.STOCK
                  and not any(h.isin in s.isins for s in seed.stocks.values())]
        listings = describe(lookup) if lookup else {}
        matched: dict[str, str] = {}
        needs_profile: list[dict[str, str]] = []
        unmatched: list[dict[str, str]] = []
        for h in todo:
            ticker, _ = match_ticker(h, seed, listings.get(h.isin))
            if ticker is None:
                unmatched.append({"isin": h.isin, "name": h.name})
                continue
            matched[h.isin] = ticker
        with engine.begin() as db:
            for ticker, stock in seed.stocks.items():
                db.execute(insert(profiles).values(ticker=ticker, **stock.profile.model_dump())
                           .on_conflict_do_nothing(index_elements=["ticker"]))
            for label, etf in seed.etfs.items():
                if label not in weighted:
                    db.execute(insert(lookthrough).values(
                        [{"ticker": label, "theme": t, "weight": w}
                         for t, w in etf.weights.items()]))
            for isin, ticker in matched.items():
                db.execute(insert(position_tickers).values(isin=isin, ticker=ticker)
                           .on_conflict_do_update(index_elements=["isin"],
                                                  set_={"ticker": ticker}))
            described = ({r.ticker for r in db.execute(sa.select(profiles.c.ticker))}
                         | {r.ticker for r in db.execute(sa.select(lookthrough.c.ticker))})
            names = {h.isin: h.name for h in open_positions}
            for isin, ticker in sorted(db.execute(sa.select(position_tickers)).all()):
                if isin in names and ticker not in described:
                    needs_profile.append({"isin": isin, "name": names[isin], "ticker": ticker})
        on_change()
        return {"matched": matched, "needs_profile": needs_profile, "unmatched": unmatched}

    return api, seed_inputs
