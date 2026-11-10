"""Scores: holdings and watchlist scored on five categories, and suggestions from every stock
of €1B or more tradable on Scalable (the screener's universe, rescored weekly).

Scores come from Yahoo fundamentals and are separate from the 12 rules, which use SWS numbers.
"""

from __future__ import annotations

import csv
import dataclasses
import io
import json
import logging
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter, Query, Response
from sqlalchemy.dialects.postgresql import insert

from investing_agent import roles, scalable, scores, sws_export, tax, universe
from investing_agent.inputs import thresholds
from investing_agent.market import MarketData
from investing_agent.market_store import StoredMarket
from investing_agent.store import instruments, settings, watchlist

log = logging.getLogger(__name__)
SWS_KEY = "sws_ideas"  # settings row: the ideas list as last imported into Simply Wall St


def router(engine: sa.Engine, market: StoredMarket, source: MarketData,
           load_rows: Callable[[], list[scalable.BrokerRow]], clock: Callable[[], datetime],
           venues: universe.Venues | None) -> tuple[APIRouter, dict[str, Callable[[], Any]]]:
    """The API routes, and the scheduled jobs by name."""
    api = APIRouter()

    def watched() -> list[str]:
        with engine.connect() as db:
            return [isin for (isin,) in db.execute(sa.select(watchlist.c.isin))]

    def owned_or_watched(today: date) -> tuple[set[str], set[str]]:
        held = {h.isin for h in scalable.holdings(load_rows(), today)
                if h.asset is tax.AssetClass.STOCK}
        return held, set(watched())

    @api.get("/watchlist")
    def get_watchlist() -> list[str]:
        return watched()

    @api.put("/watchlist/{isin}")
    def watch(isin: str) -> dict[str, str]:
        with engine.begin() as db:
            db.execute(insert(watchlist).values(isin=isin).on_conflict_do_nothing())
        return {"isin": isin}

    @api.delete("/watchlist/{isin}")
    def unwatch(isin: str) -> dict[str, str]:
        with engine.begin() as db:
            db.execute(sa.delete(watchlist).where(watchlist.c.isin == isin))
        return {"isin": isin}

    def scored(as_of: date) -> list[dict[str, Any]]:
        """Single stocks held plus the watchlist, each with its score and trend."""
        rows = load_rows()
        names = scalable.readable_names(rows)
        held = {h.isin for h in scalable.holdings(rows, as_of) if h.asset is tax.AssetClass.STOCK}
        isins = sorted(held | set(watched()))
        companies = {isin: market.fundamentals(isin) for isin in isins}
        snapshot = sws_export.load(engine)
        stale_days = thresholds().sws_stale_days
        result = []
        for isin in isins:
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
                "proposed_role": roles.propose(False, None, company, score, thresholds())
                if company else None,
                "flags": ["strong_but_falling"] if score.gate == "pass"
                and score.total >= scores.STRONG and direction == "down" else [],
                "checks": score.checks,
                **ranked(score.total, sws_export.view(isin, snapshot, company, as_of,
                                                      stale_days)),
            })
        return result

    def ranked(total: int, opinion: dict[str, Any]) -> dict[str, Any]:
        """The score plus a valuation bonus: SWS's discount to fair value, else the analysts'."""
        sws = opinion["sws"]
        basis = sws["discount_pct"] if sws and sws["discount_pct"] is not None \
            else opinion["analyst_discount_pct"]
        bonus = sws_export.rank_bonus(None if basis is None else Decimal(basis))
        return {**opinion, "rank": total + bonus, "rank_bonus": bonus,
                "rank_source": "SWS" if sws and sws["discount_pct"] is not None
                else "analysts" if basis is not None else None}

    @api.get("/scores")
    def get_scores(as_of: date | None = None) -> list[dict[str, Any]]:
        return [{k: v for k, v in row.items() if k != "checks"}
                for row in scored(as_of or clock().date())]

    @api.get("/analyze/{isin}")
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

    def refresh_fundamentals() -> dict[str, Any]:
        """Weekly: statements and estimates for held stocks and the watchlist."""
        held, watching = owned_or_watched(clock().date())
        market.refresh_fundamentals(held | watching)
        return {"refreshed": len(held | watching)}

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

    @api.get("/candidates")
    def candidates() -> list[dict[str, Any]]:
        """Suggestions: the best stocks not yet held or watched (quality gate passed, high
        score, trend up), one listing per company (a share and its ADR share a name)."""
        with engine.connect() as db:
            taken = set(db.scalars(sa.select(instruments.c.name).where(
                instruments.c.isin.in_(sorted(set().union(*owned_or_watched(clock().date())))))))
        found: list[dict[str, Any]] = []
        for r in screened("pass", universe.CANDIDATE_TOTAL, trend="up"):
            if not r["held"] and not r["watched"] and r["name"] not in taken:
                found.append(r)
                taken.add(r["name"])
        return found[:universe.CANDIDATES]

    # --- The ideas list mirrored as a portfolio in Simply Wall St ---
    # SWS has no API: the app exports the week's changes as a file the user imports into the
    # "Ideas" portfolio there (1-share buys for new names, sells for names that dropped out),
    # then confirms; until then the screens remind them.

    def sws_ideas_list() -> list[dict[str, Any]]:
        """The best stocks not held or watched: quality gate passed, a high score, a trend
        that is not down, €3 billion or more; one listing per company."""
        with engine.connect() as db:
            taken = set(db.scalars(sa.select(instruments.c.name).where(
                instruments.c.isin.in_(sorted(set().union(*owned_or_watched(clock().date())))))))
        found: list[dict[str, Any]] = []
        for r in screened("pass", universe.SWS_IDEA_TOTAL, limit=1000):
            if (r["held"] or r["watched"] or r["name"] in taken or r["trend"] == "down"
                    or r["market_cap"] is None
                    or Decimal(r["market_cap"]) < universe.SWS_IDEA_CAP):
                continue
            found.append(r)
            taken.add(r["name"])
            if len(found) == universe.SWS_IDEAS:
                break
        return found

    def sws_stored() -> dict[str, Any]:
        with engine.connect() as db:
            raw = db.scalar(sa.select(settings.c.value).where(settings.c.key == SWS_KEY))
        stored: dict[str, Any] = json.loads(raw) if raw else {"holdings": [],
                                                              "imported_on": None}
        return stored

    def sws_state() -> dict[str, Any]:
        """Compared by company name: a company SWS holds under another listing (a share and
        its ADR) counts as held, and a sale names the listing SWS actually holds."""
        stored = sws_stored()
        ideas = sws_ideas_list()
        current = {r["name"] for r in ideas}
        in_sws = {h["name"] for h in stored["holdings"]}
        add = [r["isin"] for r in ideas if r["name"] not in in_sws]
        remove = [h for h in stored["holdings"] if h["name"] not in current]
        scored_on = max((r["scored_on"] for r in ideas), default=None)
        return {"ideas": ideas, "in_sws": [h["isin"] for h in stored["holdings"]],
                "imported_on": stored["imported_on"], "scored_on": scored_on, "add": add,
                "remove": remove, "due": bool(add or remove)}

    @api.get("/sws/ideas")
    def sws_ideas() -> dict[str, Any]:
        """The ideas list, what SWS holds since the last import, and the changes still due."""
        return sws_state()

    @api.get("/sws/ideas.csv")
    def sws_ideas_csv() -> Response:
        """The changes as an SWS trade file: a 1-share buy per new idea, a 1-share sell per
        idea that dropped out, at the last close in euros (the price only sets the dummy cost)."""
        state = sws_state()
        today = clock().date()
        names = {r["isin"]: r["name"] for r in state["ideas"]}
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["ISIN", "Name", "Transaction type", "Date", "Shares", "Price",
                         "Currency"])
        rows = [(r["isin"], r["name"], "Sell") for r in state["remove"]] + \
            [(isin, names[isin], "Buy") for isin in state["add"]]
        for isin, name, side in rows:
            closes = market.daily_closes(isin, today - timedelta(days=10), today)
            price = closes[max(closes)] if closes else None
            writer.writerow([isin, name, side, today.strftime("%d/%m/%Y"), 1,
                             "" if price is None else f"{price:.2f}", "EUR"])
        return Response(out.getvalue(), media_type="text/csv", headers={
            "Content-Disposition": f'attachment; filename="sws-ideas-{today.isoformat()}.csv"'})

    @api.post("/sws/ideas/imported")
    def sws_ideas_imported() -> dict[str, Any]:
        """The user imported the file: SWS now holds this week's list (keeping the listing
        it already holds for a company that stayed)."""
        state = sws_state()
        kept = [h for h in sws_stored()["holdings"] if h not in state["remove"]]
        added = [{"isin": r["isin"], "name": r["name"]} for r in state["ideas"]
                 if r["isin"] in state["add"]]
        value = json.dumps({"holdings": kept + added,
                            "imported_on": clock().date().isoformat()})
        with engine.begin() as db:
            db.execute(insert(settings).values(key=SWS_KEY, value=value).on_conflict_do_update(
                index_elements=[settings.c.key], set_={"value": value}))
        return sws_state()

    @api.get("/screener")
    def screener(gate: str | None = None, min_total: int = 0, sector: str | None = None,
                 trend: str | None = None, limit: int = Query(300, le=1000)
                 ) -> list[dict[str, Any]]:
        """The universe ranked by score; holdings and watchlist are marked."""
        return screened(gate, min_total, sector, trend, limit)

    jobs: dict[str, Callable[[], Any]] = {"refresh-fundamentals": refresh_fundamentals,
                                          "universe-list": universe_list,
                                          "universe": universe_batch}
    for name, job in jobs.items():
        api.add_api_route(f"/jobs/{name}", job, methods=["POST"])
    return api, jobs
