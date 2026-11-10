"""Phase 4: the screener looks beyond holdings and watchlist, at every stock of €1B or more
tradable on Scalable's venues (gettex, Xetra). Each week the tradable list is refreshed; the
universe job then works through it in time-boxed batches: classify new ISINs once (stocks
only), check market caps monthly, score the €1B+ stocks weekly with the same 30-point score
and trend as the holdings."""

from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from investing_agent import universe as universe_rules
from investing_agent.market import Listing

from .conftest import FakeClock, FakeMarket, FakeVenues, scalable_csv, upload
from .test_scores import STRONG, WEAK_BALANCE

ASML, SMALL, FUND, ADOBE = "NL0010273215", "US0000000001", "IE00B4L5Y983", "US00724F1012"
ASML_ADR = "USN070592100"
SATURDAY = datetime(2025, 6, 7, 2, 0)


def rising(days: int = 260) -> dict[str, str]:
    start = date(2025, 6, 6) - timedelta(days=days - 1)
    return {(start + timedelta(days=i)).isoformat(): f"{100 + i * 0.5:.2f}" for i in range(days)}


def universe(market: FakeMarket, venues: FakeVenues) -> None:
    venues.isins = {ASML, SMALL, FUND, ADOBE}
    market.listings = {ASML: Listing("ASML Holding", True, ("ASML",)),
                       SMALL: Listing("Small Co", True, ("SMLL",)),
                       ADOBE: Listing("Adobe", True, ("ADBE",)),
                       FUND: Listing("iShares Core MSCI World", False, ())}
    market.caps = {ASML: D("250e9"), SMALL: D("0.4e9"), ADOBE: D("150e9")}
    market.companies = {ASML: replace(STRONG, name="ASML Holding"),
                        SMALL: replace(STRONG, name="Small Co"),
                        ADOBE: replace(WEAK_BALANCE, name="Adobe")}
    for isin in (ASML, SMALL, ADOBE):
        market.set_closes(isin, rising())


def run(client: TestClient, job: str) -> dict[str, int]:
    response = client.post(f"/jobs/{job}")
    assert response.status_code == 200
    result: dict[str, int] = response.json()
    return result


def test_the_screener_ranks_tradable_stocks_of_a_billion_or_more(
        client: TestClient, market: FakeMarket, venues: FakeVenues, clock: FakeClock) -> None:
    universe(market, venues)
    clock.now = SATURDAY

    assert run(client, "universe-list") == {"listed": 4, "new": 4, "delisted": 0}
    assert run(client, "universe") == {"classified": 4, "capped": 3, "scored": 2}

    rows = client.get("/screener").json()
    assert [(r["name"], r["total"], r["gate"], r["trend"]) for r in rows] == [
        ("ASML Holding", 28, "pass", "up"), ("Adobe", rows[1]["total"], "fail", "up")]
    assert rows[0]["market_cap"] == "250000000000"
    assert rows[0]["country"] == "NL"
    assert rows[0]["held"] is False and rows[0]["watched"] is False
    assert market.remembered[ASML] == ("ASML",)  # scoring reuses the tickers found once


def test_work_is_not_repeated_until_it_is_due(
        client: TestClient, market: FakeMarket, venues: FakeVenues, clock: FakeClock) -> None:
    universe(market, venues)
    clock.now = SATURDAY
    run(client, "universe-list")
    run(client, "universe")
    described = len(market.described)

    clock.now = SATURDAY + timedelta(days=3)
    assert run(client, "universe") == {"classified": 0, "capped": 0, "scored": 0}
    clock.now = SATURDAY + timedelta(days=7)
    assert run(client, "universe") == {"classified": 0, "capped": 0, "scored": 2}
    clock.now = SATURDAY + timedelta(days=30)
    assert run(client, "universe") == {"classified": 0, "capped": 3, "scored": 2}
    assert len(market.described) == described  # classified once


def test_stocks_no_longer_tradable_leave_the_screener(
        client: TestClient, market: FakeMarket, venues: FakeVenues, clock: FakeClock) -> None:
    universe(market, venues)
    clock.now = SATURDAY
    run(client, "universe-list")
    run(client, "universe")

    venues.isins = {ADOBE, SMALL, FUND}
    assert run(client, "universe-list") == {"listed": 3, "new": 0, "delisted": 1}
    venues.isins = None  # a failed download changes nothing
    assert run(client, "universe-list") == {"listed": 0, "new": 0, "delisted": 0}

    assert [r["name"] for r in client.get("/screener").json()] == ["Adobe"]


def test_holdings_and_watchlist_are_marked_and_filters_apply(
        client: TestClient, market: FakeMarket, venues: FakeVenues, clock: FakeClock) -> None:
    universe(market, venues)
    clock.now = SATURDAY
    run(client, "universe-list")
    run(client, "universe")
    upload(client, scalable_csv(
        f'2025-06-02;10:00:00;Executed;"R1";"Adobe";Security;Buy;{ADOBE};1;100,00;'
        '-100,00;0,00;0,00;EUR'))
    client.put(f"/watchlist/{ASML}")

    rows = {r["name"]: r for r in client.get("/screener").json()}
    assert rows["Adobe"]["held"] is True and rows["ASML Holding"]["watched"] is True
    assert [r["name"] for r in client.get("/screener", params={"gate": "pass"}).json()] == [
        "ASML Holding"]
    assert client.get("/screener", params={"min_total": 29}).json() == []


def test_the_best_unowned_stocks_are_suggested(
        client: TestClient, market: FakeMarket, venues: FakeVenues, clock: FakeClock) -> None:
    universe(market, venues)
    clock.now = SATURDAY
    run(client, "universe-list")
    run(client, "universe")
    clock.now = datetime(2025, 6, 7, 9, 0)

    candidates = client.get("/candidates").json()
    assert [(c["name"], c["total"]) for c in candidates] == [("ASML Holding", 28)]

    client.put(f"/watchlist/{ASML}")
    assert client.get("/candidates").json() == []


def test_a_company_listed_twice_takes_one_candidate_slot(
        client: TestClient, market: FakeMarket, venues: FakeVenues, clock: FakeClock) -> None:
    universe(market, venues)
    venues.isins = {ASML, SMALL, FUND, ADOBE, ASML_ADR}
    market.listings[ASML_ADR] = Listing("ASML Holding", True, ("ASMLY",))
    market.caps[ASML_ADR] = D("240e9")
    market.companies[ASML_ADR] = replace(STRONG, name="ASML Holding")
    market.set_closes(ASML_ADR, rising())
    clock.now = SATURDAY
    run(client, "universe-list")
    run(client, "universe")
    clock.now = datetime(2025, 6, 7, 9, 0)

    assert [c["isin"] for c in client.get("/candidates").json()] == [ASML]

    client.put(f"/watchlist/{ASML}")  # following one listing covers the company
    assert client.get("/candidates").json() == []


def test_a_data_outage_stops_the_batch_and_leaves_the_work_for_the_next(
        client: TestClient, market: FakeMarket, venues: FakeVenues, clock: FakeClock) -> None:
    """Yahoo rate-limits after thousands of requests: every lookup comes back empty. A long run
    of empty answers is an outage, not that many companies without data."""
    many = [f"NL{n:010d}" for n in range(universe_rules.GIVE_UP + 5)]
    venues.isins = set(many) | {SMALL}
    market.listings = {isin: Listing(isin, True, ("X",)) for isin in many}
    market.listings[SMALL] = Listing("Small Co", True, ("SMLL",))
    market.caps = {SMALL: D("2e9")}  # every other cap lookup fails
    clock.now = SATURDAY
    run(client, "universe-list")

    assert run(client, "universe") == {"classified": len(many) + 1, "capped": 0, "scored": 0}

    market.caps = {isin: D("2e9") for isin in many} | {SMALL: D("2e9")}
    assert run(client, "universe")["capped"] == len(many) + 1
    market.caps = {}
    scored = run(client, "universe")["scored"]
    assert scored == 0  # no fundamentals or prices for anyone: try again next batch
    market.companies = {isin: replace(STRONG, name=isin) for isin in many}
    for isin in many:
        market.set_closes(isin, rising())
    assert run(client, "universe")["scored"] == len(many) + 1  # Small Co really has no data
    small = client.get("/screener", params={"min_total": 0}).json()
    assert {r["name"]: r["gate"] for r in small}["Small Co"] == "not_enough_data"


def test_one_stock_that_fails_does_not_stop_the_others(
        client: TestClient, market: FakeMarket, venues: FakeVenues, clock: FakeClock,
        monkeypatch: pytest.MonkeyPatch) -> None:
    universe(market, venues)
    clock.now = SATURDAY
    run(client, "universe-list")
    closes = market.daily_closes

    def broken(isin: str, start: date, end: date) -> dict[date, D]:
        if isin == ASML:
            raise ArithmeticError("bad data from the source")
        return closes(isin, start, end)

    monkeypatch.setattr(market, "daily_closes", broken)
    assert run(client, "universe")["scored"] == 1
    assert [r["name"] for r in client.get("/screener").json()] == ["Adobe"]

    monkeypatch.setattr(market, "daily_closes", closes)
    assert run(client, "universe")["scored"] == 1  # the failed one is tried again


def test_the_sws_ideas_file_holds_the_weeks_changes_until_imported(
        client: TestClient, market: FakeMarket, venues: FakeVenues, clock: FakeClock) -> None:
    """The ideas list is mirrored as a portfolio in Simply Wall St. The app exports what
    changed since the last import (buys for new ideas, sells for those that dropped out) and
    reminds until the user confirms the import."""
    universe(market, venues)
    clock.now = SATURDAY
    run(client, "universe-list")
    run(client, "universe")
    clock.now = datetime(2025, 6, 7, 9, 0)

    state = client.get("/sws/ideas").json()
    assert [r["name"] for r in state["ideas"]] == ["ASML Holding"]
    assert state["due"] is True and state["add"] == [ASML] and state["remove"] == []
    lines = client.get("/sws/ideas.csv").text.splitlines()
    assert lines == ["ISIN,Name,Transaction type,Date,Shares,Price,Currency",
                     f"{ASML},ASML Holding,Buy,07/06/2025,1,229.50,EUR"]

    state = client.post("/sws/ideas/imported").json()
    assert state["due"] is False and state["in_sws"] == [ASML]
    assert state["imported_on"] == "2025-06-07"

    # A second listing of the same company changes nothing: SWS already holds the company
    venues.isins = {ASML, SMALL, FUND, ADOBE, ASML_ADR}
    market.listings[ASML_ADR] = Listing("ASML Holding", True, ("ASMLY",))
    market.caps[ASML_ADR] = D("260e9")
    market.companies[ASML_ADR] = replace(STRONG, name="ASML Holding")
    market.set_closes(ASML_ADR, rising())
    clock.now = SATURDAY + timedelta(days=7)
    run(client, "universe-list")
    run(client, "universe")
    clock.now = datetime(2025, 6, 7, 9, 0)
    assert client.get("/sws/ideas").json()["due"] is False

    client.put(f"/watchlist/{ASML}")  # now watched: no longer an idea, SWS must sell it
    state = client.get("/sws/ideas").json()
    assert state["due"] is True and state["add"] == []
    assert state["remove"] == [{"isin": ASML, "name": "ASML Holding"}]
    assert client.get("/sws/ideas.csv").text.splitlines()[1] == \
        f"{ASML},ASML Holding,Sell,07/06/2025,1,229.50,EUR"
