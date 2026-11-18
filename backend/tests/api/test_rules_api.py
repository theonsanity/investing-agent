"""The rules through the API: review, trade check, live alerts and the evening run."""

from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy import event

from investing_agent.live import ALERTS, SNAPSHOT, MemoryBlobs

from .conftest import FakeClock, FakeMarket, Outbox, scalable_csv, upload

NVIDIA, MICRON, WORLD = "US67066G1040", "US5951121038", "IE00B4L5Y983"


def buy(ref: str, day: str, name: str, isin: str, shares: str, price: str) -> str:
    return (f'{day};10:00:00;Executed;"{ref}";"{name}";Security;Buy;{isin};{shares};{price};'
            f'0,00;0,00;0,00;EUR')


@pytest.fixture
def portfolio(client: TestClient, market: FakeMarket, clock: FakeClock) -> TestClient:
    """NVIDIA €900 (9%), Micron €1,100 (11%), an MSCI World ETF €8,000."""
    clock.now = datetime(2026, 10, 9, 22, 30)
    market.set_closes(NVIDIA, {"2026-01-05": "100", "2026-10-09": "90"})
    market.set_closes(MICRON, {"2026-01-05": "100", "2026-10-09": "110"})
    market.set_closes(WORLD, {"2026-01-05": "100", "2026-10-09": "100"})
    upload(client, scalable_csv(
        buy("R1", "2026-01-05", "NVIDIA", NVIDIA, "10", "100,00"),
        buy("R2", "2026-01-05", "Micron Technology", MICRON, "10", "100,00"),
        buy("R3", "2026-01-05", "iShares Core MSCI World UCITS ETF", WORLD, "80", "100,00")))
    for isin, ticker in ((NVIDIA, "NVDA"), (MICRON, "MU"), (WORLD, "WORLD")):
        client.put(f"/inputs/tickers/{isin}", json={"ticker": ticker})
    client.put("/inputs/profiles/NVDA", json={"theme": "ai_infra", "sub": "gpu", "country": "US"})
    client.put("/inputs/profiles/MU", json={"theme": "ai_infra", "sub": "memory", "country": "US"})
    return client


def findings(review: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {f"{f['rule']}:{f['subject']}": f for f in review["findings"]}


def test_review_lists_breaches_first_with_their_numbers(portfolio: TestClient) -> None:
    review = portfolio.get("/review").json()
    found = findings(review)

    assert review["total"] == "10000.00"
    assert review["findings"][0]["status"] == "BREACH"
    assert found["R2:MU"] | {"message": "", "options": []} == {
        "rule": "R2", "name": "Single-name cap", "status": "BREACH", "subject": "MU",
        "message": "", "measured": "11.0", "threshold": "10.0", "unit": "%", "new": True,
        "options": []}
    assert "trim €300" in found["R2:MU"]["message"]
    assert found["R2:MU"]["options"][0] == "Trim MU by about €300 (≈ 3 shares) to get back to 8%"
    assert found["R2:NVDA"]["status"] == "WARN"
    nvda = next(p for p in review["positions"] if p["ticker"] == "NVDA")
    assert (nvda["value"], nvda["cost"], nvda["return_pct"], nvda["status"]) == (
        "900.00", "1000.00", "-10.0", "WARN")
    assert review["themes"][0] == {"name": "ai_infra", "pct": "20.0"}
    assert review["footer"].endswith("not financial advice.")


def test_check_a_buy_and_a_sell(portfolio: TestClient, clock: FakeClock) -> None:
    blocked = portfolio.post("/check", json={"side": "buy", "ticker": "mu", "amount": "100"}).json()
    assert blocked["verdict"] == "BLOCK"
    # R2 over 10%; R11 because MU has no SWS numbers to size it by.
    assert [(f["rule"], f["status"]) for f in blocked["fired"]] == [("R2", "BREACH"),
                                                                    ("R11", "WARN")]

    clock.now = datetime(2026, 10, 9, 23, 0)
    sale = portfolio.post("/check", json={"side": "sell", "ticker": "MU", "shares": "2"}).json()
    assert sale["verdict"] == "PASS"
    assert sale["position_value"] == "880.00" and sale["weight"] == "9.0"
    # 2 shares bought at 100, sold at 110: €20 gain, inside the €1,000 allowance.
    assert sale["sale"] == {"proceeds": "220.00", "gain": "20.00", "tax_due": "0.00",
                            "net_proceeds": "220.00"}

    bad = portfolio.post("/check", json={"side": "sell", "ticker": "MU"})
    assert bad.status_code == 422
    assert portfolio.post("/check", json={"side": "sell", "ticker": "AAPL",
                                          "shares": "1"}).status_code == 422


@pytest.fixture
def statements(engine: sa.Engine) -> Iterator[list[str]]:
    seen: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *_: Any) -> None:
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    yield seen
    event.remove(engine, "before_cursor_execute", record)


def test_live_check_alerts_once_and_never_touches_the_database(
        portfolio: TestClient, market: FakeMarket, outbox: Outbox, blobs: MemoryBlobs,
        clock: FakeClock, statements: list[str]) -> None:
    portfolio.post("/jobs/evening-check")
    # MU over 10%; NVDA over 8%, and no SWS numbers for either (R1 data missing).
    assert outbox.sent[-1].subject == "Portfolio rules: 🔴 1 breach, 🟡 2 warnings"
    outbox.sent.clear()

    clock.now = datetime(2026, 10, 12, 15, 40)
    market.live = {NVIDIA: Decimal(130), MICRON: Decimal(110), WORLD: Decimal(100)}
    statements.clear()
    result = portfolio.post("/jobs/live-check").json()

    assert statements == []
    # 1,300 of 10,400 = 12.5%: R2 goes from WARN to BREACH, and the gpu sub-theme past 12%.
    assert result["alerted"] == ["R2:NVDA", "R6:gpu"]
    assert outbox.sent[0].subject == "Portfolio rules: 🔴 1 breach, 🟡 1 warning"
    assert "NVDA is 12.5% of the portfolio: trim €468 to get back to 8%" in outbox.sent[0].body
    assert "live quotes at 15:40 Berlin" in outbox.sent[0].body
    assert outbox.sent[0].body.endswith("not financial advice.")
    assert outbox.sent[0].screen == "rules"

    market.live[NVIDIA] = Decimal(135)
    assert portfolio.post("/jobs/live-check").json()["alerted"] == []
    assert len(outbox.sent) == 1


def test_evening_run_reports_what_cleared(
        portfolio: TestClient, market: FakeMarket, outbox: Outbox, clock: FakeClock) -> None:
    portfolio.post("/jobs/evening-check")
    market.set_closes(MICRON, {"2026-01-05": "100", "2026-10-09": "110", "2026-10-12": "70"})
    portfolio.post("/jobs/refresh-market")
    clock.now = datetime(2026, 10, 12, 22, 30)

    result = portfolio.post("/jobs/evening-check").json()

    assert "R2:MU" in result["cleared"]
    assert "🟢 R2 MU" in outbox.sent[-1].body
    assert portfolio.post("/jobs/evening-check").json() == {"alerted": [], "cleared": []}


def test_no_snapshot_means_no_live_check(client: TestClient) -> None:
    assert client.post("/jobs/live-check").json() == {"checked": False,
                                                       "reason": "no snapshot yet"}


def test_changing_an_input_rewrites_the_snapshot(
        portfolio: TestClient, blobs: MemoryBlobs) -> None:
    before = blobs.get(SNAPSHOT)
    portfolio.put("/inputs/profiles/NVDA", json={"theme": "ai_infra", "sub": "gpu",
                                                 "country": "US", "speculative": True})

    assert blobs.get(SNAPSHOT) != before
    assert b'"speculative":true' in (blobs.get(SNAPSHOT) or b"")
    assert blobs.get(ALERTS) is None  # only the evening run and live checks alert


def test_findings_already_emailed_are_not_new(portfolio: TestClient) -> None:
    portfolio.post("/jobs/evening-check")

    assert all(f["new"] is False for f in portfolio.get("/review").json()["findings"])


def test_screens_use_the_live_quotes_until_the_close_arrives(
        portfolio: TestClient, market: FakeMarket, clock: FakeClock) -> None:
    portfolio.post("/jobs/evening-check")  # writes the snapshot the live check needs
    clock.now = datetime(2026, 10, 12, 15, 40)
    market.live = {NVIDIA: Decimal(100), MICRON: Decimal(120), WORLD: Decimal(101)}
    portfolio.post("/jobs/live-check")

    review = portfolio.get("/review").json()
    assert review["total"] == "10280.00"  # 1,000 + 1,200 + 8,080, no upload needed
    assert review["priced_at"].startswith("live quotes at 15:40 Berlin")

    clock.now = datetime(2026, 10, 13, 9, 0)  # yesterday's quotes are not used
    assert portfolio.get("/review").json()["total"] == "10000.00"


def test_the_rules_list_explains_each_rule_with_its_findings(portfolio: TestClient) -> None:
    rules = {r["rule"]: r for r in portfolio.get("/rules").json()}

    assert list(rules) == [f"R{n}" for n in range(1, 13)]
    assert (rules["R2"]["status"], rules["R2"]["breaches"], rules["R2"]["warnings"]) == (
        "BREACH", 1, 1)
    assert "Over 10%: trim back to 8%" in rules["R2"]["explanation"]
    assert rules["R9"]["status"] == "OK"


def test_without_sws_numbers_the_signal_uses_the_analysts_target(
        portfolio: TestClient, market: FakeMarket) -> None:
    from investing_agent.market import Fundamentals
    market.companies[MICRON] = Fundamentals(
        "Micron", "Technology", [2025], {"net_income": [Decimal(8)]}, price=Decimal(110),
        target_price=Decimal(150), eps_growth_next=Decimal("0.45"))
    portfolio.post("/jobs/refresh-fundamentals")  # company data is stored, refreshed weekly

    mu = next(p for p in portfolio.get("/review").json()["positions"] if p["ticker"] == "MU")

    # 26.7% below the analysts' target: in the buy zone (20% or more).
    assert mu["signal"] == {"zone": "buy_zone", "discount_pct": "26.7", "falling": False,
                            "source": "Yahoo"}
    assert mu["sws_pulled_on"] is None


def test_roles_can_be_set_by_hand_and_follow_the_data_weekly(
        portfolio: TestClient, engine: sa.Engine) -> None:
    response = portfolio.put("/roles/MU", json={"role": "Cyclical"})
    assert response.status_code == 200, response.text
    mu = next(p for p in portfolio.get("/review").json()["positions"] if p["ticker"] == "MU")
    assert (mu["role"], mu["overridden"]) == ("Cyclical", True)

    portfolio.put("/roles/MU", json={"role": None})
    mu = next(p for p in portfolio.get("/review").json()["positions"] if p["ticker"] == "MU")
    assert mu["overridden"] is False
    assert portfolio.post("/jobs/update-roles").status_code == 200
