"""Simply Wall St portfolio exports: per-company numbers matched to holdings and the watchlist
by name, kept per ISIN, and turned into the SWS numbers the rules use. Share counts are ignored."""

from decimal import Decimal

import sqlalchemy as sa
from fastapi.testclient import TestClient

from investing_agent import sws_export
from investing_agent.market import Listing
from investing_agent.store import instruments

from .conftest import FakeMarket
from .test_inputs import MICRON, MICROSOFT, MYSTERY, NVIDIA, NVIDIA_CDR, portfolio

ADOBE = "US00724F1012"
HEADER = ("Symbol,Company,Shares,Weight %,Average Price,Market Value,Cost Basis,1D Return %,"
          "1D Return,7D Return %,7D Return,3M Return %,3M Return,1Y Return %,1Y Return,"
          "YTD Return %,YTD Return,Total Return %,Total Return,IRR %,Last Price,Fair Value,"
          "Discount %,P/E Ratio,P/S Ratio,P/B Ratio,Fwd P/E,Fwd P/S,Div. Yield %,"
          "Payout Ratio %,Div. Growth %,Future Div Yield %,Est. Ann. Income,Future E. Growth %,"
          "Est. R. Growth %,EPS Growth %,Future ROE %,ROA %,ROE %,ROCE %,Net Margin %,"
          "Past E. Growth %,Debt to Equity %,Value Score,Future Score,Past Score,Health Score,"
          "Dividend Score,Ex-Dividend,Div. Pay Date")


def row(symbol: str, company: str, *, price: str = "100", fair: str = "", discount: str = "",
        pe: str = "20", growth: str = "0.1", margin: str = "0.2",
        snowflake: tuple[int, ...] = (3, 3, 3, 3, 3), ex_div: str = "") -> str:
    cells = {"Symbol": symbol, "Company": company, "Shares": "7", "Last Price": price,
             "Fair Value": fair, "Discount %": discount, "P/E Ratio": pe,
             "Future E. Growth %": growth, "Net Margin %": margin, "Ex-Dividend": ex_div}
    names = ("Value", "Future", "Past", "Health", "Dividend")
    cells |= {f"{n} Score": str(s) for n, s in zip(names, snowflake, strict=True)}
    return ",".join(cells.get(column, "") for column in HEADER.split(","))


def export(*rows: str) -> bytes:
    return "\n".join([HEADER, *rows]).encode()


def test_names_match_across_listings_abbreviations_and_initials() -> None:
    rows = sws_export.parse(export(
        row("AOS", "A. O. Smith"), row("HRB", "H&R Block"), row("M12", "M1 Kliniken"),
        row("TSFA", "Taiwan Semiconductor Manufacturing"), row("HY9H", "SK hynix"),
        row("E7S", "Constellation Energy"), row("SPYI", "SSGA SPDR ETF", pe="",
                                                 snowflake=(0, 0, 0, 0, 0))))
    names = {"A": ["A. O. Smith Corporation"], "B": ["H&R Block, Inc."],
             "C": ["M1 Kliniken AG"], "D": ["Taiwan Semiconductor Manufact. ADR"],
             "E": ["SK Hynix GDR"], "F": ["Constellation Brands, Inc."]}

    matched, unmatched = sws_export.match(rows, names)

    assert {k: v.symbol for k, v in matched.items()} == {
        "A": "AOS", "B": "HRB", "C": "M12", "D": "TSFA", "E": "HY9H"}
    assert [r.symbol for r in unmatched] == ["E7S"]  # a different Constellation; the ETF skipped


def test_an_export_fills_the_sws_numbers_and_a_second_opinion(
        client: TestClient, market: FakeMarket, engine: sa.Engine) -> None:
    portfolio(client)
    market.listings = {MICRON: Listing("Micron", True, ("MTE.DE", "MU")),
                       MICROSOFT: Listing("Microsoft", True, ("MSF.DE", "MSFTQ"))}
    client.post("/inputs/seed")
    with engine.begin() as db:
        db.execute(sa.insert(instruments).values(isin=ADOBE, listed=True, stock=True,
                                                 name="Adobe Inc."))
    client.put(f"/watchlist/{ADOBE}")

    first = export(
        row("NVD", "NVIDIA", fair="290", discount="0.452", growth="0.27",
            snowflake=(5, 6, 5, 6, 0)),
        row("NVDG", "NVIDIA", fair="45", discount="0.429"),
        row("SPYI", "SPDR MSCI ACWI IMI", pe="", snowflake=(0, 0, 0, 0, 0)))
    second = export(
        row("MSF", "Microsoft", fair="568", discount="0.143", margin="0.41",
            ex_div="2026-11-19"),
        row("ADBE", "Adobe", fair="268", discount="0.115", snowflake=(5, 2, 3, 4, 0)),
        row("5JL0", "Bambuser", fair="", discount=""))
    files = [("files", ("a.csv", first)), ("files", ("b.csv", second))]
    result = client.post("/inputs/sws/export", files=files,
                         params={"pulled_on": "2026-11-10"}).json()

    assert result == {"matched": 4, "rules_numbers": 2, "funds_skipped": 1,
                      "unmatched": ["Bambuser (5JL0)"], "missing": sorted([MICRON, MYSTERY])}
    sws = {s["ticker"]: s for s in client.get("/inputs").json()["sws"]}
    assert Decimal(sws["NVDA"]["discount_pct"]) == Decimal("45.2")
    assert Decimal(sws["NVDA"]["growth_pct"]) == Decimal("27")
    assert sws["NVDA"]["health_score"] == 6 and sws["MSFTQ"]["profitable"] is True
    assert client.get("/inputs").json()["sws_export"]["companies"] == 4

    adobe = next(r for r in client.get("/scores").json() if r["isin"] == ADOBE)
    assert adobe["sws"]["total"] == 14 and adobe["sws"]["discount_pct"] == "11.5"
    assert (adobe["rank_bonus"], adobe["rank_source"]) == (1, "SWS")
    assert adobe["rank"] == adobe["total"] + 1

    review = {p["ticker"]: p for p in client.get("/review").json()["positions"]}
    assert review["NVDA"]["sws"]["discount_pct"] == "45.2"
    assert review["MSFTQ"]["sws"]["ex_dividend"] == "2026-11-19"


def test_a_file_that_is_not_an_sws_export_is_refused(client: TestClient) -> None:
    response = client.post("/inputs/sws/export",
                           files=[("files", ("x.csv", b"ticker,discount_pct\nNVDA,10"))])
    assert response.status_code == 400
    assert "not a Simply Wall St portfolio export" in response.json()["detail"]
