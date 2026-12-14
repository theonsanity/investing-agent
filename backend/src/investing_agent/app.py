"""HTTP API: the only entry point for the web app. One job: the 12 portfolio rules."""

from __future__ import annotations

import dataclasses
import json
import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

import sqlalchemy as sa
from fastapi import FastAPI, HTTPException, UploadFile
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.dialects.postgresql import insert

from investing_agent import (benchmark, events, inputs, live, macro, opportunities, pretrade,
                             risk, scalable, scoring, shocks, storylines, sws_export, tax, universe)
from investing_agent import book as books
from investing_agent.roles import LABELS
from investing_agent.mail import Email, EmailSender, LogSender
from investing_agent.market import MarketData
from investing_agent.market_store import StoredMarket
from investing_agent.inputs import thresholds
from investing_agent.rules import (FOOTER, RULE_NAMES, SEVERITY, Finding, Review, evaluate,
                                    explain)
from investing_agent.store import broker_rows, instruments, settings, uploads, watchlist

log = logging.getLogger(__name__)


class Settings(BaseModel):
    sparerpauschbetrag: Decimal = Field(default=tax.SPARERPAUSCHBETRAG, ge=0)
    benchmark_isin: str = "IE00B4L5Y983"  # iShares Core MSCI World


class TradeRequest(BaseModel):
    side: Literal["buy", "sell"]
    ticker: str = Field(min_length=1)
    amount: Decimal | None = Field(default=None, gt=0)  # EUR, for a buy
    shares: Decimal | None = Field(default=None, gt=0)  # for a sell

    @model_validator(mode="after")
    def _size(self) -> TradeRequest:
        if self.side == "buy" and self.amount is None:
            raise ValueError("a buy needs an amount in EUR")
        if self.side == "sell" and self.shares is None:
            raise ValueError("a sell needs a number of shares")
        return self


class StorylineChange(BaseModel):
    """A new storyline, or changes to one; fields left out stay as they are."""
    name: str | None = Field(default=None, min_length=1, max_length=80)
    about: str | None = Field(default=None, max_length=300)
    query: str | None = Field(default=None, min_length=2, max_length=80)
    impacts: dict[str, Literal["up", "down"]] | None = None
    status: Literal["active", "proposed", "stopped"] | None = None


class CashEntry(BaseModel):
    amount: Decimal = Field(ge=0)  # EUR the Scalable app shows as cash, savings included


class RoleChoice(BaseModel):
    role: Literal["Compounder", "Growth", "Cyclical", "Value", "Steady", "Speculative"] | None


STALE_AFTER = timedelta(days=7)
OPPORTUNITIES = "opportunities.json"  # blob: each opportunity's level at the last email
UPLOAD_BATCH = 100  # rows per insert; keeps each statement under the Data API's size cap
DB_FREE_JOBS = frozenset({"live-check"})  # may run while the database sleeps


def _shares(quantity: Decimal) -> str:
    """10 → "10", 4.500 → "4.5" (plain normalize() would print 1E+1)."""
    return f"{quantity.normalize():f}"


def _money(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.2f}"


def _percent(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.1f}"


def _finding(f: Finding, known: dict[str, str] | None = None) -> dict[str, Any]:
    measured = _money(f.measured) if f.unit == "EUR" else (
        _shares(f.measured) if f.unit == "count" and f.measured is not None else _percent(f.measured))
    threshold = _money(f.threshold) if f.unit == "EUR" else (
        _shares(f.threshold) if f.unit == "count" and f.threshold is not None
        else _percent(f.threshold))
    return {"rule": f.rule, "name": RULE_NAMES[f.rule], "status": f.status, "subject": f.subject,
            "message": f.message, "measured": measured, "threshold": threshold, "unit": f.unit,
            "options": list(f.options),
            "new": None if known is None else SEVERITY[f.status] > SEVERITY[known.get(f.key, "OK")]}


def create_app(engine: sa.Engine, source: MarketData, mailer: EmailSender = LogSender(),
               clock: Callable[[], datetime] = datetime.now,
               on_upload: Callable[[], None] | None = None,
               blobs: live.Blobs | None = None,
               venues: universe.Venues | None = None,
               event_dates: macro.Source | None = None,
               explainer: shocks.Explainer | None = None,
               news: storylines.NewsSearch | None = None,
               reader: storylines.Reader | None = None) -> FastAPI:
    """`source` is where market data comes from; screens read it from Postgres only.
    `on_upload` runs after an import, e.g. to refresh prices and the snapshot in the
    background. `blobs` keeps the live check's snapshot, alert state and latest quotes.
    `venues` lists what is tradable on Scalable, for the screener's universe.
    `event_dates` gives central-bank and US data release dates for the calendar.
    `explainer` (Claude) writes one line on the likely reason for a theme shock.
    `news` counts each storyline's headlines per day; `reader` (Claude) summarizes the
    storylines that heat up and proposes new ones."""
    app = FastAPI(title="Investing Agent")
    market = StoredMarket(engine, source)
    store = blobs if blobs is not None else live.MemoryBlobs()

    def load_rows(*where: sa.ColumnElement[bool]) -> list[scalable.BrokerRow]:
        with engine.connect() as db:
            result = db.execute(sa.select(broker_rows).where(*where)
                                .order_by(broker_rows.c.on, broker_rows.c.at))
            return [scalable.BrokerRow(**row._mapping) for row in result]

    def load_settings() -> Settings:
        with engine.connect() as db:
            stored = {key: value for key, value in db.execute(sa.select(settings.c.key, settings.c.value))}
        return Settings.model_validate({k: v for k, v in stored.items() if k in Settings.model_fields})

    def cash_anchor() -> risk.CashAnchor | None:
        """The cash you last entered by hand, or None to estimate it from the export."""
        with engine.connect() as db:
            stored = dict(db.execute(sa.select(settings.c.key, settings.c.value)
                                     .where(settings.c.key.in_(("cash_amount", "cash_on")))).all())
        if "cash_amount" not in stored or "cash_on" not in stored:
            return None
        return risk.CashAnchor(date.fromisoformat(stored["cash_on"]),
                               Decimal(stored["cash_amount"]))

    def current_book() -> tuple[books.Book, list[scalable.BrokerRow]]:
        """The book at the latest prices: today's live quotes (from the 5-minute live check)
        for anything without a close yet today, otherwise the last close."""
        rows = load_rows()
        today = clock().date()
        book = books.load(engine, market, rows, today, cash=cash_anchor())
        quotes = live.latest_quotes(store)
        if quotes is not None and quotes[0].date() == today:
            at, prices = quotes
            fresh = {isin: price for isin, price in prices.items()
                     if not market.daily_closes(isin, today, today)}
            if fresh:
                book = book.repriced(fresh, f"live quotes at {at:%H:%M} Berlin (closes for "
                                            f"anything without one)")
        return book, rows

    def snapshot() -> dict[str, Any]:
        """Rewrite the live check's snapshot from the current data, without emailing."""
        book, _ = current_book()
        review = evaluate(book)
        live.write_snapshot(store, dataclasses.replace(
            book, first_flagged=review.first_flagged, review_due=review.review_due,
            brake_since=review.brake_since))
        return {"positions": len(book.positions)}

    def snapshot_quietly() -> None:
        try:
            snapshot()
        except Exception:
            log.exception("Snapshot after an input change failed")

    scores_api, score_jobs, scored = scoring.router(engine, market, source, load_rows, clock, venues,
                                             on_upload)
    app.include_router(scores_api)
    inputs_api, match_tickers = inputs.router(engine, lambda: scalable.holdings(load_rows()),
                                              market.describe, clock, snapshot_quietly)
    app.include_router(inputs_api)

    @app.put("/roles/{ticker}")
    def override_role(ticker: str, choice: RoleChoice) -> dict[str, str | None]:
        """Set a stock's role by hand, or None to let the data decide again."""
        books.set_override(engine, ticker.strip().upper(), choice.role)
        snapshot_quietly()
        return {"ticker": ticker.strip().upper(), "role": choice.role}

    def update_roles() -> dict[str, Any]:
        """Weekly, after fresh scores: move roles that the data has pointed elsewhere for
        role_change_weeks scorings in a row."""
        book, _ = current_book()
        changed = books.save_roles(engine, book)
        if changed:
            mailer.send(Email("Portfolio roles changed", "\n".join(
                [f"{t}: {c}" for t, c in sorted(changed.items())] + ["", FOOTER]),
                screen="holdings"))
        snapshot_quietly()
        return {"changed": changed}

    @app.post("/imports/scalable")
    def import_scalable(file: UploadFile) -> dict[str, Any]:
        try:
            parsed = scalable.parse(file.file.read())
        except (ValueError, UnicodeDecodeError) as error:
            raise HTTPException(400, str(error)) from error
        new = 0
        values = [dataclasses.asdict(row) for row in parsed.rows]
        with engine.begin() as db:
            db.execute(insert(uploads).values(at=clock()))
            # In batches: one round trip per row is too slow through the RDS Data API.
            for start in range(0, len(values), UPLOAD_BATCH):
                inserted = db.execute(insert(broker_rows).values(values[start:start + UPLOAD_BATCH])
                                      .on_conflict_do_nothing(index_elements=["reference"])
                                      .returning(broker_rows.c.reference)).all()
                new += len(inserted)
        if on_upload is not None:
            on_upload()
        return {"new": new, "duplicates": len(parsed.rows) - new, "ignored": parsed.ignored,
                "rejected": [dataclasses.asdict(r) for r in parsed.rejected],
                "unknown_types": parsed.unknown_types}

    @app.get("/holdings")
    def holdings() -> list[dict[str, str]]:
        return [{"isin": h.isin, "name": h.name, "quantity": _shares(h.quantity)}
                for h in scalable.holdings(load_rows())]

    @app.get("/settings")
    def get_settings() -> Settings:
        return load_settings()

    @app.put("/settings")
    def put_settings(updated: Settings) -> Settings:
        with engine.begin() as db:
            for key, value in updated.model_dump(mode="json").items():
                db.execute(insert(settings).values(key=key, value=str(value))
                           .on_conflict_do_update(index_elements=["key"],
                                                  set_={"value": str(value)}))
        return updated

    @app.get("/cash")
    def get_cash() -> dict[str, dict[str, str] | None]:
        entered = cash_anchor()
        return {"entered": None if entered is None else {
            "amount": _money(entered.amount) or "0.00", "on": entered.on.isoformat()}}

    @app.put("/cash")
    def put_cash(entry: CashEntry) -> dict[str, str]:
        """The cash the Scalable app shows today; it replaces the export's estimate."""
        today = clock().date().isoformat()
        with engine.begin() as db:
            for key, value in (("cash_amount", str(entry.amount)), ("cash_on", today)):
                db.execute(insert(settings).values(key=key, value=value)
                           .on_conflict_do_update(index_elements=["key"], set_={"value": value}))
        snapshot_quietly()
        return {"amount": _money(entry.amount) or "0.00", "on": today}

    @app.get("/tax/{year}/sales")
    def tax_sales(year: int) -> list[dict[str, str]]:
        """The sales behind a year's gains, oldest first."""
        rows = load_rows()
        names = scalable.readable_names(rows)
        try:
            sales = tax.realized_sales(scalable.tax_transactions(rows), year)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return [{"on": s.sale.on.isoformat(), "isin": s.sale.isin, "name": names[s.sale.isin],
                 "quantity": _shares(s.sale.quantity),
                 "proceeds": _money(s.sale.quantity * s.sale.price - s.sale.fee) or "",
                 "gain": _money(s.gain) or "", "taxable_gain": _money(s.taxable_gain) or ""}
                for s in sales]

    @app.get("/tax/{year}")
    def tax_year(year: int, since: date = date.min, until: date = date.max) -> dict[str, Any]:
        """`since`/`until` limit income to one bank's custody period, for its certificate."""
        try:
            result = tax.assess(scalable.tax_transactions(load_rows()),
                                load_settings().sparerpauschbetrag, since, until).year(year)
        except ValueError as error:  # e.g. a sell without its buy in the imported history
            raise HTTPException(422, str(error)) from error
        return {k: str(v) for k, v in dataclasses.asdict(result).items()}

    def review_json(review: Review) -> dict[str, Any]:
        book = review.book
        known = live.alert_state(store)
        snapshot = sws_export.load(engine)
        stale_days = inputs.thresholds().sws_stale_days

        def second_opinion(p: books.Position) -> dict[str, Any]:
            isin = next((line.isin for line in p.lines if line.isin in snapshot),
                        p.lines[0].isin)
            return sws_export.view(isin, snapshot, market.fundamentals(isin), book.as_of,
                                   stale_days)

        positions = []
        for p in sorted(book.positions, key=lambda p: -(p.value or Decimal(0))):
            profile = book.profiles.get(p.ticker)
            sws = book.sws.get(p.ticker)
            role = review.roles[p.ticker]
            sig = book.signals.get(p.ticker)
            positions.append({
                "ticker": p.ticker, "name": p.name, "isins": [line.isin for line in p.lines],
                "etf": p.etf, "value": _money(p.value), "weight": _percent(review.weights.get(p.ticker)),
                "cost": _money(p.cost), "return_pct": _percent(p.return_pct),
                "role": role, "proposed_role": book.proposed.get(p.ticker),
                "overridden": p.ticker in book.overridden,
                "signal": None if sig is None else {
                    "zone": sig.zone, "discount_pct": _percent(sig.discount_pct),
                    "falling": sig.falling,
                    "source": sws.source if sws else None},
                "theme": profile.theme if profile else None, "sub": profile.sub if profile else None,
                "country": profile.country if profile else None,
                "status": review.status_of(p.ticker),
                "sws_pulled_on": sws.pulled_on.isoformat() if sws and sws.source == "SWS" else None,
                "stale": p.ticker in review.stale_sws,
                **({} if p.etf else second_opinion(p)),
            })
        ranked = sorted(review.findings, key=lambda f: (-SEVERITY[f.status], f.rule, f.subject))

        def shares(values: dict[str, Decimal]) -> list[dict[str, str | None]]:
            return [{"name": k, "pct": _percent(v)} for k, v in sorted(values.items(),
                                                                     key=lambda i: -i[1])]
        return {
            "as_of": book.as_of.isoformat(), "priced_at": book.priced_at,
            "total": _money(review.total), "cash": _money(book.cash), "drawdown": _percent(book.drawdown),
            "brake_since": review.brake_since.isoformat() if review.brake_since else None,
            "counts": {s: sum(1 for f in review.findings if f.status == s)
                       for s in ("BREACH", "WARN")},
            "findings": [_finding(f, known) for f in ranked],
            "positions": positions,
            "allocation": [{"role": a.role, "label": LABELS.get(a.role, a.role),
                            "value": _money(a.value), "pct": _percent(a.pct),
                            "min_pct": _percent(a.min_pct), "max_pct": _percent(a.max_pct),
                            "drift": a.drift} for a in review.allocation],
            "themes": shares(review.themes), "subthemes": shares(review.subthemes),
            "countries": shares(review.countries),
            "stale_sws": list(review.stale_sws),
            "lookthrough": {t: {k: _shares(w) for k, w in ws.items()}
                            for t, ws in sorted(book.lookthrough.items())},
            "footer": FOOTER,
        }

    @app.get("/rules")
    def get_rules() -> list[dict[str, Any]]:
        """The 12 rules in plain words, each with how many findings it has right now."""
        book, _ = current_book()
        findings = evaluate(book).findings
        texts = explain(thresholds())
        result = []
        for rule, name in RULE_NAMES.items():
            mine = [f for f in findings if f.rule == rule]
            breaches = sum(1 for f in mine if f.status == "BREACH")
            warnings = sum(1 for f in mine if f.status == "WARN")
            result.append({"rule": rule, "name": name, "explanation": texts[rule],
                           "status": "BREACH" if breaches else "WARN" if warnings else "OK",
                           "breaches": breaches, "warnings": warnings,
                           "trade_only": rule == "R11"})
        return result

    @app.get("/review")
    def get_review() -> dict[str, Any]:
        book, rows = current_book()
        moved = scalable.moved_out(rows, book.as_of)
        entered = cash_anchor()
        return {**review_json(evaluate(book)),
                "cash_entered": None if entered is None else {
                    "amount": _money(entered.amount), "on": entered.on.isoformat()},
                "moved_out": {"transferred": _money(moved.transferred),
                              "withdrawn": _money(moved.withdrawn)}}

    @app.post("/check")
    def check_trade(trade: TradeRequest) -> dict[str, Any]:
        book, rows = current_book()
        ticker = trade.ticker.strip().upper()
        size = trade.amount if trade.side == "buy" else trade.shares
        assert size is not None
        try:
            result = pretrade.check(book, trade.side, ticker, size)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        sale = None
        held = book.position(ticker)
        if trade.side == "sell" and held is not None:
            line = pretrade._price(held)
            if line is not None and line.price is not None:
                try:
                    simulated = tax.simulate_sale(scalable.tax_transactions(rows), line.isin,
                                                  size, line.price, book.as_of,
                                                  allowance=load_settings().sparerpauschbetrag)
                    sale = {"proceeds": _money(size * line.price), "gain": _money(simulated.gain),
                            "tax_due": _money(simulated.tax_due),
                            "net_proceeds": _money(simulated.net_proceeds)}
                except ValueError as error:
                    log.warning("No tax estimate for %s: %s", ticker, error)
        return {
            "verdict": result.verdict, "side": trade.side, "ticker": ticker,
            "size": _shares(size), "fired": [_finding(f) for f in result.fired],
            "position_value": _money(result.position_value), "weight": _percent(result.weight),
            "role": result.role, "role_label": LABELS.get(result.role or "", None),
            "signal": result.signal, "falling": result.falling,
            "theme": result.theme, "theme_pct": _percent(result.theme_pct),
            "max_pass": None if result.max_pass is None else _shares(result.max_pass),
            "sale": sale, "priced_at": book.priced_at, "footer": FOOTER,
        }

    @app.get("/performance")
    def get_performance(as_of: date | None = None) -> dict[str, Any]:
        isin = load_settings().benchmark_isin
        result = benchmark.performance(load_rows(), market, isin, as_of or clock().date(),
                                       cash_anchor())
        return {"contributions": _money(result.contributions),
                "value": _money(result.securities + result.cash),
                "benchmark": {"isin": isin, "value": _money(result.benchmark)}}

    @app.get("/status")
    def status() -> dict[str, Any]:
        with engine.connect() as db:
            at: datetime | None = db.execute(sa.select(sa.func.max(uploads.c.at))).scalar()
        return {"last_upload": at.isoformat() if at else None,
                "stale": at is None or clock() - at > STALE_AFTER}

    @app.post("/jobs/refresh-market")
    def refresh_market() -> dict[str, Any]:
        """Nightly job (scheduler): bring stored prices and earnings dates up to date for
        every instrument ever traded, the watchlist and the benchmark. Watched stocks with
        no company data yet get it too, so Scores never has to fetch it during a request."""
        isins = {row.isin for row in load_rows(broker_rows.c.isin != "")}
        isins.add(load_settings().benchmark_isin)
        # Bellwethers: their report dates and prices, for the market events on the calendar.
        isins |= {bw.isin for bw in macro.config().bellwethers}
        with engine.connect() as db:
            watched = set(db.scalars(sa.select(watchlist.c.isin)))
        market.refresh(isins | watched)
        market.fill(watched)
        return {"refreshed": len(isins | watched)}

    def watched_names() -> dict[str, str]:
        with engine.connect() as db:
            found = db.execute(sa.select(watchlist.c.isin, instruments.c.name).select_from(
                watchlist.outerjoin(instruments, instruments.c.isin == watchlist.c.isin))).all()
        unfetched = set(market.missing(isin for isin, _ in found))
        names: dict[str, str] = {}
        for isin, name in found:
            company = None if name or isin in unfetched else market.fundamentals(isin)
            names[isin] = name or (company.name if company else isin)
        return names

    @app.get("/calendar")
    def get_calendar(days: int = 30) -> dict[str, Any]:
        """Earnings reports and dividends of holdings and the watchlist, two weeks back to
        `days` ahead, each with your stake and the stock's typical report-day move."""
        book, _ = current_book()
        today = clock().date()
        watched = watched_names()
        # Only what is stored: a stock watched today is fetched by tonight's jobs, not here.
        unfetched = set(market.missing(
            [line.isin for p in book.positions for line in p.lines] + list(watched)))
        items = [i for i in events.instruments(book, watched)
                 if not set(i.isins) <= unfetched]
        span = min(max(days, 7), 365)
        readings = macro.stored_readings(engine, today - timedelta(days=events.PAST_DAYS + 1),
                                         today + timedelta(days=span))
        found = macro.merge(events.calendar(market, items, today, span),
                            macro.rows(market, book, macro.stored(engine), today, span,
                                       readings)
                            + shocks.stored(engine, today - timedelta(days=events.PAST_DAYS),
                                            today))
        total = sum((p.value for p in book.positions if p.value is not None), Decimal(0))
        return {"today": today.isoformat(), "days": span, "footer": FOOTER, "events": found,
                "portfolio_eur": str(round(total, 2))}

    def opportunity_rows() -> list[dict[str, Any]]:
        book, _ = current_book()
        review = evaluate(book)
        today = clock().date()
        scores = {r["isin"]: r for r in scored(today) if "loading" not in r["flags"]}

        def second_opinion(row: dict[str, Any] | None) -> tuple[Decimal | None, str | None]:
            if row is None:
                return None, None
            if row["sws"] and row["sws"]["discount_pct"] is not None:
                return Decimal(row["sws"]["discount_pct"]), "SWS"
            found = row.get("analyst_discount_pct")
            return (Decimal(found), "analysts") if found is not None else (None, None)

        found: list[opportunities.Candidate] = []
        held = set()
        for p in book.positions:
            held |= {line.isin for line in p.lines}
            if p.etf:
                continue
            row = next((scores[line.isin] for line in p.lines if line.isin in scores), None)
            sig, sws = book.signals.get(p.ticker), book.sws.get(p.ticker)
            discount, source = ((sig.discount_pct, sws.source if sws else None)
                                if sig is not None and sig.discount_pct is not None
                                else second_opinion(row))
            found.append(opportunities.Candidate(
                p.lines[0].isin, p.ticker, p.name, True, discount, source,
                row["trend"] if row else None, row["total"] if row else None,
                row["gate"] if row else None, review.weights.get(p.ticker),
                review.roles.get(p.ticker),
                tuple(dict.fromkeys(f"{f.rule} {RULE_NAMES[f.rule]}" for f in review.findings
                                    if f.subject == p.ticker and f.status != "OK"))))
        for isin, row in scores.items():
            if isin not in held:
                discount, source = second_opinion(row)
                found.append(opportunities.Candidate(isin, row["name"], row["name"], False,
                                                     discount, source, row["trend"],
                                                     row["total"], row["gate"]))
        return opportunities.rows(found, inputs.thresholds())

    @app.get("/opportunities")
    def get_opportunities() -> dict[str, Any]:
        """Held and watched stocks in the buy zone, strongest first, with the reasons."""
        v = inputs.thresholds().valuation_signal
        return {"buy_zone_discount": str(v.buy_zone_discount),
                "strong_discount": str(v.strong_discount), "rows": opportunity_rows()}

    @app.post("/jobs/opportunities")
    def opportunities_job() -> dict[str, Any]:
        """Evening: email the stocks that became an opportunity or moved up a level."""
        now = opportunity_rows()
        stored = store.get(OPPORTUNITIES)
        new = opportunities.changes(now, json.loads(stored) if stored else {})
        if (email := opportunities.email(new, FOOTER)) is not None:
            mailer.send(email)
        store.put(OPPORTUNITIES, json.dumps({r["isin"]: r["level"] for r in now}).encode())
        return {"opportunities": len(now), "emailed": [r["key"] for r in new]}

    @app.post("/jobs/briefing")
    def briefing() -> dict[str, Any]:
        """Every evening at 19:00: one email about tomorrow: held stocks that report, and
        market events (central banks, US data, bellwether reports) with your stake."""
        book, _ = current_book()
        today = clock().date()
        tomorrow = (today + timedelta(days=1)).isoformat()
        held = [i for i in events.instruments(book, {}) if i.held]
        found = macro.merge(events.calendar(market, held, today, days=1),
                            macro.rows(market, book, macro.stored(engine), today, days=1,
                                       readings=macro.stored_readings(engine, today, today
                                                                      + timedelta(days=1))))
        mine = [r for r in found if r["kind"] == "earnings" and r["date"] == tomorrow]
        others = [r for r in found if r["kind"] in ("central_bank", "us_data", "bellwether")
                  and r["date"] == tomorrow]
        moved = shocks.stored(engine, today, today)
        stories = storylines.for_briefing(engine, book, market, today)
        if (email := events.briefing(mine, others, FOOTER, moved, stories)) is not None:
            mailer.send(email)
        return {"reminded": [r["key"] for r in mine], "market": [r["key"] for r in others],
                "shocks": [r["key"] for r in moved], "storylines": [r["id"] for r in stories]}

    @app.post("/jobs/storylines")
    def storylines_job() -> dict[str, Any]:
        """Every evening before the briefing: yesterday's headline count per storyline,
        each storyline's heat, and Claude's summaries and proposals."""
        if news is None:
            return {"skipped": "no news source configured"}
        book, _ = current_book()
        return storylines.run(engine, book, market, news, reader, clock())

    @app.get("/storylines")
    def get_storylines() -> dict[str, Any]:
        """Every storyline with its heat, daily headline counts, latest headlines and your
        euros on each side of its map."""
        book, _ = current_book()
        today = clock().date()
        storylines.seed(engine, today)
        return {"today": today.isoformat(),
                "rows": storylines.overview(engine, book, market, today),
                "targets": storylines.target_names(book)}

    @app.put("/storylines/{key}")
    def put_storyline(key: str, change: StorylineChange) -> dict[str, Any]:
        """Create a storyline, or keep, stop, rename or re-map one."""
        if not storylines.save(engine, key, change.model_dump(exclude_none=True),
                               clock().date()):
            raise HTTPException(422, "A new storyline needs a name and a search.")
        return {"id": key}

    @app.post("/jobs/shocks")
    def shocks_job() -> dict[str, Any]:
        """Weekdays at 19:00: themes that moved far more than normal today, on the live
        check's latest quotes, with headlines and Claude's line on the likely reason."""
        now = clock()
        if now.weekday() >= 5:
            return {"skipped": "weekend"}
        book, _ = current_book()
        quotes = live.latest_quotes(store)
        if quotes is not None and quotes[0].date() == now.date():
            prices = quotes[1]
        else:
            prices = source.live_prices(sorted({line.isin for p in book.positions
                                                for line in p.lines}))
        if not prices:
            return {"skipped": "no live prices today"}
        return shocks.run(engine, book, market, prices, now, explainer)

    @app.post("/jobs/refresh-macro")
    def refresh_macro() -> dict[str, Any]:
        """Every evening before the briefing: Fed, ECB and US data release dates."""
        if event_dates is None:
            return {"skipped": "no source configured"}
        return macro.refresh(engine, event_dates, clock().date())

    @app.post("/jobs/refresh-calendar")
    def refresh_calendar() -> dict[str, Any]:
        """Nightly: dividend dates for holdings and the watchlist (earnings dates come with
        refresh-market)."""
        book, _ = current_book()
        isins = {line.isin for p in book.positions for line in p.lines} | set(watched_names())
        market.refresh_dividends(isins)
        return {"refreshed": len(isins)}

    @app.post("/jobs/evening-check")
    def evening_check() -> dict[str, Any]:
        """After the close: all 12 rules on closing prices; email what changed; save the
        rules' dates and the snapshot for tomorrow's live checks."""
        book, _ = current_book()
        review = evaluate(book)
        books.save_state(engine, review.first_flagged, review.review_due, review.brake_since)
        return live.evening(store, review, mailer)

    @app.post("/jobs/live-check")
    def live_check() -> dict[str, Any]:
        """Every 5 minutes in market hours, without the database."""
        return live.live_check(store, source, mailer, clock)

    @app.post("/jobs/snapshot")
    def snapshot_job() -> dict[str, Any]:
        return snapshot()

    jobs = {"refresh-market": refresh_market, "match-tickers": match_tickers,
            "evening-check": evening_check, "refresh-calendar": refresh_calendar,
            "briefing": briefing, "refresh-macro": refresh_macro, "shocks": shocks_job,
            "storylines": storylines_job,
            "opportunities": opportunities_job, "live-check": live_check, "snapshot": snapshot_job,
            "update-roles": update_roles, **score_jobs}
    for name in ("match-tickers", "update-roles"):
        app.add_api_route(f"/jobs/{name}", jobs[name], methods=["POST"])
    app.state.jobs = jobs
    return app
