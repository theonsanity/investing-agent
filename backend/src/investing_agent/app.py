"""HTTP API: the only entry point for the web app."""

from __future__ import annotations

import dataclasses
from datetime import date
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from fastapi import FastAPI, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.dialects.postgresql import insert

from investing_agent import scalable, tax
from investing_agent.store import broker_rows, settings



class Settings(BaseModel):
    sparerpauschbetrag: Decimal = Field(default=tax.SPARERPAUSCHBETRAG, ge=0)


def create_app(engine: sa.Engine) -> FastAPI:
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
        quantity: dict[str, Decimal] = {}
        names: dict[str, str] = {}
        for row in load_rows(broker_rows.c.type.in_(scalable.POSITION_TYPES)):
            quantity[row.isin] = quantity.get(row.isin, Decimal(0)) + row.share_change
            names[row.isin] = row.name
        return [{"isin": isin, "name": names[isin], "quantity": str(q.normalize())}
                for isin, q in sorted(quantity.items()) if q > 0]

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

    return app
