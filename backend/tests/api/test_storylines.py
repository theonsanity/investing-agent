"""Storylines: topics that build up over days. The app counts each storyline's headlines per
day, flags the ones that heat up, and Claude summarizes them and proposes new ones."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from investing_agent.market import NewsItem
from investing_agent.storylines import BedrockReader, heat_of

from .conftest import FakeClock, FakeMarket, FakeNews, FakeReader, Outbox
from .test_rules_api import MICRON, NVIDIA, portfolio  # noqa: F401 - the fixture

MONDAY_19 = datetime(2026, 10, 12, 19, 0)
LAST = date(2026, 10, 11)  # the last complete day on Monday evening
CAPEX = '"hyperscaler" capex'
SEEDS, WINDOW = 8, 17  # storylines in storylines.yaml; days counted (3 recent + 14 normal)


@pytest.fixture
def evening(portfolio: TestClient, clock: FakeClock, news: FakeNews) -> TestClient:  # noqa: F811
    """Monday 19:00. Two headlines a day for every storyline, but 12 a day on AI capex for
    the last three days."""
    portfolio.post("/jobs/refresh-market")
    clock.now = MONDAY_19
    news.counts[CAPEX] = {LAST - timedelta(days=n): 12 for n in range(3)}
    return portfolio


def rows(client: TestClient) -> dict[str, dict[str, Any]]:
    return {r["id"]: r for r in client.get("/storylines").json()["rows"]}


def test_a_storyline_with_far_more_headlines_than_normal_is_heating_up(
        evening: TestClient, reader: FakeReader) -> None:
    assert evening.post("/jobs/storylines").json() == {
        "day": "2026-10-11", "searches": SEEDS * WINDOW, "heating": ["ai_capex"],
        "building": [], "summarized": 1, "proposed": []}

    (call,) = reader.calls
    assert [s["id"] for s in call["hot"]] == ["ai_capex"]
    assert call["hot"][0]["headlines"][0]["title"] == f"{CAPEX} story 0"
    assert {"ai_infra", "memory", "gpu"} <= set(call["targets"])

    capex = rows(evening)["ai_capex"]
    assert (capex["heat"], capex["recent"], capex["normal"]) == ("heating up", "12.00", "2.00")
    assert capex["summary"] == "More news on Hyperscaler AI capex."
    assert len(capex["series"]) == WINDOW
    assert capex["series"][-1] == {"day": "2026-10-11", "count": 12}
    # NVIDIA €900 + Micron €1,100 in ai_infra; no power or hyperscaler stocks held
    assert {s["target"]: s["value"] for s in capex["sides"]} == {
        "ai_infra": "2000.00", "power": "0.00", "hyperscaler": "0.00"}
    assert (capex["up_eur"], capex["down_eur"]) == ("2000.00", "0.00")
    assert rows(evening)["oil_hormuz"]["heat"] == "steady"


def test_the_briefing_tells_once_when_a_storyline_starts_heating_up(
        evening: TestClient, outbox: Outbox, news: FakeNews, clock: FakeClock) -> None:
    evening.post("/jobs/storylines")
    assert evening.post("/jobs/briefing").json()["storylines"] == ["ai_capex"]

    sent = outbox.sent[0]
    assert sent.subject == "Heating up: Hyperscaler AI capex"
    body = sent.body.splitlines()
    assert body[:3] == [
        "STORYLINES", "Hyperscaler AI capex: heating up, 12 headlines a day (normal 2)",
        "  What is new (Claude, from the headlines only): More news on Hyperscaler AI capex."]
    assert body[3].startswith("  Up if it gets stronger, by your map: ai_infra €2,000")
    assert body[4] == "  Down if it gets stronger, by your map: hyperscaler €0"
    assert body[5] == f"  - {CAPEX} story 0 (Reuters)"

    # The next evening it is still hot: one new search per storyline, and no second email.
    clock.now = MONDAY_19 + timedelta(days=1)
    news.counts[CAPEX][date(2026, 10, 12)] = 12
    assert evening.post("/jobs/storylines").json()["searches"] == SEEDS
    assert evening.post("/jobs/briefing").json()["storylines"] == []
    assert len(outbox.sent) == 1


def headline(title: str) -> NewsItem:
    return NewsItem(datetime(2026, 10, 12, 15, 0), title, "CNBC", "")  # UTC, today


def test_claude_proposes_a_storyline_from_headlines_about_several_of_your_stocks(
        evening: TestClient, market: FakeMarket, reader: FakeReader, outbox: Outbox) -> None:
    market.headlines[NVIDIA] = [headline("Memory shortage hits GPU makers"),
                                headline("HBM supply stays tight")]
    market.headlines[MICRON] = [headline("Micron says the memory shortage lasts into 2027")]
    reader.proposals = [
        {"name": "Memory shortage", "about": "Memory chips run short.",
         "query": "memory chip shortage", "evidence": [1, 2, 3],
         "impacts": [{"target": "memory", "direction": "up"},
                     {"target": "not_a_theme", "direction": "up"}]},
        {"name": "One stock only", "about": "", "query": "nvidia", "evidence": [1, 2, 99],
         "impacts": [{"target": "gpu", "direction": "up"}]}]

    result = evening.post("/jobs/storylines").json()
    assert result["proposed"] == ["memory_shortage"]
    assert result["searches"] == SEEDS * WINDOW + WINDOW  # the proposal is counted at once
    held = reader.calls[0]["held"]
    assert sorted(h["key"] for h in held) == ["MU", "NVDA", "NVDA"]
    assert [h["n"] for h in held] == [1, 2, 3]

    first = evening.get("/storylines").json()["rows"][0]
    assert (first["id"], first["status"], first["origin"]) == (
        "memory_shortage", "proposed", "claude")
    assert [(s["target"], s["direction"], s["value"]) for s in first["sides"]] == [
        ("memory", "up", "1100.00")]
    assert first["heat"] == "steady" and len(first["series"]) == WINDOW

    evening.post("/jobs/briefing")
    assert outbox.sent[0].subject == ("Heating up: Hyperscaler AI capex; "
                                      "New storyline: Memory shortage")
    assert ("New storyline proposed by Claude: Memory shortage. Keep or stop it on the "
            "Storylines screen") in outbox.sent[0].body


def test_counts_and_heat_work_without_claude_and_a_failed_search_is_tried_again(
        evening: TestClient, news: FakeNews, reader: FakeReader) -> None:
    reader.fail = True
    news.failing.add("Hormuz tanker")
    result = evening.post("/jobs/storylines").json()
    assert (result["heating"], result["summarized"]) == (["ai_capex"], 0)
    assert result["searches"] == (SEEDS - 1) * WINDOW + 1  # oil stops at its first failure
    oil = rows(evening)["oil_hormuz"]
    assert (oil["heat"], oil["series"]) == ("collecting", [])

    news.failing.clear()
    assert evening.post("/jobs/storylines").json()["searches"] == WINDOW  # only what is missing


def test_you_can_stop_remap_and_add_storylines(evening: TestClient, news: FakeNews) -> None:
    evening.post("/jobs/storylines")
    assert evening.put("/storylines/oil_hormuz", json={"status": "stopped"}).status_code == 200
    assert evening.put("/storylines/ai_capex", json={
        "query": "AI capex", "impacts": {"memory": "down"}}).status_code == 200
    assert evening.put("/storylines/rare_earths", json={
        "name": "Rare earths", "query": "rare earth export ban",
        "impacts": {"ai_infra": "down"}}).status_code == 200
    assert evening.put("/storylines/nameless", json={"about": "x"}).status_code == 422
    assert evening.put("/storylines/ai_capex", json={
        "impacts": {"ai_infra": "sideways"}}).status_code == 422

    found = rows(evening)
    assert (found["oil_hormuz"]["status"], found["oil_hormuz"]["heat"]) == ("stopped", None)
    assert found["ai_capex"]["series"] == []  # a new search starts its counts again
    assert found["ai_capex"]["down_eur"] == "1100.00"  # Micron is the memory sub-theme
    assert found["rare_earths"]["origin"] == "you"

    news.asked.clear()
    evening.post("/jobs/storylines")
    asked = {q for q, _ in news.asked}
    assert "Hormuz tanker" not in asked
    assert {"AI capex", "rare earth export ban"} <= asked


def test_heat_compares_the_last_three_days_with_the_two_weeks_before() -> None:
    def counts(recent: int, normal: int) -> dict[date, int]:
        return {LAST - timedelta(days=n): (recent if n < 3 else normal) for n in range(17)}

    assert heat_of(counts(12, 2), LAST)[0] == "heating up"
    assert heat_of(counts(6, 2), LAST)[0] == "building"
    assert heat_of(counts(3, 2), LAST)[0] == "steady"  # +50%, but only one headline more
    assert heat_of(counts(2, 8), LAST)[0] == "cooling"
    assert heat_of({LAST: 5}, LAST) == ("collecting", None, None)
    assert heat_of(counts(12, 2), LAST)[1:] == (Decimal("12.0"), Decimal("2.0"))


def test_claude_gets_the_hot_storylines_and_your_headlines_and_answers_with_the_tool() -> None:
    sent: dict[str, Any] = {}
    answer = {"summaries": [], "proposals": []}

    def create(**request: Any) -> Any:
        sent.update(request)
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", name="report",
                                                        input=answer)])

    reader = BedrockReader("eu.anthropic.claude-haiku-4-5-20251001-v1:0", "eu-central-1")
    reader._client = SimpleNamespace(messages=SimpleNamespace(create=create))
    hot = [{"id": "ai_capex", "name": "Hyperscaler AI capex", "about": "Spending.",
            "headlines": [{"title": "Meta raises capex", "publisher": "Reuters"}]}]
    held = [{"n": 1, "key": "NVDA", "title": "Memory shortage", "publisher": "CNBC"}]

    assert reader.read(["ai_infra", "memory"], hot, held, ["Oil and Hormuz (stopped)"]) == answer
    assert sent["tool_choice"] == {"type": "tool", "name": "report"}
    proposal = sent["tools"][0]["input_schema"]["properties"]["proposals"]["items"]
    assert proposal["properties"]["impacts"]["items"]["properties"]["target"]["enum"] == [
        "ai_infra", "memory"]
    text = sent["messages"][0]["content"]
    assert "* id ai_capex: Hyperscaler AI capex (Spending.)\n  - Meta raises capex (Reuters)" in text
    assert "1. NVDA: Memory shortage (CNBC)" in text
    assert "Existing and stopped storylines: Oil and Hormuz (stopped)" in text
    assert "never give buy or sell" in sent["system"]
