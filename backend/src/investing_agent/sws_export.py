"""Simply Wall St portfolio exports (the holdings CSV of a portfolio there).

Only the per-company numbers are used: SWS's fair value and discount, growth forecasts,
the snowflake (five 0-6 scores), profitability and dividend dates. Share counts in the
export are ignored: Scalable's CSV is the one source of truth for what is held.

Rows are matched to the app's holdings and watchlist by company name, because SWS shows its
own listing codes (MSF for Microsoft in Frankfurt, AMAD.F for Amadeus over the counter).
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import sqlalchemy as sa

from investing_agent.market import Fundamentals
from investing_agent.store import sws_snapshot

AXES = ("value", "future", "past", "health", "dividends")
_STOPWORDS = {
    "inc", "incorporated", "corp", "corporation", "co", "company", "plc", "sa", "se", "ag",
    "nv", "ltd", "limited", "holdings", "holding", "group", "the", "a", "adr", "cdr", "gdr",
    "class", "de", "cv", "sab", "oyj", "asa", "ab", "publ", "spa", "and", "shares",
}
REQUIRED = {"Symbol", "Company", "Discount %", "Value Score", "Health Score"}


@dataclass(frozen=True)
class ExportRow:
    symbol: str
    company: str
    last_price: Decimal | None
    fair_value: Decimal | None
    discount_pct: Decimal | None  # + = below SWS fair value
    growth_pct: Decimal | None  # forecast annual earnings growth
    revenue_growth_pct: Decimal | None
    pe: Decimal | None
    forward_pe: Decimal | None
    dividend_yield_pct: Decimal | None
    net_margin_pct: Decimal | None
    roe_pct: Decimal | None
    debt_to_equity_pct: Decimal | None
    snowflake: dict[str, int]
    ex_dividend: date | None
    pay_date: date | None

    @property
    def total(self) -> int:
        return sum(self.snowflake.values())

    @property
    def fund(self) -> bool:
        """ETFs and ETCs come with an empty snowflake and no P/E."""
        return self.total == 0 and self.pe is None

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        for key, value in data.items():
            if isinstance(value, Decimal):
                data[key] = str(value)
            elif isinstance(value, date):
                data[key] = value.isoformat()
        return data


def _number(text: str | None) -> Decimal | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _percent(text: str | None) -> Decimal | None:
    """SWS exports percentages as fractions: 0.42 is 42%."""
    value = _number(text)
    return None if value is None else value * 100


def _date(text: str | None) -> date | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def parse(content: bytes) -> list[ExportRow]:
    """One SWS holdings export. Raises ValueError when the file is not one."""
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    if reader.fieldnames is None or not REQUIRED <= set(reader.fieldnames):
        raise ValueError("not a Simply Wall St portfolio export (holdings CSV)")
    rows = []
    for raw in reader:
        if not (raw.get("Company") or "").strip():
            continue
        rows.append(ExportRow(
            symbol=raw["Symbol"].strip(), company=raw["Company"].strip(),
            last_price=_number(raw.get("Last Price")), fair_value=_number(raw.get("Fair Value")),
            discount_pct=_percent(raw.get("Discount %")),
            growth_pct=_percent(raw.get("Future E. Growth %")),
            revenue_growth_pct=_percent(raw.get("Est. R. Growth %")),
            pe=_number(raw.get("P/E Ratio")), forward_pe=_number(raw.get("Fwd P/E")),
            dividend_yield_pct=_percent(raw.get("Div. Yield %")),
            net_margin_pct=_percent(raw.get("Net Margin %")),
            roe_pct=_percent(raw.get("ROE %")),
            debt_to_equity_pct=_percent(raw.get("Debt to Equity %")),
            snowflake={axis: int(_number(raw.get(f"{name} Score")) or 0) for axis, name in
                       zip(AXES, ("Value", "Future", "Past", "Health", "Dividend"), strict=True)},
            ex_dividend=_date(raw.get("Ex-Dividend")), pay_date=_date(raw.get("Div. Pay Date"))))
    return rows


def words(name: str) -> list[str]:
    """A company name reduced to its distinctive words: 'Alibaba Group ADR' -> ['alibaba']."""
    cleaned = re.sub(r"[^a-z0-9 ]+", " ", name.lower().replace("&", " and "))
    return [w for w in cleaned.split() if w not in _STOPWORDS and len(w) > 1]


def _same(x: str, y: str) -> bool:
    """Equal, or one abbreviates the other ('manufact' and 'manufacturing')."""
    return x == y or (len(x) >= 4 and y.startswith(x)) or (len(y) >= 4 and x.startswith(y))


def _overlap(a: list[str], b: list[str]) -> int:
    """How many words two names share when the shorter one starts the longer one; a lone
    word must be at least three letters ('Sea', not 'Li')."""
    shorter = min(len(a), len(b))
    if shorter == 0 or not all(_same(a[i], b[i]) for i in range(shorter)):
        return 0
    if shorter == 1 and len(a[0]) < 3:
        return 0
    return shorter


DISAGREE_POINTS = Decimal(25)  # SWS discount and the analysts' upside this far apart: say so


def load(engine: sa.Engine) -> dict[str, tuple[date, dict[str, Any]]]:
    """The stored export rows by ISIN: (pulled on, the row as JSON)."""
    with engine.connect() as db:
        return {r.isin: (r.pulled_on, json.loads(r.data))
                for r in db.execute(sa.select(sws_snapshot))}


def rank_bonus(discount_pct: Decimal | None) -> int:
    """Points added to the 30-point score when ranking: a clear discount to fair value helps,
    trading above it costs."""
    if discount_pct is None:
        return 0
    if discount_pct >= 20:
        return 2
    if discount_pct >= 10:
        return 1
    return -2 if discount_pct < 0 else 0


def view(isin: str, snapshot: Mapping[str, tuple[date, dict[str, Any]]],
         company: Fundamentals | None, today: date, stale_days: int) -> dict[str, Any]:
    """SWS's numbers for one ISIN next to the analysts' (Yahoo): the discount each implies,
    whether they disagree, and the snowflake."""
    analyst = None
    if company is not None and company.price and company.target_price:
        analyst = (company.target_price - company.price) / company.target_price * 100
    found = snapshot.get(isin)
    if found is None:
        return {"sws": None, "analyst_discount_pct": None if analyst is None else
                f"{analyst:.1f}"}
    pulled_on, data = found
    discount = Decimal(data["discount_pct"]) if data.get("discount_pct") else None
    return {
        "sws": {"symbol": data["symbol"], "pulled_on": pulled_on.isoformat(),
                "stale": (today - pulled_on).days > stale_days,
                "discount_pct": None if discount is None else f"{discount:.1f}",
                "snowflake": data["snowflake"], "total": sum(data["snowflake"].values()),
                "growth_pct": data.get("growth_pct"), "pe": data.get("pe"),
                "forward_pe": data.get("forward_pe"),
                "dividend_yield_pct": data.get("dividend_yield_pct"),
                "ex_dividend": data.get("ex_dividend"), "pay_date": data.get("pay_date")},
        "analyst_discount_pct": None if analyst is None else f"{analyst:.1f}",
        "disagree": discount is not None and analyst is not None
        and abs(discount - analyst) >= DISAGREE_POINTS,
    }


def match(rows: list[ExportRow], names: Mapping[str, list[str]]
          ) -> tuple[dict[str, ExportRow], list[ExportRow]]:
    """Each ISIN (with its known names) to the export row that names the same company:
    the one sharing the most leading words. Rows no ISIN claimed come back as unmatched."""
    matched: dict[str, ExportRow] = {}
    used: set[int] = set()
    for isin, aliases in names.items():
        best, score = None, 0
        for i, row in enumerate(rows):
            if row.fund:
                continue
            row_words = words(row.company)
            s = max((_overlap(row_words, words(alias)) for alias in aliases), default=0)
            if s > score:
                best, score = i, s
        if best is not None:
            matched[isin] = rows[best]
            used.add(best)
    claimed = {words(rows[i].company)[:3].__repr__() for i in used}
    unmatched = [r for i, r in enumerate(rows) if i not in used and not r.fund
                 and repr(words(r.company)[:3]) not in claimed]  # a second listing is no gap
    return matched, unmatched
