"""Phase 4b: are beliefs #1 and #2 true? Worked examples for the rules, written before any
result was seen, so that the rules can't be tuned to fit."""

from datetime import date, datetime, timedelta

import pytest

from investing_agent import backtest as bt


def daily(start: date, values: list[float]) -> bt.Prices:
    return bt.Prices({start + timedelta(days=i): v for i, v in enumerate(values)})


START = date(2015, 1, 1)


def fact(end: str, value: float, filed: str, start: str | None = None,
         form: str = "10-K") -> dict[str, object]:
    row: dict[str, object] = {"end": end, "val": value, "filed": filed, "form": form}
    if start:
        row["start"] = start
    return row


NET_INCOME = {"NetIncomeLoss": [
    fact("2019-12-31", 10, "2020-02-15", "2019-01-01"),
    fact("2020-12-31", 20, "2021-02-15", "2020-01-01"),
    fact("2020-12-31", 25, "2022-02-15", "2020-01-01"),  # restated a year later
    fact("2021-12-31", 30, "2022-02-15", "2021-01-01"),
    fact("2021-09-30", 7, "2021-11-01", "2021-07-01", form="10-Q"),
]}


def test_figures_are_only_known_from_the_day_they_were_filed() -> None:
    before = bt.known_at(NET_INCOME, date(2021, 3, 1), {})
    assert before is not None
    assert before.years == [2019, 2020]
    assert before.series("net_income") == [10, 20]

    after = bt.known_at(NET_INCOME, date(2022, 3, 1), {})
    assert after is not None
    assert after.years == [2019, 2020, 2021]
    assert after.series("net_income") == [10, 25, 30]  # the restatement, and no quarterly figure


def test_nothing_is_known_of_a_company_that_stopped_filing() -> None:
    assert bt.known_at(NET_INCOME, date(2018, 1, 1), {}) is None
    assert bt.known_at(NET_INCOME, date(2024, 1, 1), {}) is None


def test_share_counts_follow_later_splits_so_a_split_is_not_dilution() -> None:
    facts = NET_INCOME | {"WeightedAverageNumberOfDilutedSharesOutstanding": [
        fact("2019-12-31", 100, "2020-02-15", "2019-01-01"),
        fact("2020-12-31", 100, "2021-02-15", "2020-01-01"),
        fact("2021-12-31", 400, "2022-02-15", "2021-01-01")]}
    known = bt.known_at(facts, date(2022, 3, 1), {date(2021, 6, 1): 4.0})
    assert known is not None
    assert known.series("shares") == [400, 400, 400]


def test_a_dip_is_20_percent_below_the_high_and_counts_once_until_recovered() -> None:
    prices = daily(START, [100.0] * 250 + [85.0, 80.0, 70.0, 85.0, 78.0, 91.0, 78.0])
    found = bt.dips(prices)
    assert [(e.day, e.price, e.target) for e in found] == [
        (START + timedelta(days=251), 80.0, 100.0),  # 70 and 78 belong to the same dip
        (START + timedelta(days=256), 78.0, 100.0)]  # 91 was back within 10% of the high


def test_the_control_group_buys_on_the_first_trading_day_of_each_year() -> None:
    prices = bt.Prices({date(2015, 12, 30): 10.0, date(2016, 1, 4): 11.0, date(2016, 1, 5): 12.0,
                        date(2017, 1, 3): 13.0})
    assert [(e.day, e.price) for e in bt.yearly(prices)] == [
        (date(2015, 12, 30), 10.0), (date(2016, 1, 4), 11.0), (date(2017, 1, 3), 13.0)]


def test_a_young_listing_has_no_high_to_fall_from() -> None:
    assert bt.dips(daily(START, [100.0] * 100 + [50.0])) == []


def test_buying_when_the_trend_turns_waits_for_the_uptrend() -> None:
    falling = [200.0 - i * 0.5 for i in range(240)]
    rising = [80.0 + i * 1.0 for i in range(240)]
    prices = daily(START, falling + rising)
    dip = bt.Entry(START + timedelta(days=100), 150.0, 200.0)
    turned = bt.after_trend_turns(prices, dip)
    assert turned is not None
    assert turned.day > START + timedelta(days=240)
    assert turned.target == 200.0
    assert bt.after_trend_turns(daily(START, falling), dip) is None  # never turned


@pytest.mark.parametrize("accepted, expected", [
    (datetime(2020, 3, 3, 21, 5), date(2020, 3, 4)),  # after the US close: next day's reaction
    (datetime(2020, 3, 3, 12, 0), date(2020, 3, 3)),  # before the US open: that day's
])
def test_results_are_judged_on_the_first_session_that_could_react(
        accepted: datetime, expected: date) -> None:
    prices = bt.Prices({date(2020, 3, 2): 100.0, date(2020, 3, 3): 100.0, date(2020, 3, 4): 100.0,
                        date(2020, 3, 5): 100.0} | {expected: 94.0})
    found = bt.earnings_drops(prices, [accepted])
    assert [(e.day, e.price, e.target) for e in found] == [(expected, 94.0, 100.0)]


def test_a_smaller_fall_on_results_day_is_not_an_overreaction() -> None:
    prices = bt.Prices({date(2020, 3, 2): 100.0, date(2020, 3, 3): 96.0})
    assert bt.earnings_drops(prices, [datetime(2020, 3, 3, 12, 0)]) == []


def test_outcome_measures_return_against_the_benchmark_and_the_recovery() -> None:
    days = 800
    stock = daily(START, [50.0 + i * 0.1 for i in range(days)])
    benchmark = daily(START, [100.0 + i * 0.05 for i in range(days)])
    outcome = bt.outcome(bt.Entry(START, 50.0, 56.0), stock, benchmark)

    assert outcome.returns[12] == pytest.approx(36.5 / 50.0 * 100, abs=0.1)  # 365 days on
    assert outcome.excess[12] == pytest.approx(36.5 / 50.0 * 100 - 18.25, abs=0.1)
    assert outcome.recovered_after_days == 60
    assert 24 in outcome.returns


def test_a_period_past_the_end_of_the_data_is_not_measured() -> None:
    stock = daily(START, [50.0] * 200)
    benchmark = daily(START, [100.0] * 800)
    outcome = bt.outcome(bt.Entry(START, 50.0, 60.0), stock, benchmark)
    assert 3 in outcome.returns and 12 not in outcome.returns
    assert outcome.recovered_after_days is None


def test_the_summary_reports_how_often_and_how_much() -> None:
    def made(excess_12: float, recovered: int | None) -> bt.Outcome:
        return bt.Outcome(date(2015, 1, 1), {12: excess_12 + 5}, {12: excess_12}, recovered,
                          measured_24=True)
    row = bt.summary([made(10, 100), made(-20, None), made(30, 500), made(5, 200)])
    assert row["events"] == 4
    assert row["months"]["12"] == {"events": 4, "median_return": 12.5, "median_excess": 7.5,
                                   "beat_benchmark": 75.0, "worst_tenth": -20.0}
    assert row["recovered_12m"] == 50.0
    assert row["recovered_24m"] == 75.0
    assert row["median_days_to_recover"] == 200
    assert row["by_year"] == {"2015": 7.5}


def test_the_portfolio_pays_fees_and_tax_and_reports_turnover_and_drawdown() -> None:
    """One slot, one stock doubling in a year; the benchmark stays flat."""
    days = 500
    stock = daily(START, [100.0 + 100.0 * min(i, 365) / 365 for i in range(days)])
    benchmark = daily(START, [100.0] * days)
    result = bt.simulate([("X", bt.Entry(START, 100.0, 100.0))], {"X": stock}, benchmark,
                         capital=10_000, slots=1)

    assert result["trades_per_year"] == pytest.approx(2 * 365 / 499, abs=0.05)
    costs = 2 * 0.99 + 0.0015 * 10_000 + 0.0015 * 19_970
    gain = 9_970 - costs
    assert result["end_value"] == pytest.approx(10_000 + gain, rel=0.002)
    assert result["end_value_after_tax"] == pytest.approx(10_000 + gain * (1 - 0.26375), rel=0.002)
    assert result["tax_drag_pct_a_year"] > 0
    assert result["max_drawdown"] == pytest.approx(0.0, abs=0.5)
    assert result["benchmark_cagr"] == pytest.approx(0.0)
    assert result["turnover"] > 0


def test_losses_offset_later_gains_and_no_tax_is_paid_on_a_loss() -> None:
    assert bt.tax_on_gains({2020: -1000.0, 2021: 3000.0}) == pytest.approx(2000 * 0.26375)
    assert bt.tax_on_gains({2020: -1000.0}) == 0


def test_a_stock_that_stops_trading_is_sold_at_its_last_price() -> None:
    stock = daily(START, [100.0] * 30)
    benchmark = daily(START, [100.0] * 500)
    result = bt.simulate([("X", bt.Entry(START, 100.0, 100.0))], {"X": stock}, benchmark,
                         capital=10_000, slots=1)
    assert result["end_value"] == pytest.approx(10_000 - 2 * 0.99 - 0.003 * 10_000, rel=0.002)


def test_quality_counts_the_past_and_health_checks_of_the_real_score() -> None:
    assert bt.quality(None) is None
    thin = bt.known_at(NET_INCOME, date(2022, 3, 1), {})
    assert bt.quality(thin) is None  # too few checks have data


def test_the_control_group_can_start_late_and_stays_invested_from_january_to_january() -> None:
    prices = daily(date(2012, 1, 3), [100.0] * 1200)
    entries = [("X", e) for e in bt.yearly(prices, date(2012, 2, 1))]
    assert entries[0][1].day == date(2012, 2, 1)
    result = bt.simulate(entries, {"X": prices}, prices, capital=10_000, slots=1)
    assert result["average_invested"] > 95  # all but the first month
