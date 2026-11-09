"""The 12 rules on the spec's 9 Oct 2026 portfolio (Phase 3), plus edge cases."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from investing_agent.book import Book, Line, Position, RatingNote, Sws
from investing_agent.inputs import Profile
from investing_agent.rules import Finding, Review, evaluate

from .october import AS_OF, october, position


def by_key(review: Review) -> dict[str, Finding]:
    return {f.key: f for f in review.findings}


def test_the_october_portfolio() -> None:
    review = evaluate(october())
    found = by_key(review)

    assert review.total == 77469
    # R2: NVDA (share + CDR) 9.6% → WARN, not BREACH.
    assert (found["R2:NVDA"].status, round(found["R2:NVDA"].measured or 0, 1)) == ("WARN", Decimal("9.6"))
    # R5: ai_infra about 53% with the semiconductor ETF → BREACH.
    assert found["R5:ai_infra"].status == "BREACH"
    assert round(review.themes["ai_infra"]) == 53
    # R6: memory 10,619 = 13.7% → WARN.
    assert (found["R6:memory"].status, round(review.subthemes["memory"], 1)) == ("WARN", Decimal("13.7"))
    # R7: China about 9.5% → OK.
    assert round(review.countries["CN"], 1) == Decimal("9.5")
    assert not any(f.rule == "R7" for f in review.findings)
    # R4: 53 single stocks → BREACH.
    assert found["R4:PORTFOLIO"].measured == 53
    # R9: NVO and LI bought while rated Sell → BREACH.
    assert found["R9:NVO 2026-09-21"].status == "BREACH"
    assert found["R9:LI 2026-09-22"].status == "BREACH"
    # R10: SMCI bought 11 Aug, sold 13 Aug → WARN.
    assert found["R10:SMCI 2026-08-13"].status == "WARN"


def test_r2_breach_says_how_much_to_trim() -> None:
    book = october()
    nvda = book.position("NVDA")
    assert nvda is not None
    bigger = replace(nvda, lines=(Line("US67066G1040", Decimal(60), Decimal(150)),))  # €9,000
    review = evaluate(replace(book, positions=tuple(
        bigger if p.ticker == "NVDA" else p for p in book.positions)))

    r2 = by_key(review)["R2:NVDA"]
    # 9,000 of 79,038 = 11.4%; back to 8% means trimming 9,000 − 6,323 = 2,677.
    assert r2.status == "BREACH"
    assert "trim €2,677" in r2.message


def small(value: int, flagged: date | None = None) -> Book:
    book = Book(AS_OF, (position("ABC", value), position("WORLD", 10_000, etf=True)),
                {"ABC": Profile(theme="x", sub="x", country="US")})
    return replace(book, first_flagged={"ABC": flagged} if flagged else {})


def test_r3_small_positions_get_90_days() -> None:
    first = evaluate(small(400))
    assert by_key(first)["R3:ABC"].status == "WARN"
    assert first.first_flagged == {"ABC": AS_OF}

    later = evaluate(small(400, AS_OF - timedelta(days=90)))
    assert by_key(later)["R3:ABC"].status == "BREACH"

    assert "R3:ABC" not in by_key(evaluate(small(600, AS_OF - timedelta(days=90))))
    assert evaluate(small(600)).first_flagged == {}


def losing(change: int, notes: tuple[RatingNote, ...] = (), due: date | None = None,
           speculative: bool = False) -> Book:
    value = 1000 + 10 * change
    book = Book(AS_OF, (position("ABC", value, cost=1000), position("WORLD", 10_000, etf=True)),
                {"ABC": Profile(theme="x", sub="x", country="US", speculative=speculative)},
                ratings={"ABC": notes} if notes else {})
    return replace(book, review_due={"ABC": due} if due else {})


def test_r8_thesis_review_triggers() -> None:
    assert "R8:ABC" not in by_key(evaluate(losing(-20)))

    review = evaluate(losing(-26))
    assert by_key(review)["R8:ABC"].status == "WARN"
    assert review.review_due == {"ABC": AS_OF + timedelta(days=7)}

    overdue = evaluate(losing(-26, due=AS_OF - timedelta(days=1)))
    assert by_key(overdue)["R8:ABC"].status == "BREACH"

    written = RatingNote(AS_OF - timedelta(days=3), "Hold", "Margins recover in Q4; thesis holds")
    assert "R8:ABC" not in by_key(evaluate(losing(-26, (written,), AS_OF + timedelta(days=4))))

    assert by_key(evaluate(losing(-41)))["R8:ABC"].status == "BREACH"
    fresh = evaluate(losing(-41, (written,), AS_OF + timedelta(days=4)))
    assert "R8:ABC" not in by_key(fresh)

    assert by_key(evaluate(losing(-51, (written,), AS_OF + timedelta(days=4),
                                  speculative=True)))["R8:ABC"].message.endswith("exit")


def test_r12_brake_holds_until_the_release_line() -> None:
    book = Book(AS_OF, (position("WORLD", 10_000, etf=True),))
    on = evaluate(replace(book, drawdown=Decimal(-16)))
    assert by_key(on)["R12:PORTFOLIO"].status == "BREACH"
    assert on.brake_since == AS_OF

    since = AS_OF - timedelta(days=20)
    still = evaluate(replace(book, drawdown=Decimal(-8), brake_since=since))
    assert still.brake_since == since and "R12:PORTFOLIO" in by_key(still)

    released = evaluate(replace(book, drawdown=Decimal(-4), brake_since=since))
    assert released.brake_since is None and "R12:PORTFOLIO" not in by_key(released)


def test_r1_scales_the_bucket_maximum_by_volatility() -> None:
    def growth(value: int, vol: str) -> Review:
        return evaluate(Book(AS_OF, (position("ABC", value), position("WORLD", 50_000, etf=True)),
                             {"ABC": Profile(theme="x", sub="x", country="US")},
                             sws={"ABC": Sws(AS_OF, Decimal(10), Decimal(25), Decimal(vol))}))

    # Growth Compounder max €1,200; at 9% weekly volatility ×0.5 = €600, +25% = €750.
    assert "R1:ABC" not in by_key(growth(750, "9"))
    assert by_key(growth(760, "9"))["R1:ABC"].status == "WARN"
    assert "R1:ABC" not in by_key(growth(1500, "4"))  # ×1.0: 1,200 + 25%


def test_missing_inputs_warn_instead_of_guessing() -> None:
    book = Book(AS_OF, (Position("ABC", "ABC", False, (Line("X", Decimal(1), None),), None),
                        position("DEF", 1000)))
    found = by_key(evaluate(book))

    assert found["R2:data missing: a recent price"].message.startswith("A recent price missing for ABC")
    assert "DEF" in found["R5:data missing: a theme map entry"].message
    assert found["R12:data missing: prices"].status == "WARN"


def test_allocation_drift_and_scalable_mismatches() -> None:
    book = october()
    tagged = {**book.profiles, "NVDA": book.profiles["NVDA"].model_copy(
        update={"scalable_tag": "Prime"})}
    review = evaluate(replace(book, profiles=tagged))

    assert review.mismatches == {"NVDA": ("GrowthCompounder", "Prime")}
    etf = next(a for a in review.allocation if a.bucket == "ETF")
    assert round(etf.pct, 1) == Decimal("16.1") and not etf.drift  # target 16%
    prime = next(a for a in review.allocation if a.bucket == "Prime")
    assert prime.pct == 0 and prime.drift  # target 33%
