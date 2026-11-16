from decimal import Decimal

from investing_agent.inputs import thresholds
from investing_agent.opportunities import Candidate, changes, email, level, rows


def stock(discount: str | None, trend: str = "up", gate: str = "pass", held: bool = False,
          flags: tuple[str, ...] = (), score: int = 22) -> Candidate:
    return Candidate("US0000000001", "MU", "Micron", held,
                     None if discount is None else Decimal(discount), "SWS", trend, score, gate,
                     Decimal("4.2") if held else None, "Cyclical" if held else None, flags)


def test_levels_from_the_discount_and_what_speaks_against_it() -> None:
    limits = thresholds()  # buy zone from 20% below fair value, strong from 40%
    assert level(stock("19"), limits) == (None, [])
    assert level(stock(None), limits) == (None, [])
    assert level(stock("25"), limits) == ("buy", ["25% below its SWS fair value",
                                                  "score 22/30, trend up"])
    assert level(stock("59"), limits)[0] == "strong"
    assert level(stock("59", gate="not_enough_data"), limits)[0] == "buy"
    assert level(stock("59", score=15), limits)[0] == "buy"  # strong needs 18/30
    assert level(stock("59", trend="down"), limits) == ("wait", [
        "59% below its SWS fair value", "the price trend is falling: wait for it to turn"])
    assert level(stock("59", gate="fail"), limits)[0] == "wait"
    assert level(stock("59", held=True, flags=("R2 Position size",)), limits)[1][-1] == \
        "R2 Position size flags it: no new money for now"


def test_only_new_or_upgraded_opportunities_are_emailed() -> None:
    now = rows([stock("59")], thresholds())
    assert changes(now, {}) == now
    assert changes(now, {"US0000000001": "buy"}) == now  # moved up to strong
    assert changes(now, {"US0000000001": "strong"}) == []

    sent = email(now, "Not financial advice.")
    assert sent is not None
    assert (sent.subject, sent.screen) == ("Opportunities: 1 strong", "today")
    assert sent.body.splitlines()[:2] == [
        "🟢🟢 Strong opportunity: MU Micron",
        "  59% below its SWS fair value; score 22/30, trend up. On your watchlist."]
    assert email([], "") is None
