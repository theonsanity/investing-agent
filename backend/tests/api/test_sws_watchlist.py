"""The watchlist mirrored as 3️⃣ Watchlist in Simply Wall St: each week the best 30. Watched
stocks stay while they qualify (quality gate passed, 21 of 30 or more, trend not down), those
that fail leave, and empty slots fill from the whole market by rank (score plus a valuation
bonus), at most a few per sector. The app exports the changes as a trade file and changes its
own watchlist only when the user presses Done."""

from dataclasses import replace
from datetime import datetime
from decimal import Decimal as D

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.dialects.postgresql import insert

from investing_agent import universe as universe_rules
from investing_agent.market import Fundamentals, Listing
from investing_agent.store import instruments, watchlist

from .conftest import FakeClock, FakeMarket, FakeVenues
from .test_scores import STRONG, WEAK_BALANCE
from .test_sws_export import export, row
from .test_universe import SATURDAY, rising, run

W1, W2, W3 = "US0000000W11", "US0000000W22", "NL0000000W33"
I1, I2, I3, I4 = "US0000000I11", "US0000000I22", "US0000000I33", "US0000000I44"
I5 = "NL0000000I55"
MORNING = datetime(2025, 6, 7, 9, 0)


def stock(market: FakeMarket, venues: FakeVenues, isin: str, name: str,
          company: Fundamentals = STRONG, sector: str = "Technology") -> None:
    assert venues.isins is not None
    venues.isins.add(isin)
    tickers = (name[:4].upper() + ".DE",) if isin[:2] != "US" else (name[:4].upper(),)
    market.listings[isin] = Listing(name, True, tickers)
    market.caps[isin] = D("50e9")
    market.companies[isin] = replace(company, name=name, sector=sector)
    market.set_closes(isin, rising())


def score_week(client: TestClient, clock: FakeClock) -> None:
    clock.now = SATURDAY
    run(client, "universe-list")
    run(client, "universe")
    clock.now = MORNING


def already_watched(engine: sa.Engine, *isins: str) -> None:
    """The watchlist as it stood before the app tracked SWS (copied into SWS by hand)."""
    with engine.begin() as db:
        for isin in isins:
            db.execute(insert(watchlist).values(isin=isin))


def watched(client: TestClient) -> set[str]:
    return set(client.get("/watchlist").json())


def test_the_first_look_starts_from_the_watchlist_already_in_sws(
        client: TestClient, engine: sa.Engine, market: FakeMarket, venues: FakeVenues,
        clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(universe_rules, "SWS_WATCHLIST", 2)
    for isin, name in ((W1, "Alpha"), (W2, "Beta"), (I1, "Idea One")):
        stock(market, venues, isin, name)
    score_week(client, clock)
    already_watched(engine, W1, W2)

    state = client.get("/sws/watchlist").json()

    assert [(r["name"], r["status"]) for r in state["target"]] == [("Alpha", "keep"),
                                                                   ("Beta", "keep")]
    assert state["in_sws"] == [W1, W2]
    assert state["due"] is False and state["add"] == [] and state["remove"] == []


def test_qualifying_stocks_stay_failing_ones_leave_and_the_best_ranked_fill_in(
        client: TestClient, engine: sa.Engine, market: FakeMarket, venues: FakeVenues,
        clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(universe_rules, "SWS_WATCHLIST", 3)
    stock(market, venues, W1, "Alpha")
    stock(market, venues, W2, "Beta")
    stock(market, venues, W3, "Gamma", WEAK_BALANCE)  # fails the quality gate
    stock(market, venues, I1, "Idea One")  # 17.6% below the analysts' target: +1
    stock(market, venues, I2, "Idea Two", replace(STRONG, target_price=D("100")))  # 30%: +2
    score_week(client, clock)
    already_watched(engine, W1, W2, W3)
    market.fx["USD"] = D("1.1")

    state = client.get("/sws/watchlist").json()

    assert [(r["name"], r["status"]) for r in state["target"]] == [
        ("Alpha", "keep"), ("Beta", "keep"), ("Idea Two", "new")]
    assert state["target"][2]["rank"] == state["target"][2]["total"] + 2
    assert state["target"][2]["rank_source"] == "analysts"
    assert [(r["name"], r["reason"]) for r in state["dropped"]] == [
        ("Gamma", "failed the quality gate")]
    assert state["add"] == [I2] and state["remove"] == [{"isin": W3, "name": "Gamma"}]
    assert state["due"] is True

    lines = client.get("/sws/watchlist.csv").text.splitlines()
    assert lines == ["ISIN,Name,Transaction type,Date,Shares,Price,Currency",
                     f"{W3},Gamma,Sell,07/06/2025,1,229.50,EUR",  # Xetra listing, euros
                     f"{I2},Idea Two,Buy,07/06/2025,1,252.45,USD"]  # US listing, dollars
    assert watched(client) == {W1, W2, W3}  # nothing changes before Done

    done = client.post("/sws/watchlist/imported").json()

    assert watched(client) == {W1, W2, I2}
    assert done["due"] is False and done["imported_on"] == "2025-06-07"
    assert set(done["in_sws"]) == {W1, W2, I2}


def test_a_sector_fills_only_a_few_slots(
        client: TestClient, market: FakeMarket, venues: FakeVenues, clock: FakeClock,
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(universe_rules, "SWS_WATCHLIST", 5)
    monkeypatch.setattr(universe_rules, "SWS_SECTOR_MAX", 2)
    for isin, name in ((I1, "Tech One"), (I2, "Tech Two"), (I3, "Tech Three")):
        stock(market, venues, isin, name)
    stock(market, venues, I4, "Health One", sector="Healthcare")
    score_week(client, clock)

    target = client.get("/sws/watchlist").json()["target"]

    assert sorted(r["sector"] for r in target) == ["Healthcare", "Technology", "Technology"]


def test_a_stock_unwatched_by_hand_leaves_sws_and_is_not_refilled(
        client: TestClient, engine: sa.Engine, market: FakeMarket, venues: FakeVenues,
        clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(universe_rules, "SWS_WATCHLIST", 2)
    stock(market, venues, W1, "Alpha")
    stock(market, venues, W2, "Beta")
    stock(market, venues, I1, "Idea One")
    score_week(client, clock)
    already_watched(engine, W1, W2)

    client.delete(f"/watchlist/{W2}")
    state = client.get("/sws/watchlist").json()

    assert [r["name"] for r in state["target"]] == ["Alpha", "Idea One"]
    assert state["remove"] == [{"isin": W2, "name": "Beta"}] and state["add"] == [I1]

    client.post("/sws/watchlist/imported")
    assert watched(client) == {W1, I1}
    assert client.get("/sws/watchlist").json()["due"] is False


def test_a_watched_stock_that_turns_down_is_dropped_next_week(
        client: TestClient, engine: sa.Engine, market: FakeMarket, venues: FakeVenues,
        clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(universe_rules, "SWS_WATCHLIST", 2)
    stock(market, venues, W1, "Alpha")
    stock(market, venues, W2, "Beta")
    score_week(client, clock)
    already_watched(engine, W1, W2)
    assert client.get("/sws/watchlist").json()["due"] is False

    falling = {d: f"{300 - i * 0.8:.2f}" for i, d in enumerate(sorted(rising()))}
    market.set_closes(W2, falling)
    clock.now = SATURDAY.replace(day=14)
    run(client, "universe")
    clock.now = MORNING.replace(day=14)

    state = client.get("/sws/watchlist").json()
    assert [(r["name"], r["reason"]) for r in state["dropped"]] == [("Beta", "trend turned down")]
    assert state["remove"] == [{"isin": W2, "name": "Beta"}]


def test_a_sell_names_the_listing_sws_holds_as_shown_by_its_export(
        client: TestClient, engine: sa.Engine, market: FakeMarket, venues: FakeVenues,
        clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Dutch company copied into SWS by hand from its NYSE listing: by its ISIN alone the
    file would sell the German listing in euros, which leaves the NYSE holding in SWS."""
    monkeypatch.setattr(universe_rules, "SWS_WATCHLIST", 1)
    stock(market, venues, W1, "Alpha")
    stock(market, venues, W3, "Gamma", WEAK_BALANCE)
    market.listings[W3] = Listing("Gamma", True, ("GAMM.DE", "GAMM"))
    score_week(client, clock)
    already_watched(engine, W1, W3)
    market.fx["USD"] = D("1.1")
    client.post("/inputs/sws/export", params={"pulled_on": "2025-06-06"},
                files=[("files", ("sws.csv", export(row("ALPH", "Alpha"), row("GAMM", "Gamma"))))])

    lines = client.get("/sws/watchlist.csv").text.splitlines()

    assert lines[1:] == [f"{W3},Gamma,Sell,07/06/2025,1,252.45,USD"]


def test_a_stock_the_file_bought_is_sold_from_the_same_listing(
        client: TestClient, engine: sa.Engine, market: FakeMarket, venues: FakeVenues,
        clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(universe_rules, "SWS_WATCHLIST", 1)
    stock(market, venues, I5, "Idea Five")
    market.listings[I5] = Listing("Idea Five", True, ("IDEA",))  # only in the US: dollars
    score_week(client, clock)
    market.fx["USD"] = D("1.1")
    assert client.get("/sws/watchlist.csv").text.splitlines()[1:] == [
        f"{I5},Idea Five,Buy,07/06/2025,1,252.45,USD"]
    client.post("/sws/watchlist/imported")

    with engine.begin() as db:  # a German listing turns up later: euros by the ISIN rule
        db.execute(sa.update(instruments).where(instruments.c.isin == I5)
                   .values(tickers="IDEA.DE,IDEA"))
    client.delete(f"/watchlist/{I5}")

    lines = client.get("/sws/watchlist.csv").text.splitlines()

    assert lines[1:] == [f"{I5},Idea Five,Sell,07/06/2025,1,252.45,USD"]
