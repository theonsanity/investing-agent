"""Layer 1 and 2: the fundamentals score (5 axes x 6 checks) with its gate, and the trend.

The strong company below is worked by hand to pass every check whose data exists:
revenue 100 → 150 (3y CAGR 14.5%), EPS 2.0 → 3.5 (20.5%), operating margin 25% → 30%,
ROE 35/160 = 21.9%, ROIC 35/185 = 18.9%, net cash, interest cover 45, debt 40 → 25,
P/E 20 vs 4y average 23.25, P/FCF 20 x 35/32 = 21.9, payout 9/35 = 26%,
dividends per share rising every year since 2020.
The two sector comparisons stay unknown without at least three peers.
"""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D

from fastapi.testclient import TestClient

from investing_agent.market import Fundamentals

from .conftest import FakeMarket, scalable_csv, upload

APPLE, MSFT = "US0378331005", "US5949181045"


def series(*values: str | None) -> list[D | None]:
    return [None if v is None else D(v) for v in values]


STRONG = Fundamentals(
    name="Strong Co", sector="Technology", years=[2022, 2023, 2024, 2025],
    annual={
        "revenue": series("100", "115", "132", "150"),
        "eps": series("2.0", "2.4", "2.9", "3.5"),
        "net_income": series("20", "24", "29", "35"),
        "operating_income": series("25", "30", "37", "45"),
        "ebitda": series("30", "36", "44", "53"),
        "interest_expense": series("1", "1", "1", "1"),
        "total_debt": series("40", "35", "30", "25"),
        "cash": series("30", "35", "40", "50"),
        "current_assets": series("80", "85", "90", "95"),
        "current_liabilities": series("40", "40", "40", "40"),
        "equity": series("100", "120", "140", "160"),
        "invested_capital": series("150", "160", "170", "185"),
        "shares": series("10", "10", "10", "10"),
        "free_cash_flow": series("18", "22", "27", "32"),
        "operating_cash_flow": series("25", "30", "36", "42"),
        "dividends_paid": series("6", "7", "8", "9"),
    },
    price=D("70"), pe=D("20"), pe_history=series("25", "24", "22", "22"), peg=D("1.0"),
    ev_ebitda=D("12"), target_price=D("85"), revenue_growth_next=D("0.12"),
    eps_growth_next=D("0.15"), dividend_yield=D("0.02"),
    dividends_per_share={2020: D("0.5"), 2021: D("0.55"), 2022: D("0.6"), 2023: D("0.7"),
                         2024: D("0.8"), 2025: D("0.9")},
)
WEAK_BALANCE = replace(STRONG, annual={
    **STRONG.annual,
    "total_debt": series("400", "400", "400", "400"),
    "interest_expense": series("20", "20", "20", "20"),
    "current_liabilities": series("120", "120", "120", "120"),
})


def hold(client: TestClient, market: FakeMarket, isin: str, company: Fundamentals | None,
         closes: dict[str, str] | None = None) -> None:
    market.set_closes(isin, closes or {"2025-06-02": "70"})
    if company:
        market.companies[isin] = company
    upload(client, scalable_csv(
        f'2025-06-02;10:00:00;Executed;"R-{isin}";"{company.name if company else isin}";'
        f'Security;Buy;{isin};1;70,00;-70,00;0,00;0,00;EUR'))


def scores(client: TestClient) -> dict[str, dict[str, object]]:
    rows = client.get("/scores", params={"as_of": "2025-06-03"}).json()
    return {row["isin"]: row for row in rows}


def test_a_strong_company_scores_on_every_check_it_has_data_for(
        client: TestClient, market: FakeMarket) -> None:
    hold(client, market, APPLE, STRONG)

    row = scores(client)[APPLE]

    assert row["axes"] == {"value": 5, "growth": 5, "past": 6, "health": 6, "dividends": 6}
    assert (row["total"], row["known"], row["gate"]) == (28, 28, "pass")


def test_weak_financial_health_fails_the_gate_whatever_the_total(
        client: TestClient, market: FakeMarket) -> None:
    # Net debt 350 / EBITDA 53, current ratio 0.79, interest cover 2.25, debt not falling,
    # cash flow covers 10.5% of debt: only "no dilution" passes → health 1 of 6.
    hold(client, market, APPLE, WEAK_BALANCE)

    row = scores(client)[APPLE]

    assert row["axes"]["health"] == 1  # type: ignore[index]
    assert row["total"] >= 12  # type: ignore[operator]
    assert row["gate"] == "fail"


def test_without_fundamentals_the_gate_says_not_enough_data(
        client: TestClient, market: FakeMarket) -> None:
    hold(client, market, APPLE, None)

    assert scores(client)[APPLE]["gate"] == "not_enough_data"


def daily(start: str, prices: list[float]) -> dict[str, str]:
    first = date.fromisoformat(start)
    return {(first + timedelta(days=i)).isoformat(): f"{p:.2f}" for i, p in enumerate(prices)}


def test_trend_follows_the_50_and_200_day_averages(
        client: TestClient, market: FakeMarket) -> None:
    rising = daily("2024-09-01", [50 + i * 0.1 for i in range(276)])  # ends 2025-06-03
    falling = daily("2024-09-01", [100 - i * 0.1 for i in range(276)])
    hold(client, market, APPLE, STRONG, rising)
    hold(client, market, MSFT, replace(STRONG, name="Falling Co"), falling)

    rows = scores(client)

    assert rows[APPLE]["trend"] == "up"
    assert rows[MSFT]["trend"] == "down"
    assert rows[MSFT]["flags"] == ["strong_but_falling"]
    assert rows[APPLE]["flags"] == []


def test_sector_comparisons_need_three_peers(client: TestClient, market: FakeMarket) -> None:
    # Three peers at P/E 30 with 3y revenue CAGR 0%: Strong Co (P/E 20, CAGR 14.5%) beats both.
    hold(client, market, APPLE, STRONG)
    flat = series("100", "100", "100", "100")
    for i, isin in enumerate(["US0000000011", "US0000000012", "US0000000013"]):
        hold(client, market, isin, replace(STRONG, name=f"Peer {i}", pe=D("30"),
                                           annual={**STRONG.annual, "revenue": flat}))

    row = scores(client)[APPLE]

    assert row["axes"]["value"] == 6  # type: ignore[index]
    assert row["axes"]["growth"] == 6  # type: ignore[index]


def test_a_watchlist_stock_is_scored_and_analyzed_without_holding_it(
        client: TestClient, market: FakeMarket) -> None:
    market.companies[MSFT] = replace(STRONG, name="Microsoft")
    market.set_closes(MSFT, {"2025-06-02": "70"})
    assert client.put(f"/watchlist/{MSFT}").status_code == 200

    assert scores(client)[MSFT]["name"] == "Microsoft"
    report = client.get(f"/analyze/{MSFT}", params={"as_of": "2025-06-03"}).json()
    checks = {c["label"]: c for c in report["checks"]}
    assert checks["Interest cover above 5x"] == {
        "axis": "health", "label": "Interest cover above 5x", "passed": True, "detail": "45.0x"}
    assert checks["P/E below its sector median"]["passed"] is None

    assert client.delete(f"/watchlist/{MSFT}").status_code == 200
    assert MSFT not in scores(client)


def test_every_scored_stock_carries_a_signal(client: TestClient, market: FakeMarket) -> None:
    hold(client, market, APPLE, STRONG)  # 70 against a target of 85: 17.6% below, 28 of 30
    row = scores(client)[APPLE]
    assert row["signal"] in ("buy", "strong_buy")
    assert row["discount_pct"] == "17.6"
    assert "score" in " ".join(row["signal_reasons"])  # type: ignore[arg-type]
