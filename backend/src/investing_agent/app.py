"""HTTP API: the only entry point for the web app."""

from __future__ import annotations

import dataclasses
import json
import logging
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

import sqlalchemy as sa
from fastapi import FastAPI, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.dialects.postgresql import insert

from investing_agent import (alerts, audit, briefing, earnings, journal, plan, review, risk,
                             scalable,
                             scores, tax, universe)
from investing_agent.analyst import Analyst, MoveContext, PreviewContext, ResultsContext
from investing_agent.mail import Email
from investing_agent.mail import EmailSender, LogSender
from investing_agent.market import MarketData, close_on_or_before
from investing_agent.market_store import StoredMarket
from investing_agent.store import (alert_steps, alert_thresholds, backtests, briefing_state,
                                   briefings,
                                   broker_rows, instruments, paper_start,
                                   previewed, recommendations, reported, reviews, running_costs, settings,
                                   trend_state, uploads,
                                   watchlist)

log = logging.getLogger(__name__)


class Settings(BaseModel):
    sparerpauschbetrag: Decimal = Field(default=tax.SPARERPAUSCHBETRAG, ge=0)
    benchmark_isin: str = "IE00B4L5Y983"  # iShares Core MSCI World
    position_limit: Decimal = Field(default=Decimal(10), gt=0, le=100)  # % per single stock
    sector_limit: Decimal = Field(default=Decimal(35), gt=0, le=100)  # % per sector
    thesis_check: Decimal = Field(default=Decimal(20), gt=0, le=100)  # % below a stock's peak
    drawdown_warning: Decimal = Field(default=Decimal(15), gt=0, le=100)  # % below peak
    drawdown_limit: Decimal = Field(default=Decimal(25), gt=0, le=100)  # % below peak
    alert_step: Decimal = Field(default=Decimal(10), gt=0, le=100)  # % per price alert
    alert_reference: Literal["buy_price", "previous_close"] = "buy_price"
    trade_fee: Decimal = Field(default=review.TRADE_FEE, ge=0)  # EUR, in the annual review

    def limits(self) -> risk.Limits:
        return risk.Limits(self.position_limit, self.sector_limit, self.thesis_check,
                           self.drawdown_warning, self.drawdown_limit)


STALE_AFTER = timedelta(days=7)
UPLOAD_BATCH = 100  # rows per insert; keeps each statement under the Data API's size cap


class PlanRequest(BaseModel):
    amount: Decimal = Field(gt=0)


class ReviewDecision(BaseModel):
    switch_off: bool


class JournalMark(BaseModel):
    status: Literal["open", "ignored", "modified"]
    note: str = ""


class AlertStep(BaseModel):
    step: Decimal = Field(gt=0, le=100)  # % from the buy price per alert


WATCH_LEAD = timedelta(hours=1)  # the watcher starts checking this long before a report's slot
RELEASE_LEAD = timedelta(hours=12)  # a press release this long before the slot still counts
RELEASE_CHARS = 40_000  # of the press release go to the analyst


def _shares(quantity: Decimal) -> str:
    """10 → "10", 4.500 → "4.5" (plain normalize() would print 1E+1)."""
    return f"{quantity.normalize():f}"


def _money(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.2f}"


def _percent(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.1f}"


def create_app(engine: sa.Engine, source: MarketData, mailer: EmailSender = LogSender(),
               clock: Callable[[], datetime] = datetime.now,
               on_upload: Callable[[], None] | None = None,
               analyst: Analyst | None = None,
               switch_watcher: Callable[[datetime | None], None] | None = None,
               venues: universe.Venues | None = None,
               costs: review.RunningCosts | None = None) -> FastAPI:
    """`source` is where market data comes from; screens read it from Postgres only.
    `on_upload` runs after an import, e.g. to start the market data refresh in the background.
    `switch_watcher` turns the earnings watcher's schedule off (None) or on from a UTC moment:
    ticks before it return without waking the database, so it runs only around a report. `venues` lists what is tradable, for the
    screener's universe."""
    app = FastAPI(title="Investing Agent")
    market = StoredMarket(engine, source)

    def load_rows(*where: sa.ColumnElement[bool]) -> list[scalable.BrokerRow]:
        with engine.connect() as db:
            result = db.execute(sa.select(broker_rows).where(*where)
                                .order_by(broker_rows.c.on, broker_rows.c.at))
            return [scalable.BrokerRow(**row._mapping) for row in result]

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

    def load_settings() -> Settings:
        with engine.connect() as db:
            stored = {key: value for key, value in db.execute(sa.select(settings.c.key, settings.c.value))}
        return Settings.model_validate(stored)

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

    @app.get("/audit")
    def trading_audit(as_of: date | None = None) -> dict[str, Any]:
        trades = audit.audit(load_rows(), market, load_settings().benchmark_isin,
                             as_of or date.today())
        return {
            "summary": [{"side": h.side, "trigger": h.trigger, "trades": h.trades, "judged": h.judged,
                         "hit_rate": _percent(h.hit_rate),
                         "average_edge": _percent(h.average_edge)}
                        for h in audit.summarize(trades)],
            "trades": [{"on": t.on.isoformat(), "isin": t.isin, "name": t.name, "side": t.side,
                        "trigger": t.trigger, "move_before": _percent(t.move_before),
                        "after_90_days": _percent(t.after_90_days),
                        "benchmark_after_90_days": _percent(t.benchmark_after_90_days),
                        "edge": _percent(t.edge)}
                       for t in trades],
        }

    @app.get("/risk")
    def risk_view(as_of: date | None = None) -> dict[str, Any]:
        view = risk.assess(load_rows(), market, load_settings().limits(), as_of or date.today())
        return {
            "total_value": _money(view.total_value),
            "positions": [{"isin": p.isin, "name": p.name, "asset": p.asset.value, "sector": p.sector,
                           "quantity": _shares(p.quantity), "value": _money(p.value),
                           "weight": _percent(p.weight)} for p in view.positions],
            "sectors": [{"sector": s, "weight": _percent(w)} for s, w in view.sectors],
            "drawdown": _percent(view.drawdown),
            "defensive": view.defensive,
            "warnings": [{"kind": w.kind, "subject": w.subject, "value": _percent(w.value),
                          "limit": _percent(w.limit)} for w in view.warnings],
        }

    def picks_are_off() -> bool:
        """The investor's decision on the newest annual review stands until changed."""
        with engine.connect() as db:
            return bool(db.execute(sa.select(reviews.c.switch_off)
                                   .order_by(reviews.c.end.desc()).limit(1)).scalar())

    def make_plan(amount: Decimal, today: date) -> tuple[plan.Plan, risk.RiskView]:
        current = load_settings()
        rows = load_rows()
        view = risk.assess(rows, market, current.limits(), today)
        return plan.monthly(amount, view, rows, current.position_limit,
                            current.sparerpauschbetrag, current.benchmark_isin, today,
                            picks_off=picks_are_off()), view

    @app.post("/plans")
    def save_plan(body: PlanRequest) -> dict[str, Any]:
        """Save this month's plan as the agent's recommendations (replacing an earlier save
        this month). The first save also starts the paper portfolio."""
        today = clock().date()
        result, view = make_plan(body.amount, today)
        recs = journal.from_plan(result, view, load_settings().benchmark_isin)
        month = today.strftime("%Y-%m")
        with engine.begin() as db:
            db.execute(sa.delete(recommendations).where(recommendations.c.month == month))
            for rec in recs:
                db.execute(insert(recommendations).values(
                    month=month, on=today, isin=rec.isin, name=rec.name, side=rec.side,
                    amount=rec.amount, shares=rec.shares, status="open", note=""))
            db.execute(insert(paper_start).values(id=1, on=today).on_conflict_do_nothing())
        return {"month": month, "recommendations": len(recs)}

    def stored_recommendations() -> list[sa.Row[Any]]:
        with engine.connect() as db:
            return list(db.execute(sa.select(recommendations)
                                   .order_by(recommendations.c.on, recommendations.c.id)))

    def journal_start() -> date | None:
        with engine.connect() as db:
            started: date | None = db.execute(sa.select(paper_start.c.on)).scalar()
        return started

    @app.get("/journal")
    def get_journal() -> dict[str, Any]:
        rows = load_rows()
        names = scalable.readable_names(rows)
        recs = stored_recommendations()
        since = journal_start()
        followed, own = journal.match(
            [journal.Stored(r.id, r.on, r.isin, r.side, r.status) for r in recs], rows, since)
        return {
            "since": since.isoformat() if since else None,
            "recommendations": [{
                "id": r.id, "on": r.on.isoformat(), "isin": r.isin, "name": r.name, "side": r.side,
                "amount": _money(r.amount), "shares": None if r.shares is None else _shares(r.shares),
                "status": r.status if r.status != "open" else
                ("followed" if r.id in followed else "open"),
                "followed_on": followed[r.id].on.isoformat() if r.id in followed else None,
                "note": r.note} for r in recs],
            "own_ideas": [{"on": t.on.isoformat(), "isin": t.isin, "name": names.get(t.isin, t.name),
                           "side": "buy" if t.type == "Buy" else "sell",
                           "shares": _shares(t.shares), "price": _money(t.price)} for t in own],
        }

    @app.put("/journal/{rec_id}")
    def mark(rec_id: int, body: JournalMark) -> dict[str, Any]:
        with engine.begin() as db:
            found = db.execute(sa.update(recommendations).where(recommendations.c.id == rec_id)
                               .values(status=body.status, note=body.note)
                               .returning(recommendations.c.id)).first()
        if found is None:
            raise HTTPException(404, "No such recommendation")
        return {"id": rec_id, "status": body.status, "note": body.note}

    @app.get("/performance")
    def get_performance(as_of: date | None = None) -> dict[str, Any]:
        today = as_of or clock().date()
        recs = [(r.on, journal.Recommendation(r.isin, r.name, r.side, r.amount, r.shares))
                for r in stored_recommendations()]
        result = journal.performance(load_rows(), market, load_settings().benchmark_isin,
                                     today, journal_start(), recs)
        since = journal_start()
        return {
            "contributions": _money(result.contributions),
            "real": {"securities": _money(result.securities), "cash": _money(result.cash),
                     "value": _money(result.securities + result.cash)},
            "benchmark": {"isin": load_settings().benchmark_isin, "value": _money(result.benchmark)},
            "paper": None if since is None or result.paper is None
            else {"since": since.isoformat(), "value": _money(result.paper)},
        }

    @app.get("/plan")
    def monthly_plan(amount: Decimal = Query(gt=0), as_of: date | None = None) -> dict[str, Any]:
        today = as_of or date.today()
        current = load_settings()
        rows = load_rows()
        view = risk.assess(rows, market, current.limits(), today)
        result = plan.monthly(amount, view, rows, current.position_limit,
                              current.sparerpauschbetrag, current.benchmark_isin, today,
                              picks_off=picks_are_off())
        return {
            "etf": _money(result.etf), "stocks": _money(result.stocks),
            "etf_target": result.etf_target, "eligible_stocks": result.eligible_stocks,
            "trims": [{"name": t.name, "shares": _shares(t.shares),
                       "proceeds": _money(t.proceeds), "tax_due": _money(t.tax_due),
                       "net_proceeds": _money(t.net_proceeds)} for t in result.trims],
            "reasons": result.reasons,
        }

    def last_upload() -> datetime | None:
        with engine.connect() as db:
            at: datetime | None = db.execute(sa.select(sa.func.max(uploads.c.at))).scalar()
        return at

    @app.get("/status")
    def status() -> dict[str, Any]:
        at = last_upload()
        return {"last_upload": at.isoformat() if at else None,
                "stale": at is None or clock() - at > STALE_AFTER}

    @app.put("/alerts/{isin}")
    def set_alert_step(isin: str, body: AlertStep) -> AlertStep:
        with engine.begin() as db:
            db.execute(insert(alert_thresholds).values(isin=isin, step=body.step)
                       .on_conflict_do_update(index_elements=["isin"], set_={"step": body.step}))
        return body

    def watched() -> list[str]:
        with engine.connect() as db:
            return [isin for (isin,) in db.execute(sa.select(watchlist.c.isin))]

    @app.get("/watchlist")
    def get_watchlist() -> list[str]:
        return watched()

    @app.put("/watchlist/{isin}")
    def watch(isin: str) -> dict[str, str]:
        with engine.begin() as db:
            db.execute(insert(watchlist).values(isin=isin).on_conflict_do_nothing())
        return {"isin": isin}

    @app.delete("/watchlist/{isin}")
    def unwatch(isin: str) -> dict[str, str]:
        with engine.begin() as db:
            db.execute(sa.delete(watchlist).where(watchlist.c.isin == isin))
        return {"isin": isin}

    def scored(as_of: date) -> list[dict[str, Any]]:
        """Single stocks held plus the watchlist, each with its score and trend."""
        rows = load_rows()
        names = scalable.readable_names(rows)
        held = {h.isin for h in scalable.holdings(rows, as_of) if h.asset is tax.AssetClass.STOCK}
        universe = sorted(held | set(watched()))
        companies = {isin: market.fundamentals(isin) for isin in universe}
        result = []
        for isin in universe:
            company = companies[isin]
            others = [c for i, c in companies.items() if i != isin and c is not None]
            score = scores.score(company, scores.Peers.of(company, others) if company else
                                 scores.Peers(None, None))
            direction = scores.trend(market.daily_closes(isin, as_of - timedelta(days=400), as_of))
            result.append({
                "isin": isin, "name": names.get(isin) or (company.name if company else isin),
                "sector": company.sector if company else None, "held": isin in held,
                "axes": {axis: score.axis(axis) for axis in scores.AXES},
                "total": score.total, "known": score.known, "gate": score.gate,
                "trend": direction,
                "flags": ["strong_but_falling"] if score.gate == "pass"
                and score.total >= scores.STRONG and direction == "down" else [],
                "checks": score.checks,
            })
        return result

    @app.get("/scores")
    def get_scores(as_of: date | None = None) -> list[dict[str, Any]]:
        return [{k: v for k, v in row.items() if k != "checks"}
                for row in scored(as_of or clock().date())]

    @app.get("/analyze/{isin}")
    def analyze(isin: str, as_of: date | None = None) -> dict[str, Any]:
        """One stock's full report: every check with its figure, the score and the trend."""
        today = as_of or clock().date()
        row = next((r for r in scored(today) if r["isin"] == isin), None)
        if row is None:  # neither held nor watched: score it alone, without peers
            company = market.fundamentals(isin)
            score = scores.score(company)
            direction = scores.trend(market.daily_closes(isin, today - timedelta(days=400), today))
            row = {"isin": isin, "name": company.name if company else isin,
                   "sector": company.sector if company else None, "held": False,
                   "axes": {axis: score.axis(axis) for axis in scores.AXES},
                   "total": score.total, "known": score.known, "gate": score.gate,
                   "trend": direction, "flags": [], "checks": score.checks}
        return {**row, "checks": [dataclasses.asdict(c) for c in row["checks"]]}

    @app.post("/jobs/refresh-market")
    def refresh_market() -> dict[str, Any]:
        """Nightly job (scheduler): bring stored prices, earnings dates and sectors up to date
        for every instrument ever traded, plus the benchmark."""
        isins = {row.isin for row in load_rows(broker_rows.c.isin != "")}
        isins.add(load_settings().benchmark_isin)
        market.refresh(isins)
        return {"refreshed": len(isins)}

    @app.post("/jobs/refresh-fundamentals")
    def refresh_fundamentals() -> dict[str, Any]:
        """Weekly job (scheduler): statements and estimates for held stocks and the watchlist."""
        rows = load_rows()
        isins = {h.isin for h in scalable.holdings(rows, clock().date())
                 if h.asset is tax.AssetClass.STOCK} | set(watched())
        market.refresh_fundamentals(isins)
        return {"refreshed": len(isins)}

    def notify_trend_turns(today: date) -> None:
        """Email when a stock flagged "strong but falling" turns up, then remember tonight's state."""
        with engine.connect() as db:
            before = {row.isin: row for row in db.execute(sa.select(trend_state))}
        rows = scored(today)
        for row in rows:
            previous = before.get(row["isin"])
            if (previous is not None and previous.strong_but_falling and row["trend"] == "up"
                    and row["gate"] == "pass"):
                mailer.send(Email(
                    f"{row['name']}: trend turned up (was strong but falling)",
                    f"{row['name']} ({row['isin']}) is now above its 50- and 200-day averages.\n"
                    f"Fundamentals score {row['total']}/30, passing the quality gate.\n"
                    "It was on your list to buy when the trend turned." + alerts.DISCLAIMER))
        with engine.begin() as db:
            for row in rows:
                values = {"trend": row["trend"],
                          "strong_but_falling": "strong_but_falling" in row["flags"]}
                db.execute(insert(trend_state).values(isin=row["isin"], **values)
                           .on_conflict_do_update(index_elements=["isin"], set_=values))

    def reporting(today: date) -> tuple[list[earnings.Due], list[earnings.Due]]:
        """Reports of held and watched stocks: today's not yet covered, and the next trading
        day's."""
        rows = load_rows()
        names = scalable.readable_names(rows)
        isins = {h.isin for h in scalable.holdings(rows, today)
                 if h.asset is tax.AssetClass.STOCK} | set(watched())
        tomorrow = earnings.next_trading_days(today, 1)[0]
        with engine.connect() as db:
            done = {(isin, on) for isin, on in db.execute(sa.select(reported))}
        now: list[earnings.Due] = []
        next_: list[earnings.Due] = []
        for isin in sorted(isins):
            for event in market.earnings_events(isin):
                day = earnings.local(event).date()
                if (day == today and (isin, day) not in done) or day == tomorrow:
                    company = market.fundamentals(isin)
                    due = earnings.Due(isin, names.get(isin) or (company.name if company
                                                                 else isin), event)
                    (now if day == today else next_).append(due)
        return now, next_

    def watch_from(pending: list[earnings.Due]) -> datetime | None:
        """When the watcher should start checking (UTC): shortly before the earliest pending
        report. Each check wakes the database, which then stays up ten minutes, so ticks hours
        ahead of an after-close report would keep it awake all afternoon."""
        first = min((d.event.when for d in pending), default=None)
        return None if first is None else first - WATCH_LEAD

    @app.post("/jobs/earnings-watch")
    def earnings_watch() -> dict[str, Any]:
        """Every few minutes in the US reporting windows, on report days only: one email per
        report once its press release (SEC 8-K) or its reported numbers are out."""
        today = clock().date()
        due, upcoming = reporting(today)
        market.refresh({d.isin for d in due})  # today's price and, once out, the reported EPS
        rows = load_rows()
        held = {h.isin: h for h in scalable.holdings(rows, today)}
        events_by_tax = scalable.tax_transactions(rows)
        allowance = load_settings().sparerpauschbetrag
        sent = []
        covered: list[earnings.Due] = []
        for d in due:
            event = next((e for e in market.earnings_events(d.isin) if e.when == d.event.when),
                         d.event)
            release = market.earnings_release(d.isin, d.event.when - RELEASE_LEAD)
            numbers = earnings.eps_result(event)
            if release is None and numbers is None:
                continue
            company = market.fundamentals(d.isin)
            expect = earnings.expectations(event, company)
            score = scores.score(company) if company else None
            view = analyst.results(ResultsContext(
                d.name, d.isin, ", ".join(expect) or "no estimates",
                numbers or "not in the data yet", release.text[:RELEASE_CHARS] if release else "",
                "no score" if score is None else f"{score.total}/30, quality gate {score.gate}",
                market.news(d.isin))) if analyst else None
            if view:
                subject = (f"{d.name} results are out: revenue {view.revenue}, "
                           f"guidance {view.guidance}")
                lines = [f"{d.name} ({d.isin})", view.summary,
                         f"Kind of miss: {view.miss}. Thesis: {view.thesis}. "
                         f"Suggestion: {view.action}. {view.reason}",
                         f"What would prove this wrong: {view.risk}"]
            else:
                subject = f"{d.name} results are out" + (f": {numbers}" if numbers else "")
                lines = [f"{d.name} ({d.isin})", "No analysis available this time."]
            if expect:
                lines.append(f"Analysts expected {', '.join(expect)}.")
            if numbers:
                lines.append(f"Reported: {numbers}.")
            if release:
                lines.append(f"Source: {release.source}, {release.url}")
            holding = held.get(d.isin)
            price = close_on_or_before(market.daily_closes(d.isin, today - timedelta(days=10),
                                                           today), today)
            if holding and price is not None:
                sale = tax.simulate_sale(events_by_tax, d.isin, holding.quantity, price, today,
                                         allowance=allowance)
                lines.append(f"Selling all {_shares(holding.quantity)} shares now: "
                             f"tax €{sale.tax_due:,.2f}, you keep €{sale.net_proceeds:,.2f}.")
            elif not holding:
                lines.append("On your watchlist; you don't hold it.")
            lines.append("The conference call isn't in the free data; listen to it or read "
                         "its summary before acting.")
            mailer.send(Email(subject, "\n\n".join(lines) + alerts.DISCLAIMER))
            with engine.begin() as db:
                db.execute(insert(reported).values(isin=d.isin, on=d.day).on_conflict_do_nothing())
            sent.append(d.name)
            covered.append(d)
        if switch_watcher:  # from the next uncovered report, or off once all are covered
            switch_watcher(watch_from([d for d in due if d not in covered] + upcoming))
        return {"sent": sent}

    @app.post("/jobs/earnings-preview")
    def earnings_preview() -> dict[str, Any]:
        """Evening job: one email for the reports due in the next two trading days. Also
        switches the earnings watcher on for tomorrow's reports and today's late ones."""
        today = clock().date()
        if switch_watcher:
            now, next_ = reporting(today)
            switch_watcher(watch_from(now + next_))
        window = set(earnings.next_trading_days(today))
        rows = load_rows()
        names = scalable.readable_names(rows)
        held = {h.isin: h for h in scalable.holdings(rows, today)
                if h.asset is tax.AssetClass.STOCK}
        with engine.connect() as db:
            done = {(isin, on) for isin, on in db.execute(sa.select(previewed))}
        due = []
        for isin in sorted(set(held) | set(watched())):
            for event in market.earnings_events(isin):
                local_day = earnings.local(event).date()
                if local_day in window and (isin, local_day) not in done:
                    company = market.fundamentals(isin)
                    due.append(earnings.Due(isin, names.get(isin) or (company.name if company
                                                                       else isin), event))
        due.sort(key=lambda d: d.event.when)
        if not due:
            return {"sent": 0}

        events_by_tax = scalable.tax_transactions(rows)
        cost = tax.average_cost(events_by_tax)
        allowance = load_settings().sparerpauschbetrag
        sections = []
        for d in due:
            moment = earnings.local(d.event)
            company = market.fundamentals(d.isin)
            history = market.earnings_events(d.isin)
            closes = market.daily_closes(d.isin, today - timedelta(days=1200), today)
            expect = earnings.expectations(d.event, company)
            last = earnings.last_quarter(history, d.event.when)
            move = earnings.typical_move(closes, history, d.event.when)
            lines = [f"{d.name} ({d.isin})",
                     f"{earnings.short_date(moment.date())}, {moment:%H:%M} CET "
                     f"({earnings.session(moment)})"]
            if expect:
                lines.append(f"Analysts expect {', '.join(expect)}.")
            if last:
                lines.append(f"Last quarter: {last}.")
            if move is not None:
                lines.append(f"Typical move on report days: {move:.1f}%.")
            holding = held.get(d.isin)
            price = close_on_or_before(closes, today)
            if holding and price is not None:
                value = holding.quantity * price
                gain = value - cost.get(d.isin, price) * holding.quantity
                sale = tax.simulate_sale(events_by_tax, d.isin, holding.quantity, price, today,
                                         allowance=allowance)
                lines.append(f"You hold {holding.quantity.normalize():f} shares worth "
                             f"€{value:,.2f} ({'+' if gain >= 0 else '−'}€{abs(gain):,.2f} "
                             "since buying).")
                lines.append(f"Selling all now: tax €{sale.tax_due:,.2f}, "
                             f"you keep €{sale.net_proceeds:,.2f}.")
            else:
                lines.append("On your watchlist; you don't hold it.")
            score = scores.score(company) if company else None
            view = analyst.preview(PreviewContext(
                d.name, d.isin, moment.replace(tzinfo=None), ", ".join(expect) or "no estimates",
                last or "no earlier report", "no score" if score is None
                else f"{score.total}/30, quality gate {score.gate}",
                market.news(d.isin))) if analyst else None
            if view and view.watch:
                lines.append("To watch:\n" + "\n".join(f"- {w}" for w in view.watch))
            sections.append("\n".join(lines))
        mailer.send(Email(earnings.subject(due), "\n\n".join(sections) + alerts.DISCLAIMER))
        with engine.begin() as db:
            for d in due:
                db.execute(insert(previewed).values(isin=d.isin, on=d.day).on_conflict_do_nothing())
        return {"sent": len(due)}

    @app.post("/jobs/price-alerts")
    def price_alerts() -> dict[str, Any]:
        """Daily job (scheduler): email holdings that moved another step from the buy price.
        Refreshes the held instruments' prices first."""
        market.refresh({h.isin for h in scalable.holdings(load_rows(), clock().date())}
                       | set(watched()))
        with engine.connect() as db:
            last = {isin: step for isin, step in db.execute(
                sa.select(alert_steps.c.isin, alert_steps.c.step))}
            thresholds = {isin: step for isin, step in db.execute(
                sa.select(alert_thresholds.c.isin, alert_thresholds.c.step))}
        current = load_settings()
        try:
            found, steps = alerts.check(load_rows(), market, last, thresholds,
                                        current.alert_step, current.alert_reference,
                                        clock().date())
        except ValueError as error:  # e.g. a sell without its buy in the imported history
            raise HTTPException(422, str(error)) from error
        uploaded = last_upload()
        note = ""
        if uploaded and clock() - uploaded > STALE_AFTER:
            days = (clock().date() - uploaded.date()).days
            note = (f"\n\nNote: Holdings last updated {days} days ago. "
                    "Upload a fresh Scalable export if you traded since.")
        today = clock().date()
        if found and len(found) <= alerts.MAX_SEPARATE:  # a digest skips the analyst
            events = scalable.tax_transactions(load_rows())
            by_isin = {r["isin"]: r for r in scored(today)}
            enriched = []
            for alert in found:
                row = by_isin.get(alert.isin)
                score = ("no score" if row is None else
                         f"{row['total']}/30, quality gate {row['gate']}, trend {row['trend']}")
                view = analyst.explain_move(MoveContext(
                    alert.name, alert.isin, alert.move, alert.reference, alert.price,
                    alert.shares, score, market.news(alert.isin))) if analyst else None
                sale = tax.simulate_sale(events, alert.isin, alert.shares, alert.price, today,
                                         allowance=current.sparerpauschbetrag)
                enriched.append(alerts.with_view(alert, view, (
                    f"Selling all {alert.shares.normalize():f} shares now: tax €{sale.tax_due:,.2f}, "
                    f"you keep €{sale.net_proceeds:,.2f}.")))
            found = enriched
        for email in alerts.emails(found, note):
            mailer.send(email)
        notify_trend_turns(today)
        with engine.begin() as db:
            # Positions sold since the last run start afresh if bought again.
            db.execute(sa.delete(alert_steps).where(alert_steps.c.isin.not_in(list(steps))))
            for isin, step in steps.items():
                db.execute(insert(alert_steps).values(isin=isin, step=step)
                           .on_conflict_do_update(index_elements=["isin"], set_={"step": step}))
        return {"sent": [a.email.subject for a in found]}

    def owned_or_watched(today: date) -> tuple[set[str], set[str]]:
        held = {h.isin for h in scalable.holdings(load_rows(), today)
                if h.asset is tax.AssetClass.STOCK}
        return held, set(watched())

    @app.post("/jobs/universe-list")
    def universe_list() -> dict[str, Any]:
        """Weekly: what is tradable now. New ISINs wait to be classified; ISINs gone from the
        lists leave the screener (holdings and watchlist always stay)."""
        found = venues.tradable() if venues else None
        if found is None:
            return {"listed": 0, "new": 0, "delisted": 0}
        held, watching = owned_or_watched(clock().date())
        found |= held | watching
        with engine.begin() as db:
            known = {isin: listed for isin, listed in db.execute(
                sa.select(instruments.c.isin, instruments.c.listed))}
            new = [{"isin": i, "listed": True} for i in sorted(found - set(known))]
            for start in range(0, len(new), 1000):  # the Data API caps statement size
                db.execute(insert(instruments).values(new[start:start + 1000]))
            gone = [i for i, listed in known.items() if listed and i not in found]
            back = [i for i, listed in known.items() if not listed and i in found]
            for isins, listed in ((gone, False), (back, True)):
                for start in range(0, len(isins), 1000):
                    db.execute(sa.update(instruments).values(listed=listed)
                               .where(instruments.c.isin.in_(isins[start:start + 1000])))
        return {"listed": len(found), "new": len(new), "delisted": len(gone)}

    @app.post("/jobs/universe")
    def universe_batch() -> dict[str, Any]:
        """One time-boxed batch of universe work, most urgent first: classify new ISINs, then
        market caps older than a month, then scores older than a week."""
        deadline = time.monotonic() + universe.BUDGET
        today = clock().date()
        held, watching = owned_or_watched(today)
        mine = held | watching
        done = {"classified": 0, "capped": 0, "scored": 0}
        c = instruments.c

        with engine.connect() as db:
            todo = [i for (i,) in db.execute(sa.select(c.isin).where(c.listed, c.stock.is_(None))
                                             .order_by(c.isin))]
        for start in range(0, len(todo), universe.CLASSIFY_BATCH):
            if time.monotonic() > deadline:
                return done
            found = source.describe(todo[start:start + universe.CLASSIFY_BATCH])
            with engine.begin() as db:
                for isin, listing in found.items():
                    db.execute(sa.update(instruments).where(c.isin == isin).values(
                        stock=listing.stock, name=listing.name, tickers=",".join(listing.tickers)))
            done["classified"] += len(found)

        with engine.connect() as db:
            todo_caps = list(db.execute(sa.select(c.isin, c.tickers).where(
                c.listed, c.stock, sa.or_(c.capped_on.is_(None),
                                          c.capped_on <= today - universe.CAP_EVERY))
                .order_by(c.capped_on.nulls_first(), c.isin)))

        def save(rows: list[dict[str, Any]], count: str) -> None:
            with engine.begin() as db:
                for row in rows:
                    db.execute(sa.update(instruments).where(c.isin == row["isin"]).values(**row))
            done[count] += len(rows)
            rows.clear()

        misses: list[dict[str, Any]] = []  # empty answers, saved once a lookup succeeds again
        for isin, tickers in todo_caps:
            if time.monotonic() > deadline:
                return done
            source.remember(isin, tuple(t for t in (tickers or "").split(",") if t))
            cap = source.market_cap(isin)
            source.forget(isin)
            misses.append({"isin": isin, "market_cap": cap, "capped_on": today})
            if cap is not None:
                save(misses, "capped")
            elif len(misses) >= universe.GIVE_UP:
                return done
        save(misses, "capped")

        with engine.connect() as db:
            eligible = sa.or_(c.market_cap >= universe.MIN_CAP, c.isin.in_(sorted(mine)))
            todo_scores = list(db.execute(sa.select(c.isin, c.tickers).where(
                c.listed, c.stock, eligible,
                sa.or_(c.scored_on.is_(None), c.scored_on <= today - universe.SCORE_EVERY))
                .order_by(c.scored_on.nulls_first(), c.market_cap.desc().nulls_last())))
            medians = {sector: scores.Peers(pe, growth) for sector, pe, growth in db.execute(
                sa.select(c.sector,
                          sa.func.percentile_cont(0.5).within_group(c.pe).filter(c.pe > 0),
                          sa.func.percentile_cont(0.5).within_group(c.revenue_cagr))
                .where(c.scored_on.is_not(None), c.sector.is_not(None))
                .group_by(c.sector).having(sa.func.count() > scores.MIN_PEERS))}
        for isin, tickers in todo_scores:
            if time.monotonic() > deadline:
                return done
            source.remember(isin, tuple(t for t in (tickers or "").split(",") if t))
            try:
                company = source.fundamentals(isin)
                closes = source.daily_closes(isin, today - timedelta(days=400), today)
                peers = medians.get(company.sector or "") if company else None
                score = scores.score(company, peers or scores.Peers(None, None))
                row = {"isin": isin, "total": score.total, "gate": score.gate,
                       "trend": scores.trend(closes),
                       "axes": json.dumps({a: score.axis(a) for a in scores.AXES}),
                       "sector": company.sector if company else None,
                       "pe": company.pe if company else None,
                       "revenue_cagr": scores.revenue_cagr(company) if company else None,
                       "scored_on": today}
            except Exception:  # noqa: BLE001 - bad data for one stock must not stop the others
                log.exception("Scoring %s failed", isin)
                continue
            finally:
                source.forget(isin)
            if company and company.name:
                row["name"] = company.name
            misses.append(row)
            if company or closes:
                save(misses, "scored")
            elif len(misses) >= universe.GIVE_UP:
                return done
        save(misses, "scored")
        return done

    def screened(gate: str | None = None, min_total: int = 0, sector: str | None = None,
                 trend: str | None = None, limit: int = 300) -> list[dict[str, Any]]:
        held, watching = owned_or_watched(clock().date())
        c = instruments.c
        query = sa.select(instruments).where(
            c.listed, c.stock, c.scored_on.is_not(None), c.total >= min_total,
            sa.or_(c.market_cap >= universe.MIN_CAP, c.isin.in_(sorted(held | watching))))
        if gate:
            query = query.where(c.gate == gate)
        if sector:
            query = query.where(c.sector == sector)
        if trend:
            query = query.where(c.trend == trend)
        with engine.connect() as db:
            rows = db.execute(query.order_by(c.total.desc(), c.market_cap.desc().nulls_last())
                              .limit(limit)).all()
        return [{"isin": r.isin, "name": r.name, "country": r.isin[:2], "sector": r.sector,
                 "market_cap": None if r.market_cap is None else f"{r.market_cap:.0f}",
                 "total": r.total, "gate": r.gate, "trend": r.trend,
                 "axes": json.loads(r.axes) if r.axes else None,
                 "scored_on": r.scored_on.isoformat(), "held": r.isin in held,
                 "watched": r.isin in watching} for r in rows]

    def new_candidates() -> list[dict[str, Any]]:
        """The best stocks not yet held or watched, one listing per company (a share and its ADR
        have separate ISINs but the same name)."""
        with engine.connect() as db:
            taken = set(db.scalars(sa.select(instruments.c.name).where(
                instruments.c.isin.in_(sorted(set().union(*owned_or_watched(clock().date())))))))
        found: list[dict[str, Any]] = []
        for r in screened("pass", universe.CANDIDATE_TOTAL, trend="up"):
            if not r["held"] and not r["watched"] and r["name"] not in taken:
                found.append(r)
                taken.add(r["name"])
        return found[:universe.CANDIDATES]

    @app.get("/screener")
    def screener(gate: str | None = None, min_total: int = 0, sector: str | None = None,
                 trend: str | None = None, limit: int = Query(300, le=1000)
                 ) -> list[dict[str, Any]]:
        """The universe ranked by score; holdings and watchlist are marked."""
        return screened(gate, min_total, sector, trend, limit)

    @app.get("/backtests")
    def latest_backtest() -> dict[str, Any] | None:
        """The newest backtest results. Always indicative: prices of delisted companies are
        missing, so they are evidence to read and switch no suggestions on."""
        with engine.connect() as db:
            row = db.execute(sa.select(backtests).order_by(backtests.c.run_on.desc())
                             .limit(1)).first()
        if row is None:
            return None
        return {"run_on": row.run_on.isoformat(), "indicative_only": True,
                **json.loads(row.results)}

    def week_briefing(today: date) -> dict[str, Any]:
        start, end = briefing.week(today)
        current = load_settings()
        rows = load_rows()
        view = risk.assess(rows, market, current.limits(), end)

        def close(isin: str, day: date) -> Decimal | None:
            return close_on_or_before(market.daily_closes(isin, day - timedelta(days=10), day), day)

        moves, before, after = [], Decimal(0), Decimal(0)
        for p in view.positions:
            then, now = close(p.isin, start), close(p.isin, end)
            if then and now:
                before += p.quantity * then
                after += p.quantity * now
                moves.append(((now / then - 1) * 100, p, p.quantity * now))
        moves.sort(key=lambda m: m[0], reverse=True)
        movers = [{"isin": p.isin, "name": p.name, "value": _money(value),
                   "change_pct": _percent(move)} for move, p, value in moves]
        bench_then, bench_now = close(current.benchmark_isin, start), close(current.benchmark_isin, end)

        stocks = scored(end)
        with engine.connect() as db:
            last = {r.isin: r for r in db.execute(sa.select(briefing_state))}
            summary = db.execute(sa.select(briefings).order_by(briefings.c.on.desc())
                                 .limit(1)).first()
        changes = []
        for row in stocks:
            for event in market.earnings_events(row["isin"]):
                result = earnings.eps_result(event)
                if result and start < earnings.local(event).date() <= today:
                    changes.append({"isin": row["isin"], "name": row["name"],
                                    "what": f"reported {result}"})
            old = last.get(row["isin"])
            if old and old.trend and row["trend"] and old.trend != row["trend"]:
                changes.append({"isin": row["isin"], "name": row["name"],
                                "what": f"trend turned {row['trend']} (was {old.trend})"})
            if old and old.total is not None and old.total != row["total"]:
                changes.append({"isin": row["isin"], "name": row["name"],
                                "what": f"score {old.total} → {row['total']}/30"})

        risks = [briefing.risk_sentence(w) for w in view.warnings]
        risks += [f"{r['name']}: strong fundamentals ({r['total']}/30) but a falling trend."
                  for r in stocks if r["held"] and r["flags"]]
        risks += [f"{r['name']} fails the quality gate (score {r['total']}/30)."
                  for r in stocks if r["held"] and r["gate"] == "fail"]
        uploaded = last_upload()
        if uploaded and clock() - uploaded > STALE_AFTER:
            risks.append(f"Holdings last updated {(clock().date() - uploaded.date()).days} days "
                         "ago; upload a fresh Scalable export.")

        window = set(earnings.next_trading_days(today, briefing.AHEAD))
        ahead = sorted(({"isin": r["isin"], "name": r["name"], "at": e.when,
                         "when": briefing.when(e)}
                        for r in stocks for e in market.earnings_events(r["isin"])
                        if earnings.local(e).date() in window), key=lambda a: a["at"])
        try:
            year = tax.assess(scalable.tax_transactions(rows), current.sparerpauschbetrag
                              ).year(today.year)
            tax_line: dict[str, Any] | None = {
                "year": today.year, "tax_due": _money(year.tax_due),
                "allowance_left": _money(current.sparerpauschbetrag - year.allowance_used)}
        except ValueError:  # e.g. a sell without its buy in the imported history
            tax_line = None
        return {
            "week": {"start": start.isoformat(), "end": end.isoformat()},
            "value": _money(view.total_value),
            "change": _money(after - before) if before else None,
            "change_pct": _percent((after / before - 1) * 100) if before else None,
            "benchmark_pct": _percent((bench_now / bench_then - 1) * 100)
            if bench_then and bench_now else None,
            "drawdown": _percent(view.drawdown),
            "movers": movers, "changes": changes, "risks": risks,
            "ahead": [{k: v for k, v in a.items() if k != "at"} for a in ahead],
            "tax": tax_line,
            "candidates": [] if picks_are_off() else new_candidates(),
            "summary": None if summary is None else {
                "on": summary.on.isoformat(), "text": summary.summary,
                "focus": json.loads(summary.focus)},
            "_stocks": stocks,
        }

    def benchmark_label() -> str:
        return "MSCI World" if load_settings().benchmark_isin == Settings().benchmark_isin \
            else "the benchmark"

    @app.get("/briefing")
    def get_briefing() -> dict[str, Any]:
        found = week_briefing(clock().date())
        found.pop("_stocks")
        return found

    @app.post("/jobs/weekly-briefing")
    def weekly_briefing() -> dict[str, Any]:
        """Saturday morning: the week in one email; remembers scores and trends for next week."""
        today = clock().date()
        found = week_briefing(today)
        stocks = found.pop("_stocks")
        label = benchmark_label()
        view = analyst.weekly(briefing.text(found, label)) if analyst else None
        mailer.send(briefing.email(found, label, view))
        with engine.begin() as db:
            if view:
                values = {"summary": view.summary, "focus": json.dumps(view.focus)}
                db.execute(insert(briefings).values(on=today, **values)
                           .on_conflict_do_update(index_elements=["on"], set_=values))
            for row in stocks:
                state = {"total": row["total"], "trend": row["trend"]}
                db.execute(insert(briefing_state).values(isin=row["isin"], **state)
                           .on_conflict_do_update(index_elements=["isin"], set_=state))
        return {"sent": True}

    @app.post("/jobs/running-cost")
    def running_cost() -> dict[str, int]:
        """Weekly: what the account cost in the last 13 calendar months."""
        today = clock().date()
        found = costs.monthly(review.add_months(today.replace(day=1), -12),
                              review.add_months(today.replace(day=1), 1)) if costs else None
        for month, eur in (found or {}).items():
            with engine.begin() as db:
                db.execute(insert(running_costs).values(month=month, eur=eur).on_conflict_do_update(
                    index_elements=["month"], set_={"eur": eur}))
        return {"months": len(found or {})}

    def stored_costs() -> dict[date, Decimal]:
        with engine.connect() as db:
            return {r.month: r.eur for r in db.execute(sa.select(running_costs))}

    @app.get("/costs")
    def get_costs() -> dict[str, Any]:
        """The running cost of a year, from the finished months, against the target and cap."""
        today = clock().date()
        current = load_settings()
        value = risk.assess(load_rows(), market, current.limits(), today).total_value
        year = review.year_of_costs(stored_costs(), today)
        pct = year / value * 100 if year is not None and value else None
        return {"year": _money(year) if year is not None else None,
                "pct": _money(pct) if pct is not None else None,
                "target_pct": str(review.COST_TARGET), "cap_pct": str(review.COST_CAP),
                "status": review.cost_status(pct)}

    def stored_reviews() -> list[sa.Row[Any]]:
        with engine.connect() as db:
            return list(db.execute(sa.select(reviews).order_by(reviews.c.end.desc())))

    def review_start(found: list[sa.Row[Any]]) -> date | None:
        return found[0].end if found else journal_start()

    @app.get("/reviews")
    def get_reviews() -> dict[str, Any]:
        found = stored_reviews()
        start = review_start(found)
        return {"next_due": review.add_months(start, 12).isoformat() if start else None,
                "picks_off": picks_are_off(),
                "reviews": [{**json.loads(r.results), "switch_off": r.switch_off} for r in found]}

    @app.post("/reviews/{end}/decision")
    def decide_review(end: date, body: ReviewDecision) -> dict[str, Any]:
        with engine.begin() as db:
            done = db.execute(sa.update(reviews).where(reviews.c.end == end)
                              .values(switch_off=body.switch_off).returning(reviews.c.end)).first()
        if done is None:
            raise HTTPException(404, "No such review")
        return {"end": end.isoformat(), "switch_off": body.switch_off}

    @app.post("/jobs/annual-review")
    def annual_review() -> dict[str, bool]:
        """Run from the weekly chain: does the review once 12 months have passed."""
        found = stored_reviews()
        start = review_start(found)
        if start is None or clock().date() < (end := review.add_months(start, 12)):
            return {"reviewed": False}
        current = load_settings()
        recs = [(r.on, journal.Recommendation(r.isin, r.name, r.side, r.amount, r.shares))
                for r in stored_recommendations()]
        since = journal_start()
        assert since is not None  # a review exists only after the first plan
        made = review.build(load_rows(), market, current.benchmark_isin, since, start, end, recs,
                            stored_costs(), current.trade_fee,
                            found[0].verdict if found else None)
        if made is None:
            log.warning("Annual review waits for prices of %s", current.benchmark_isin)
            return {"reviewed": False}
        with engine.begin() as db:
            db.execute(insert(reviews).values(end=end, verdict=made["verdict"],
                                              results=json.dumps(made)))
        mailer.send(review.email(made, benchmark_label()))
        return {"reviewed": True}

    app.state.jobs = {"refresh-market": refresh_market, "price-alerts": price_alerts,
                      "refresh-fundamentals": refresh_fundamentals,
                      "earnings-preview": earnings_preview, "earnings-watch": earnings_watch,
                      "weekly-briefing": weekly_briefing, "universe-list": universe_list,
                      "running-cost": running_cost, "annual-review": annual_review,
                      "universe": universe_batch}
    return app
