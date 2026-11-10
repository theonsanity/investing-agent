"""Pre-trade check: the spec's Phase 4 cases, and sells."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from investing_agent.book import Trade
from investing_agent.pretrade import check
from investing_agent.roles import Signal

from .october import AS_OF, october


def rules(result: object) -> set[tuple[str, str]]:
    return {(f.rule, f.status) for f in result.fired}  # type: ignore[attr-defined]


def test_buying_more_nvda_is_blocked_by_the_cap_and_the_theme() -> None:
    result = check(october(), "buy", "NVDA", Decimal(500))

    assert result.verdict == "BLOCK"
    assert {("R2", "BREACH"), ("R5", "BREACH")} <= rules(result)
    assert result.max_pass is None  # NVDA is already over 8%: any buy makes it worse
    assert round(result.weight, 1) == Decimal("10.2")


def test_buying_meli_passes_and_says_how_far_it_could_go() -> None:
    result = check(october(), "buy", "MELI", Decimal(600))

    assert (result.verdict, result.fired) == ("PASS", ())
    assert result.position_value == 1200 and result.role == "Growth"
    # Growth at 4% volatility: €1,500 + 25% = €1,875, so €1,270 more in steps of €10.
    assert result.max_pass == 1270


def test_buying_a_sell_rated_name_is_blocked() -> None:
    result = check(october(), "buy", "NVO", Decimal(300))

    assert result.verdict == "BLOCK"
    assert ("R9", "BREACH") in rules(result)


def test_a_new_position_starts_with_a_third_and_needs_a_paired_sale() -> None:
    result = check(october(), "buy", "LIN", Decimal(2000))

    assert result.verdict == "WARN"
    assert {("R11", "WARN"), ("R4", "WARN")} <= rules(result)
    r11 = next(f for f in result.fired if f.rule == "R11")
    assert "first tranche ≤ €300" in r11.message


def test_a_second_tranche_waits_for_earnings() -> None:
    book = october()
    one_buy = replace(book, trades=tuple(t for t in book.trades
                                         if not (t.ticker == "MELI" and t.on == date(2026, 6, 1))),
                      earnings={"MELI": (date(2026, 2, 20), date(2026, 11, 5))})
    result = check(replace(one_buy, trades=tuple(
        replace(t, on=date(2026, 9, 1)) if t.ticker == "MELI" else t for t in one_buy.trades)),
        "buy", "MELI", Decimal(300))

    r11 = next(f for f in result.fired if f.rule == "R11")
    assert "after its next earnings report (2026-11-05)" in r11.message


def test_no_averaging_down_a_speculative_stock() -> None:
    book = october()
    under = replace(book, positions=tuple(replace(p, cost=Decimal(900)) if p.ticker == "MELI"
                                          else p for p in book.positions))
    assert check(under, "buy", "MELI", Decimal(100)).verdict == "PASS"  # Growth may average down

    spec = replace(under, roles={**under.roles, "MELI": "Speculative"})
    result = check(spec, "buy", "MELI", Decimal(100))
    assert result.verdict == "BLOCK" and ("R11", "BREACH") in rules(result)


def test_the_valuation_signal_warns_on_expensive_or_falling() -> None:
    book = october()
    expensive = replace(book, signals={**book.signals, "MELI": Signal("expensive", Decimal(-12),
                                                                      False)})
    falling = replace(book, signals={**book.signals, "MELI": Signal("buy_zone", Decimal(25), True)})

    first = check(expensive, "buy", "MELI", Decimal(100))
    assert first.verdict == "WARN" and "12% over" in first.fired[0].message
    second = check(falling, "buy", "MELI", Decimal(100))
    assert second.verdict == "WARN" and "trend is down" in second.fired[0].message


def test_the_drawdown_brake_allows_only_etfs_and_compounders() -> None:
    braked = october(drawdown=Decimal(-16))

    assert check(braked, "buy", "MELI", Decimal(100)).verdict == "BLOCK"
    assert check(braked, "buy", "WORLD-ETF", Decimal(100)).verdict == "PASS"


def test_selling_soon_after_buying_warns() -> None:
    book = october()
    recent = replace(book, trades=(*book.trades, Trade(AS_OF - timedelta(days=5), "MU", "buy",
                                                       Decimal(500))))

    assert check(book, "sell", "MU", Decimal("0.5")).verdict == "PASS"
    result = check(recent, "sell", "MU", Decimal("0.5"))
    assert result.verdict == "WARN" and ("R10", "WARN") in rules(result)
    assert result.max_pass is None
