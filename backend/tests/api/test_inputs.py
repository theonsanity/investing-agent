"""Inputs for the 12 portfolio rules: thresholds, theme map, SWS numbers, ratings."""

from datetime import datetime
from decimal import Decimal

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from investing_agent.inputs import as_percent, load_thresholds, thresholds
from investing_agent.market import Listing
from investing_agent.store import position_tickers

from .conftest import FakeClock, FakeMarket, scalable_csv, upload

NVIDIA = "US67066G1040"
NVIDIA_CDR = "CA67080A1093"
MICRON = "US5951121038"
MICROSOFT = "US5949181045"
MYSTERY = "XS0000000001"
SEMIS_ETF = "IE000I8KRLL9"


def buy(ref: str, name: str, isin: str, shares: str = "10") -> str:
    return (f'2025-01-10;10:00:00;Executed;"{ref}";"{name}";Security;Buy;{isin};{shares};'
            f'100,00;-1.000,00;0,00;0,00;EUR')


def portfolio(client: TestClient) -> None:
    upload(client, scalable_csv(
        buy("R1", "NVIDIA", NVIDIA),
        buy("R2", "NVIDIA CDR", NVIDIA_CDR),
        buy("R3", "Micron Technology", MICRON),
        buy("R4", "Microsoft", MICROSOFT),
        buy("R5", "Mystery Holdings", MYSTERY),
        buy("R6", "iShares MSCI Global Semiconductors UCITS ETF USD (Acc)", SEMIS_ETF),
    ))


def test_rule_thresholds_load_with_the_spec_values() -> None:
    limits = thresholds()

    assert limits.single_name.warn_pct == 8
    assert limits.single_name.breach_pct == 10
    assert limits.tranche_fraction == Decimal("0.3333")
    assert [s.mult for s in limits.volatility_multipliers] == [1, Decimal("0.75"), Decimal("0.5")]
    assert limits.country_cap.exclude == ["US"]
    assert limits.buckets["CoreHold"].max_eur == 900


def test_thresholds_that_contradict_themselves_are_refused() -> None:
    from investing_agent.inputs import RULES_FILE
    text = RULES_FILE.read_text().replace("warn_pct: 8, breach_pct: 10", "warn_pct: 12, breach_pct: 10")

    with pytest.raises(ValueError, match="warn_pct must not exceed breach_pct"):
        load_thresholds(text)


@pytest.mark.parametrize(("given", "expected"), [
    ("33.5", "33.5"), ("0.335", "33.5"), ("-0.06", "-6"), ("-6", "-6"), ("1.5", "150"),
    ("1.6", "1.6"), ("0", "0"),
])
def test_sws_fractions_become_percentages(given: str, expected: str) -> None:
    assert as_percent(Decimal(given)) == Decimal(expected)


def test_seeding_maps_holdings_to_tickers_and_adds_the_theme_map(
        client: TestClient, market: FakeMarket) -> None:
    portfolio(client)  # a US ticker outside the seed's map needs a theme entered
    market.listings = {MICRON: Listing("Micron", True, ("MTE.DE", "MU")),
                       MICROSOFT: Listing("Microsoft", True, ("MSF.DE", "MSFTQ"))}

    result = client.post("/inputs/seed").json()

    assert result["matched"] == {NVIDIA: "NVDA", NVIDIA_CDR: "NVDA", MICRON: "MU",
                                 MICROSOFT: "MSFTQ", SEMIS_ETF: "SEMI-ETF"}
    assert result["needs_profile"] == [{"isin": MICROSOFT, "name": "Microsoft", "ticker": "MSFTQ"}]
    assert result["unmatched"] == [{"isin": MYSTERY, "name": "Mystery Holdings"}]
    # Seed ISINs and ETFs need no lookup.
    assert sorted(market.described) == sorted([MICRON, MICROSOFT, MYSTERY])

    inputs = client.get("/inputs").json()
    nvda = next(p for p in inputs["profiles"] if p["ticker"] == "NVDA")
    assert nvda == {"ticker": "NVDA", "theme": "ai_infra", "sub": "gpu", "country": "US",
                    "speculative": False, "scalable_tag": None}
    assert next(p for p in inputs["profiles"] if p["ticker"] == "CRWV")["speculative"] is True
    assert inputs["lookthrough"]["SEMI-ETF"] == {"ai_infra": "1"}
    assert inputs["lookthrough"]["AI-DATA-ETF"] == {"ai_infra": "0.5"}
    by_isin = {p["isin"]: p for p in inputs["positions"]}
    assert by_isin[NVIDIA_CDR]["ticker"] == "NVDA" and by_isin[NVIDIA_CDR]["mapped"] is True
    assert by_isin[MICROSOFT]["mapped"] is False
    assert by_isin[SEMIS_ETF]["etf"] is True
    assert by_isin[MYSTERY]["ticker"] is None


def test_seeding_again_keeps_what_was_entered_by_hand(
        client: TestClient, market: FakeMarket) -> None:
    portfolio(client)
    client.post("/inputs/seed")
    client.put(f"/inputs/tickers/{MYSTERY}", json={"ticker": "myst"})
    client.put("/inputs/profiles/NVDA", json={"theme": "AI_Infra", "sub": "gpu", "country": "us",
                                              "scalable_tag": "GrowthCompounder"})
    client.put("/inputs/lookthrough/SEMI-ETF", json={"weights": {"ai_infra": "0.9"}})
    market.described.clear()

    result = client.post("/inputs/seed").json()

    assert result["matched"] == {}
    assert sorted(market.described) == sorted([MICRON, MICROSOFT])  # only what is still unmapped
    inputs = client.get("/inputs").json()
    assert next(p for p in inputs["positions"] if p["isin"] == MYSTERY)["ticker"] == "MYST"
    assert next(p for p in inputs["profiles"] if p["ticker"] == "NVDA") == {
        "ticker": "NVDA", "theme": "ai_infra", "sub": "gpu", "country": "US",
        "speculative": False, "scalable_tag": "GrowthCompounder"}
    assert inputs["lookthrough"]["SEMI-ETF"] == {"ai_infra": "0.9"}


def test_sws_numbers_are_stored_per_pull_and_the_latest_is_shown(
        client: TestClient, clock: FakeClock) -> None:
    clock.now = datetime(2026, 10, 9, 12, 0)
    client.post("/inputs/sws", json={"pulled_on": "2026-08-01", "rows": [
        {"ticker": "cls", "discount_pct": "20", "growth_pct": "30"},
        {"ticker": "MSFT", "discount_pct": "-0.06", "growth_pct": "0.141",
         "weekly_vol_pct": "3.2", "health_score": 6, "profitable": True}]})
    response = client.post("/inputs/sws", json={"pulled_on": "2026-10-01", "rows": [
        {"ticker": "CLS", "discount_pct": "0.335", "growth_pct": "0.358", "weekly_vol_pct": "7.1"}]})
    assert response.json() == {"stored": 1}

    sws = client.get("/inputs").json()["sws"]

    assert sws == [
        {"ticker": "CLS", "pulled_on": "2026-10-01", "discount_pct": "33.5", "growth_pct": "35.8",
         "weekly_vol_pct": "7.1", "health_score": None, "future_score": None,
         "analyst_count": None, "profitable": None, "stale": False},
        {"ticker": "MSFT", "pulled_on": "2026-08-01", "discount_pct": "-6", "growth_pct": "14.1",
         "weekly_vol_pct": "3.2", "health_score": 6, "future_score": None,
         "analyst_count": None, "profitable": True, "stale": True},  # 69 days old
    ]


def test_sws_csv_with_semicolons_decimal_commas_and_apostrophe_negatives(
        client: TestClient) -> None:
    csv = ("ticker;discount_pct;growth_pct;weekly_vol_pct;health_score;future_score;"
           "analyst_count;profitable\n"
           "APP;54,1;19,5;9,8;4;6;25;yes\n"
           "MSFT;'-6;14,1;;;;;\n").encode()

    response = client.post("/inputs/sws/csv", params={"pulled_on": "2026-10-09"},
                           files={"file": ("sws.csv", csv, "text/csv")})

    assert response.json() == {"stored": 2}
    sws = {r["ticker"]: r for r in client.get("/inputs").json()["sws"]}
    assert sws["APP"]["discount_pct"] == "54.1" and sws["APP"]["analyst_count"] == 25
    assert sws["APP"]["profitable"] is True
    assert sws["MSFT"]["discount_pct"] == "-6" and sws["MSFT"]["weekly_vol_pct"] is None


def test_a_bad_sws_csv_line_is_reported(client: TestClient) -> None:
    csv = b"ticker,discount_pct,growth_pct,health_score\nAPP,54.1,19.5,9\n"

    response = client.post("/inputs/sws/csv", params={"pulled_on": "2026-10-09"},
                           files={"file": ("sws.csv", csv, "text/csv")})

    assert response.status_code == 400
    assert response.json()["detail"].startswith("line 2:")


def test_ratings_keep_their_history_and_show_the_latest(
        client: TestClient, clock: FakeClock) -> None:
    clock.now = datetime(2026, 9, 3, 12, 0)
    client.put("/inputs/ratings/nvo", json={"rating": "Buy", "updated": "2026-05-01"})
    client.put("/inputs/ratings/NVO", json={"rating": "Sell",
                                            "note": "Thesis reversed, negative fwd growth"})

    assert client.get("/inputs").json()["ratings"] == [
        {"ticker": "NVO", "rating": "Sell", "updated": "2026-09-03",
         "note": "Thesis reversed, negative fwd growth"}]
    assert client.put("/inputs/ratings/NVO", json={"rating": "Maybe"}).status_code == 422


@pytest.mark.parametrize(("path", "body"), [
    ("/inputs/profiles/X", {"theme": "a", "sub": "b", "country": "USA"}),
    ("/inputs/profiles/X", {"theme": "a", "sub": "b", "country": "US", "scalable_tag": "Moon"}),
    ("/inputs/lookthrough/X", {"weights": {"a": "0.7", "b": "0.6"}}),
    ("/inputs/lookthrough/X", {"weights": {"a": "-0.1"}}),
    ("/inputs/tickers/X", {"ticker": "  "}),
])
def test_invalid_inputs_are_refused(client: TestClient, path: str, body: object) -> None:
    assert client.put(path, json=body).status_code == 422


@pytest.mark.parametrize(("isin", "name", "ticker"), [
    ("IE000I8KRLL9", "iShares MSCI Global Semiconductors (Acc)ETF", "SEMI-ETF"),
    ("IE00B3WJKG14", "iShares S&P 500 Information Technology Sector (Acc)ETF", "SP500-IT-ETF"),
    ("IE00B3YLTY66", "State Street SPDR MSCI All Country World Investable Market (Acc)ETF",
     "ACWI-ETF"),
    ("IE00B5BMR087", "iShares Core S&P 500 (Acc)ETF", "SP500-ETF"),
    ("IE00BGBN6P67", "Invesco CoinShares Global Blockchain (Acc)ETF", "BLOCKCHAIN-ETF"),
    ("IE00BGV5VN51", "Xtrackers Artificial Intelligence & Big Data (Acc)ETF", "AI-DATA-ETF"),
    ("DE0007030009", "Rheinmetall", "RHM"),
    ("KYG982AW1003", "Xpeng A", "XPEV"),
    ("FR0013341781", "2CRSI", "AL2SI"),
])
def test_the_seed_knows_holdings_as_scalable_names_them(isin: str, name: str, ticker: str) -> None:
    from investing_agent.inputs import SEED_FILE, load_seed, match_ticker
    from investing_agent.scalable import Holding, asset_class

    holding = Holding(isin, name, Decimal(1), asset_class(isin, name))

    assert match_ticker(holding, load_seed(SEED_FILE.read_text()), None) == (ticker, True)


def test_an_isin_saved_as_a_ticker_is_repaired_by_matching(
        client: TestClient, market: FakeMarket, engine: sa.Engine) -> None:
    portfolio(client)
    market.listings = {MICRON: Listing("Micron", True, ("MTE.DE", "MU")),
                       MICROSOFT: Listing("Microsoft", True, ("MSF.DE", "MSFT"))}
    client.post("/inputs/seed")
    client.put(f"/inputs/tickers/{MYSTERY}", json={"ticker": "MYST"})
    # What the earlier version let through: ISINs typed into the ticker field.
    with engine.begin() as db:
        for isin in (NVIDIA, MICROSOFT):
            db.execute(sa.update(position_tickers).where(position_tickers.c.isin == isin)
                       .values(ticker=isin))

    result = client.post("/inputs/seed").json()

    assert result["matched"] == {NVIDIA: "NVDA", MICROSOFT: "MSFT"}
    tickers = {p["isin"]: p["ticker"] for p in client.get("/inputs").json()["positions"]}
    assert (tickers[NVIDIA], tickers[MICROSOFT], tickers[MYSTERY]) == ("NVDA", "MSFT", "MYST")


def test_a_cleared_ticker_is_looked_up_again(client: TestClient, market: FakeMarket) -> None:
    portfolio(client)
    market.listings = {MICRON: Listing("Micron", True, ("MTE.DE", "MU"))}
    client.post("/inputs/seed")
    client.put(f"/inputs/tickers/{MICRON}", json={"ticker": "WRONG"})

    assert client.delete(f"/inputs/tickers/{MICRON}").status_code == 200
    assert client.post("/inputs/seed").json()["matched"] == {MICRON: "MU"}


def test_tickers_that_look_like_isins_are_refused(client: TestClient) -> None:
    response = client.put(f"/inputs/tickers/{NVIDIA}", json={"ticker": NVIDIA})

    assert response.status_code == 422
    assert "that is an ISIN, not a ticker" in response.text
