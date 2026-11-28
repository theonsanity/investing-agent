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
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter, Query, Response
from sqlalchemy.dialects.postgresql import insert

from investing_agent import roles, scalable, scores, signals, sws_export, tax, universe
from investing_agent.inputs import thresholds
from investing_agent.market import Fundamentals, MarketData
from investing_agent.market_store import StoredMarket
from investing_agent.store import instruments, settings, watchlist

log = logging.getLogger(__name__)
SWS_KEY = "sws_watchlist"  # settings row: 3️⃣ Watchlist in Simply Wall St as last imported
FETCH_BUDGET = 12.0  # seconds of fetching per Scores request; the API stops at 29
TREND_ORDER = {"up": 0, "sideways": 1}  # filling the watchlist: rising first, unknown last


def analyst_discount(company: Fundamentals | None) -> Decimal | None:
    """How far the price is below the analysts' mean target, in % (negative: above it)."""
    if company is None or not company.price or not company.target_price:
        return None
    return round((company.target_price - company.price) / company.target_price * 100, 1)


def listing_currency(isin: str, tickers: tuple[str, ...]) -> str:
    """The currency SWS prices a stock in: dollars for a US company (or one only listed in the
    US), otherwise euros from the German listing. Yahoo tickers without a suffix are US."""
    us = [t for t in tickers if "." not in t]
    german = [t for t in tickers if t.endswith((".DE", ".F"))]
    return "USD" if us and (isin.startswith("US") or not german) else "EUR"


def router(engine: sa.Engine, market: StoredMarket, source: MarketData,
           load_rows: Callable[[], list[scalable.BrokerRow]], clock: Callable[[], datetime],
           venues: universe.Venues | None, refresh_later: Callable[[], None] | None = None,
           ) -> tuple[APIRouter, dict[str, Callable[[], Any]],
                      Callable[[date], list[dict[str, Any]]]]:
    """The API routes, the scheduled jobs by name, and `scored` (holdings and watchlist with
    their scores and second opinion, for the opportunities). `refresh_later` starts the market
    refresh in the background (it fills what Scores could not fetch in time)."""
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
        sws_skip(isin, False)  # first: the SWS state is seeded from the watchlist before it
        with engine.begin() as db:
            db.execute(insert(watchlist).values(isin=isin).on_conflict_do_nothing())
        return {"isin": isin}

    @api.delete("/watchlist/{isin}")
    def unwatch(isin: str) -> dict[str, str]:
        sws_skip(isin, True)
        with engine.begin() as db:
            db.execute(sa.delete(watchlist).where(watchlist.c.isin == isin))
        return {"isin": isin}

    def scored(as_of: date) -> list[dict[str, Any]]:
        """Single stocks held plus the watchlist, each with its score and trend."""
        rows = load_rows()
        names = scalable.readable_names(rows)
        held = {h.isin for h in scalable.holdings(rows, as_of) if h.asset is tax.AssetClass.STOCK}
        isins = sorted(held | set(watched()))
        pending = fetch_within_budget(isins)
        isins = [i for i in isins if i not in pending]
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
                **ranked(score.total, score.gate, direction,
                         sws_export.view(isin, snapshot, company, as_of, stale_days)),
            })
        for isin in sorted(pending):  # listed, but without numbers until the refresh is done
            result.append({
                "isin": isin, "name": names.get(isin) or isin, "sector": None,
                "held": isin in held, "axes": {axis: 0 for axis in scores.AXES}, "total": 0,
                "known": 0, "gate": "not_enough_data", "trend": None, "proposed_role": None,
                "flags": ["loading"], "checks": [], "sws": None, "analyst_discount_pct": None,
                "disagree": False, "rank": None, "rank_bonus": 0, "rank_source": None,
                "signal": None, "signal_points": 0, "signal_reasons": [], "discount_pct": None})
        return result

    def fetch_within_budget(isins: list[str]) -> set[str]:
        """Fetch stocks with nothing stored yet (newly watched) for at most FETCH_BUDGET
        seconds, so the request ends inside the API's time limit. What is left is fetched by
        the market refresh in the background, and shows on the next load."""
        started = time.monotonic()
        left = market.missing(isins)
        while left and time.monotonic() - started < FETCH_BUDGET:
            market.fill([left.pop(0)])
        if left and refresh_later is not None:
            refresh_later()
        return set(left)

    def ranked(total: int, gate: str, direction: str | None, opinion: dict[str, Any]
               ) -> dict[str, Any]:
        """The score plus a valuation bonus (SWS's discount to fair value, else the analysts'),
        and the signal from score, valuation and trend."""
        sws = opinion["sws"]
        basis = sws["discount_pct"] if sws and sws["discount_pct"] is not None \
            else opinion["analyst_discount_pct"]
        discount = None if basis is None else Decimal(basis)
        bonus = sws_export.rank_bonus(discount)
        label, points, reasons = signals.signal(total, gate, direction, discount)
        return {**opinion, "rank": total + bonus, "rank_bonus": bonus,
                "rank_source": "SWS" if sws and sws["discount_pct"] is not None
                else "analysts" if basis is not None else None,
                "discount_pct": None if discount is None else f"{discount:.1f}",
                "signal": label, "signal_points": points, "signal_reasons": reasons}

    @api.get("/scores")
    def get_scores(as_of: date | None = None) -> list[dict[str, Any]]:
        return [{k: v for k, v in row.items() if k != "checks"}
                for row in scored(as_of or clock().date())]

    @api.get("/analyze/{isin}")
    def analyze(isin: str, as_of: date | None = None) -> dict[str, Any]:
        """One stock's full report: every check with its figure, the score and the trend."""
        today = as_of or clock().date()
        row = next((r for r in scored(today) if r["isin"] == isin), None)
        if row is None or "loading" in row["flags"]:  # not scored with the others: alone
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
                       "analyst_discount": analyst_discount(company),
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
        snapshot = sws_export.load(engine)
        found = []
        for r in rows:
            sws = snapshot.get(r.isin)
            sws_discount = sws[1].get("discount_pct") if sws else None
            discount = Decimal(sws_discount) if sws_discount else r.analyst_discount
            total = r.total or 0
            label, points, reasons = signals.signal(total, r.gate, r.trend, discount)
            bonus = sws_export.rank_bonus(discount)
            found.append({
                "isin": r.isin, "name": r.name, "country": r.isin[:2], "sector": r.sector,
                "market_cap": None if r.market_cap is None else f"{r.market_cap:.0f}",
                "total": total, "gate": r.gate, "trend": r.trend,
                "axes": json.loads(r.axes) if r.axes else None,
                "scored_on": r.scored_on.isoformat(), "held": r.isin in held,
                "watched": r.isin in watching, "rank": total + bonus, "rank_bonus": bonus,
                "rank_source": "SWS" if sws_discount else "analysts" if discount is not None
                else None, "discount_pct": None if discount is None else f"{discount:.1f}",
                "signal": label, "signal_points": points, "signal_reasons": reasons})
        return found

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

    # --- The watchlist mirrored as the 3️⃣ Watchlist portfolio in Simply Wall St ---
    # SWS has no API. Each week the best 30 are worked out: watched stocks stay while they
    # still qualify, those that fail leave, and empty slots fill from the whole market by rank.
    # The app exports the changes as a trade file (1-share buys and sells) the user imports
    # into SWS. Nothing changes on the app's watchlist until the user presses Done.

    def sws_save(stored: dict[str, Any]) -> None:
        value = json.dumps(stored)
        with engine.begin() as db:
            db.execute(insert(settings).values(key=SWS_KEY, value=value).on_conflict_do_update(
                index_elements=[settings.c.key], set_={"value": value}))

    def sws_stored() -> dict[str, Any]:
        """What 3️⃣ Watchlist in SWS holds since the last import. The first read seeds it with
        the app's watchlist, which was copied into SWS by hand."""
        with engine.connect() as db:
            raw = db.scalar(sa.select(settings.c.value).where(settings.c.key == SWS_KEY))
        if raw:
            stored: dict[str, Any] = json.loads(raw)
            return stored
        with engine.connect() as db:
            rows = db.execute(sa.select(watchlist.c.isin, instruments.c.name).select_from(
                watchlist.outerjoin(instruments, instruments.c.isin == watchlist.c.isin))
                .order_by(watchlist.c.isin)).all()
        stored = {"holdings": [{"isin": isin, "name": name or isin} for isin, name in rows],
                  "imported_on": None, "skipped": []}
        sws_save(stored)
        return stored

    def sws_skip(isin: str, skipped: bool) -> None:
        """A stock unwatched by hand is not refilled from the market until watched again."""
        stored = sws_stored()
        current = set(stored.get("skipped", []))
        stored["skipped"] = sorted(current | {isin} if skipped else current - {isin})
        sws_save(stored)

    def sws_watchlist_state() -> dict[str, Any]:
        held, watching = owned_or_watched(clock().date())
        stored = sws_stored()
        skipped = set(stored.get("skipped", []))
        snapshot = sws_export.load(engine)
        c = instruments.c
        with engine.connect() as db:
            known = {r.isin: r for r in db.execute(sa.select(instruments).where(
                c.isin.in_(sorted(held | watching))))}
            pool = db.execute(sa.select(instruments).where(
                c.listed, c.stock, c.scored_on.is_not(None), c.gate == "pass",
                c.total >= universe.SWS_WATCH_TOTAL, c.market_cap >= universe.MIN_CAP,
                sa.or_(c.trend.is_(None), c.trend != "down"))).all()
        in_sws = {h["isin"]: h["name"] for h in stored["holdings"]}

        def entry(isin: str, r: Any, status: str, reason: str | None = None) -> dict[str, Any]:
            total = r.total if r is not None and r.total is not None else 0
            sws = snapshot.get(isin)
            sws_discount = sws[1].get("discount_pct") if sws else None
            analyst = r.analyst_discount if r is not None else None
            basis = Decimal(sws_discount) if sws_discount else analyst
            bonus = sws_export.rank_bonus(basis)
            return {"isin": isin, "name": (r.name if r is not None else None)
                    or in_sws.get(isin) or isin,
                    "sector": r.sector if r is not None else None,
                    "market_cap": None if r is None or r.market_cap is None
                    else f"{r.market_cap:.0f}",
                    "total": total, "gate": r.gate if r is not None else None,
                    "trend": r.trend if r is not None else None,
                    "rank": total + bonus, "rank_bonus": bonus,
                    "rank_source": "SWS" if sws_discount else "analysts" if analyst is not None
                    else None,
                    "scored_on": r.scored_on.isoformat() if r is not None and r.scored_on
                    else None, "status": status, "reason": reason}

        def failure(isin: str, r: Any) -> str | None:
            if isin in held:
                return "now held"
            if r is None or r.scored_on is None:
                return None  # not scored yet: no reason to drop it
            if r.gate != "pass":
                return "failed the quality gate"
            if (r.total or 0) < universe.SWS_WATCH_TOTAL:
                return f"score {r.total} of 30, under {universe.SWS_WATCH_TOTAL}"
            if r.trend == "down":
                return "trend turned down"
            return None

        def order(row: dict[str, Any]) -> tuple[int, int, Decimal]:
            return (-row["rank"], TREND_ORDER.get(row["trend"], 2),
                    -Decimal(row["market_cap"] or 0))

        kept, dropped = [], []
        for isin in sorted(watching):
            why = failure(isin, known.get(isin))
            if why:
                dropped.append(entry(isin, known.get(isin), "drop", why))
            else:
                kept.append(entry(isin, known.get(isin), "keep"))
        kept = sorted(kept, key=order)[:universe.SWS_WATCHLIST]  # SWS holds 30 at most

        taken = {r["name"] for r in kept} | {r["name"] for r in dropped} | \
            {r.name for isin, r in known.items() if isin in held and r.name}
        sectors = Counter(r["sector"] for r in kept if r["sector"])
        fills: list[dict[str, Any]] = []
        for row in sorted((entry(r.isin, r, "new") for r in pool
                           if r.isin not in held | watching | skipped), key=order):
            if len(kept) + len(fills) >= universe.SWS_WATCHLIST:
                break
            if row["name"] in taken or (row["sector"] and
                                        sectors[row["sector"]] >= universe.SWS_SECTOR_MAX):
                continue
            fills.append(row)
            taken.add(row["name"])
            if row["sector"]:
                sectors[row["sector"]] += 1

        target = kept + fills
        names = {r["name"] for r in target}
        held_names = set(in_sws.values())
        add = [r["isin"] for r in target if r["name"] not in held_names]
        remove = [h for h in stored["holdings"] if h["name"] not in names]
        return {"target": target, "dropped": dropped, "in_sws": list(in_sws),
                "imported_on": stored["imported_on"],
                "scored_on": max((r["scored_on"] for r in target if r["scored_on"]),
                                 default=None),
                "add": add, "remove": remove, "due": bool(add or remove or dropped)}

    @api.get("/sws/watchlist")
    def sws_watchlist() -> dict[str, Any]:
        """This week's best 30, what SWS holds since the last import, and the changes due."""
        return sws_watchlist_state()

    def listing_tickers(isins: list[str]) -> dict[str, tuple[str, ...]]:
        with engine.connect() as db:
            return {isin: tuple(t for t in (found or "").split(",") if t)
                    for isin, found in db.execute(
                        sa.select(instruments.c.isin, instruments.c.tickers)
                        .where(instruments.c.isin.in_(isins)))}

    def held_currency(holding: dict[str, Any], tickers: tuple[str, ...],
                      snapshot: dict[str, tuple[date, dict[str, Any]]]) -> str:
        """The currency of the listing SWS holds, so a sell removes that holding rather than
        another listing of the company: the one the file bought it in, else the US listing
        when the SWS export shows its symbol, else the usual rule."""
        if holding.get("currency"):
            return str(holding["currency"])
        sws = snapshot.get(holding["isin"])
        if sws and sws[1].get("symbol") in [t for t in tickers if "." not in t]:
            return "USD"
        return listing_currency(holding["isin"], tickers)

    @api.get("/sws/watchlist.csv")
    def sws_watchlist_csv() -> Response:
        """The changes as an SWS trade file: a 1-share sell per stock leaving, a 1-share buy per
        new one, at the last close in the listing's currency (SWS reads prices that way; the
        price only sets the dummy cost). US listings are priced in dollars, the rest in euros."""
        state = sws_watchlist_state()
        today = clock().date()
        names = {r["isin"]: r["name"] for r in state["target"]}
        tickers = listing_tickers([h["isin"] for h in state["remove"]] + state["add"])
        snapshot = sws_export.load(engine)
        rows = [(h["isin"], h["name"], "Sell",
                 held_currency(h, tickers.get(h["isin"], ()), snapshot))
                for h in state["remove"]] + \
            [(isin, names[isin], "Buy", listing_currency(isin, tickers.get(isin, ())))
             for isin in state["add"]]
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["ISIN", "Name", "Transaction type", "Date", "Shares", "Price",
                         "Currency"])
        for isin, name, side, currency in rows:
            if tickers.get(isin):
                market.remember(isin, tickers[isin])
            closes = market.daily_closes(isin, today - timedelta(days=10), today)
            price = closes[max(closes)] if closes else None
            rate = market.per_eur(currency) if price is not None else None
            if rate is None:
                currency = "EUR"
            elif price is not None:
                price *= rate
            writer.writerow([isin, name, side, today.strftime("%d/%m/%Y"), 1,
                             "" if price is None else f"{price:.2f}", currency])
        return Response(out.getvalue(), media_type="text/csv", headers={
            "Content-Disposition":
                f'attachment; filename="sws-watchlist-{today.isoformat()}.csv"'})

    @api.post("/sws/watchlist/imported")
    def sws_watchlist_imported() -> dict[str, Any]:
        """The user imported the file: SWS now holds this week's 30 (keeping the listing it
        already holds for a company that stayed), and the app's watchlist follows: stocks that
        failed leave it, new ones join."""
        state = sws_watchlist_state()
        stored = sws_stored()
        with engine.begin() as db:
            dropped = [r["isin"] for r in state["dropped"]]
            if dropped:
                db.execute(sa.delete(watchlist).where(watchlist.c.isin.in_(dropped)))
            for r in state["target"]:
                db.execute(insert(watchlist).values(isin=r["isin"]).on_conflict_do_nothing())
        names = {r["name"] for r in state["target"]}
        kept = [h for h in stored["holdings"] if h["name"] in names]
        tickers = listing_tickers(state["add"])
        added = [{"isin": r["isin"], "name": r["name"],
                  "currency": listing_currency(r["isin"], tickers.get(r["isin"], ()))}
                 for r in state["target"] if r["isin"] in state["add"]]
        sws_save({"holdings": kept + added, "imported_on": clock().date().isoformat(),
                  "skipped": stored.get("skipped", [])})
        return sws_watchlist_state()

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
    return api, jobs, scored
