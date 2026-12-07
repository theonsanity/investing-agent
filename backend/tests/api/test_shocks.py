"""Theme shocks at 19:00: a theme that moves far more than normal today, with the stocks that
moved it, their headlines and Claude's line on the likely reason."""

import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from investing_agent.live import QUOTES, MemoryBlobs
from investing_agent.market import NewsItem
from investing_agent.shocks import BedrockExplainer

from .conftest import FakeClock, FakeExplainer, FakeMarket, Outbox
from .test_rules_api import MICRON, NVIDIA, WORLD, portfolio  # noqa: F401 - the fixture


def quiet_september() -> dict[str, dict[str, str]]:
    """Twenty quiet days: NVIDIA and Micron swing about 1% a day, the ETF does not move."""
    days = [date(2026, 9, 1) + timedelta(days=n) for n in range(28)]
    weekdays = [d.isoformat() for d in days if d.weekday() < 5]
    return {NVIDIA: {d: ("100" if n % 2 else "101") for n, d in enumerate(weekdays)},
            MICRON: {d: ("100" if n % 2 else "101") for n, d in enumerate(weekdays)},
            WORLD: {d: "100" for d in weekdays}}


class HistoryMarket(FakeMarket):
    def set_closes(self, isin: str, closes: dict[str, str]) -> None:
        super().set_closes(isin, {**quiet_september().get(isin, {}), **closes})


@pytest.fixture
def market() -> FakeMarket:
    return HistoryMarket()


MONDAY_19 = datetime(2026, 10, 12, 19, 0)


def live_quotes(blobs: MemoryBlobs, at: datetime, prices: dict[str, str]) -> None:
    blobs.put(QUOTES, json.dumps({"at": at.isoformat(timespec="minutes"),
                                  "prices": prices}).encode())


def news(when: datetime, title: str) -> NewsItem:
    return NewsItem(when, title, "Reuters", "")


@pytest.fixture
def jump(portfolio: TestClient, market: FakeMarket, blobs: MemoryBlobs,  # noqa: F811
         clock: FakeClock) -> TestClient:
    """Monday 19:00: NVIDIA +8% and Micron +6% on Friday's close (90 and 110); the ETF flat."""
    portfolio.post("/jobs/refresh-market")
    clock.now = MONDAY_19
    live_quotes(blobs, datetime(2026, 10, 12, 18, 55),
                {NVIDIA: "97.2", MICRON: "116.6", WORLD: "100"})
    market.headlines[NVIDIA] = [news(datetime(2026, 10, 12, 14, 30), "US grants NVIDIA export licence"),
                                news(datetime(2026, 10, 1, 9, 0), "An old story")]
    market.headlines[MICRON] = [news(datetime(2026, 10, 12, 15, 0), "Memory prices rise again")]
    return portfolio


def test_a_theme_that_moves_far_more_than_normal_is_a_shock_with_its_reason(
        jump: TestClient, explainer: FakeExplainer) -> None:
    # ai_infra: (€972 × 8% + €1,166 × 6%) / €2,138 = +6.91%; the whole portfolio only +1.4%.
    assert jump.post("/jobs/shocks").json() == {"shocks": ["ai_infra 6.91%"], "explained": 1}

    (call,) = explainer.calls
    assert call["theme"] == "ai_infra"
    assert [m["key"] for m in call["movers"]] == ["NVDA", "MU"]  # €77.8 before €70.0
    assert [h["title"] for h in call["headlines"]] == ["US grants NVIDIA export licence",
                                                        "Memory prices rise again"]

    shock = next(e for e in jump.get("/calendar").json()["events"] if e["kind"] == "shock")
    assert (shock["date"], shock["key"], shock["move_pct"]) == ("2026-10-12", "ai_infra", "6.91")
    assert Decimal(shock["normal_pct"]) < 2
    assert shock["reason"] == "Headlines say ai_infra moved on news."
    assert shock["same_day"] == []


def test_the_briefing_starts_with_todays_big_moves(
        jump: TestClient, outbox: Outbox) -> None:
    jump.post("/jobs/shocks")
    assert jump.post("/jobs/briefing").json() == {"reminded": [], "market": [],
                                                  "shocks": ["ai_infra"], "storylines": []}

    sent = outbox.sent[0]
    assert sent.subject == "Big moves today: ai_infra +6.9%"
    lines = sent.body.splitlines()
    assert lines[0] == "TODAY'S BIG MOVES"
    assert lines[1].startswith("ai_infra +6.9% today (normal day ±")
    assert lines[1].endswith("+€148 on your €2,138")
    assert lines[2] == "  Moved by: NVDA +8.0%, MU +6.0%"
    assert lines[3] == "  Likely reason (Claude, from the headlines only): Headlines say ai_infra moved on news."
    assert lines[4] == "  - NVDA: US grants NVIDIA export licence (Reuters)"


def test_a_failing_claude_still_stores_the_shock_with_its_headlines(
        jump: TestClient, explainer: FakeExplainer) -> None:
    explainer.fail = True
    assert jump.post("/jobs/shocks").json() == {"shocks": ["ai_infra 6.91%"], "explained": 0}
    shock = next(e for e in jump.get("/calendar").json()["events"] if e["kind"] == "shock")
    assert shock["reason"] is None and len(shock["headlines"]) == 2


def test_no_shock_on_an_ordinary_day_at_weekends_or_without_todays_quotes(
        portfolio: TestClient, blobs: MemoryBlobs, clock: FakeClock) -> None:  # noqa: F811
    portfolio.post("/jobs/refresh-market")
    clock.now = MONDAY_19
    live_quotes(blobs, datetime(2026, 10, 12, 18, 55),
                {NVIDIA: "90.9", MICRON: "111", WORLD: "100"})  # +1% each
    assert portfolio.post("/jobs/shocks").json() == {"shocks": [], "explained": 0}

    live_quotes(blobs, datetime(2026, 10, 9, 21, 55), {NVIDIA: "97.2"})  # Friday's quotes
    assert portfolio.post("/jobs/shocks").json() == {"skipped": "no live prices today"}

    clock.now = datetime(2026, 10, 10, 19, 0)
    assert portfolio.post("/jobs/shocks").json() == {"skipped": "weekend"}


def test_claude_gets_the_theme_the_movers_and_the_headlines() -> None:
    sent: dict[str, Any] = {}

    def create(**request: Any) -> Any:
        sent.update(request)
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=" Export licence. ")])

    explainer = BedrockExplainer("eu.anthropic.claude-haiku-4-5-20251001-v1:0", "eu-central-1")
    explainer._client = SimpleNamespace(messages=SimpleNamespace(create=create))
    movers = [{"key": "NVDA", "name": "NVIDIA", "move_pct": "8.00"}]
    headlines = [{"key": "NVDA", "title": "US grants NVIDIA export licence",
                  "published": "2026-10-12T14:30", "summary": ""}]

    assert explainer.reason("ai_infra", Decimal("6.91"), movers, headlines) == "Export licence."
    assert explainer.reason("ai_infra", Decimal("6.91"), movers, []) is None  # no call
    assert sent["model"] == "eu.anthropic.claude-haiku-4-5-20251001-v1:0"
    prompt = sent["messages"][0]["content"]
    assert "Theme: ai_infra\nToday's move: +6.9%" in prompt
    assert "- NVIDIA (NVDA): +8.0%" in prompt
    assert "- [2026-10-12T14:30] NVDA: US grants NVIDIA export licence" in prompt
    assert "Never give buy or sell advice" in sent["system"]
