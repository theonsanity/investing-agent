"""HTTP API: the only entry point for the web app."""

from __future__ import annotations

import dataclasses
from datetime import date
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from fastapi import FastAPI, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.dialects.postgresql import insert

from investing_agent import audit, plan, risk, scalable, tax
from investing_agent.market import MarketData
from investing_agent.store import broker_rows, settings



class Settings(BaseModel):
    sparerpauschbetrag: Decimal = Field(default=tax.SPARERPAUSCHBETRAG, ge=0)
    benchmark_isin: str = "IE00B4L5Y983"  # iShares Core MSCI World
    position_limit: Decimal = Field(default=Decimal(10), gt=0, le=100)  # % per single stock
    sector_limit: Decimal = Field(default=Decimal(35), gt=0, le=100)  # % per sector
    thesis_check: Decimal = Field(default=Decimal(20), gt=0, le=100)  # % below a stock's peak
    drawdown_warning: Decimal = Field(default=Decimal(15), gt=0, le=100)  # % below peak
    drawdown_limit: Decimal = Field(default=Decimal(25), gt=0, le=100)  # % below peak

    def limits(self) -> risk.Limits:
        return risk.Limits(self.position_limit, self.sector_limit, self.thesis_check,
                           self.drawdown_warning, self.drawdown_limit)


def _money(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.2f}"


def _percent(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.1f}"


def create_app(engine: sa.Engine, market: MarketData) -> FastAPI:
    app = FastAPI(title="Investing Agent")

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
        with engine.begin() as db:
            for row in parsed.rows:
                inserted = db.execute(insert(broker_rows).values(**dataclasses.asdict(row))
                                      .on_conflict_do_nothing(index_elements=["reference"])
                                      .returning(broker_rows.c.reference)).first()
                new += inserted is not None
        return {"new": new, "duplicates": len(parsed.rows) - new, "ignored": parsed.ignored,
                "rejected": [dataclasses.asdict(r) for r in parsed.rejected],
                "unknown_types": parsed.unknown_types}

    @app.get("/holdings")
    def holdings() -> list[dict[str, str]]:
        return [{"isin": h.isin, "name": h.name, "quantity": str(h.quantity.normalize())}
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
            "positions": [{"isin": p.isin, "name": p.name, "asset": p.asset.value,
                           "quantity": str(p.quantity.normalize()), "value": _money(p.value),
                           "weight": _percent(p.weight)} for p in view.positions],
            "sectors": [{"sector": s, "weight": _percent(w)} for s, w in view.sectors],
            "drawdown": _percent(view.drawdown),
            "defensive": view.defensive,
            "warnings": [{"kind": w.kind, "subject": w.subject, "value": _percent(w.value),
                          "limit": _percent(w.limit)} for w in view.warnings],
        }

    @app.get("/plan")
    def monthly_plan(amount: Decimal = Query(gt=0), as_of: date | None = None) -> dict[str, Any]:
        today = as_of or date.today()
        current = load_settings()
        rows = load_rows()
        view = risk.assess(rows, market, current.limits(), today)
        result = plan.monthly(amount, view, rows, current.position_limit,
                              current.sparerpauschbetrag, current.benchmark_isin, today)
        return {
            "etf": _money(result.etf), "stocks": _money(result.stocks),
            "etf_target": result.etf_target, "eligible_stocks": result.eligible_stocks,
            "trims": [{"name": t.name, "shares": str(t.shares.normalize()),
                       "proceeds": _money(t.proceeds), "tax_due": _money(t.tax_due),
                       "net_proceeds": _money(t.net_proceeds)} for t in result.trims],
            "reasons": result.reasons,
        }

    return app
