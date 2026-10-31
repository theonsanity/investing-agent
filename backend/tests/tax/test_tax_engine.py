"""Seam B: the tax engine's public interface.

Expected values are worked by hand from German rules (26.375% = 25% KapESt + 5.5% Soli,
no church tax, €1,000 Sparerpauschbetrag), never recomputed the way the engine does.
Soli drops fractions of a cent (§4 SolZG).
"""

from datetime import date
from decimal import Decimal as D

import pytest

from investing_agent.tax import AssetClass, Transaction, assess, simulate_sale

STOCK = AssetClass.STOCK


def buy(on: date, qty: str, price: str, fee: str = "0", isin: str = "US0000000001",
        asset: AssetClass = STOCK) -> Transaction:
    return Transaction.buy(on, isin, asset, D(qty), D(price), D(fee))


def sell(on: date, qty: str, price: str, fee: str = "0", isin: str = "US0000000001",
         asset: AssetClass = STOCK) -> Transaction:
    return Transaction.sell(on, isin, asset, D(qty), D(price), D(fee))


def test_stock_gain_above_allowance_is_taxed_at_26_375_percent() -> None:
    # Gain 10 × (240 − 100) = 1,400; allowance 1,000 → taxable 400.
    # KapESt 25% = 100.00, Soli 5.5% of 100 = 5.50.
    year = assess([
        buy(date(2025, 1, 10), "10", "100"),
        sell(date(2025, 6, 1), "10", "240"),
    ]).year(2025)

    assert year.taxable == D("400.00")
    assert year.allowance_used == D("1000.00")
    assert year.tax_due == D("105.50")


def test_buy_and_sell_fees_reduce_the_gain() -> None:
    # Cost 10 × 100 + 1 = 1,001; proceeds 10 × 250 − 1 = 2,499; gain 1,498 → taxable 498.
    # KapESt 124.50, Soli 6.8475 → 6.84.
    year = assess([
        buy(date(2025, 1, 10), "10", "100", fee="1"),
        sell(date(2025, 6, 1), "10", "250", fee="1"),
    ]).year(2025)

    assert year.taxable == D("498.00")
    assert year.tax_due == D("131.34")


def test_partial_sells_consume_lots_first_in_first_out() -> None:
    # 2025: sell 15 from lots 10 @ 100 and 10 @ 200 (buy fee 2 on the second lot).
    #   FIFO: 10 × (300 − 100) = 2,000, plus 5 × (300 − 200) − 1 (half the lot's fee) = 499.
    #   Gain 2,499 → taxable 1,499 → KapESt 374.75, Soli 20.61125 → 20.61 → 395.36.
    # 2026: sell the remaining 5 @ 220: 5 × 20 − 1 = 99, under the renewed allowance.
    assessment = assess([
        buy(date(2025, 1, 10), "10", "100"),
        buy(date(2025, 2, 10), "10", "200", fee="2"),
        sell(date(2025, 6, 1), "15", "300"),
        sell(date(2026, 3, 1), "5", "220"),
    ])

    assert assessment.year(2025).taxable == D("1499.00")
    assert assessment.year(2025).tax_due == D("395.36")
    assert assessment.year(2026).allowance_used == D("99.00")
    assert assessment.year(2026).tax_due == D("0.00")


def test_unused_stock_losses_carry_forward_in_the_aktienverlusttopf() -> None:
    # 2025: only a stock loss of 10 × (50 − 100) = −500 → no tax, 500 carried forward.
    # 2026: stock gain 10 × (300 − 100) = 2,000 − 500 carried = 1,500 → taxable 500.
    #   KapESt 125.00, Soli 6.875 → 6.87.
    other = "DE0000000002"
    assessment = assess([
        buy(date(2025, 1, 10), "10", "100"),
        sell(date(2025, 9, 1), "10", "50"),
        buy(date(2025, 1, 10), "10", "100", isin=other),
        sell(date(2026, 4, 1), "10", "300", isin=other),
    ])

    assert assessment.year(2025).tax_due == D("0.00")
    assert assessment.year(2025).stock_losses_carried == D("500.00")
    assert assessment.year(2026).taxable == D("500.00")
    assert assessment.year(2026).tax_due == D("131.87")
    assert assessment.year(2026).stock_losses_carried == D("0.00")


ETF = AssetClass.EQUITY_ETF
WORLD_ETF = "IE00B4L5Y983"


def test_equity_etf_gain_is_30_percent_exempt_and_not_offset_by_stock_losses() -> None:
    # ETF gain 10 × (400 − 100) = 3,000; 30% Teilfreistellung → 2,100 taxable income.
    # Stock loss −500 stays in the Aktienverlusttopf.
    # 2,100 − 1,000 allowance = 1,100 → KapESt 275.00, Soli 15.125 → 15.12.
    year = assess([
        buy(date(2025, 1, 10), "10", "100", isin=WORLD_ETF, asset=ETF),
        sell(date(2025, 6, 1), "10", "400", isin=WORLD_ETF, asset=ETF),
        buy(date(2025, 1, 10), "10", "100"),
        sell(date(2025, 6, 1), "10", "50"),
    ]).year(2025)

    assert year.taxable == D("1100.00")
    assert year.tax_due == D("290.12")
    assert year.stock_losses_carried == D("500.00")


def test_etf_losses_go_to_the_general_pot_and_offset_stock_gains() -> None:
    # ETF loss 10 × (50 − 100) = −500, 30% exempt → −350 general loss.
    # Stock gain 2,000 − 350 = 1,650 → taxable 650 → KapESt 162.50, Soli 8.9375 → 8.93.
    year = assess([
        buy(date(2025, 1, 10), "10", "100", isin=WORLD_ETF, asset=ETF),
        sell(date(2025, 6, 1), "10", "50", isin=WORLD_ETF, asset=ETF),
        buy(date(2025, 1, 10), "10", "100"),
        sell(date(2025, 6, 1), "10", "300"),
    ]).year(2025)

    assert year.taxable == D("650.00")
    assert year.tax_due == D("171.43")
    assert year.general_losses_carried == D("0.00")


def test_dividends_are_general_income_not_offset_by_stock_losses() -> None:
    # Dividends 1,400 → general income; stock loss −500 stays in the Aktienverlusttopf.
    # 1,400 − 1,000 = 400 → KapESt 100.00, Soli 5.50.
    year = assess([
        Transaction.dividend(date(2025, 5, 2), "US0000000001", STOCK, D("1400")),
        buy(date(2025, 1, 10), "10", "100", isin="DE0000000002"),
        sell(date(2025, 6, 1), "10", "50", isin="DE0000000002"),
    ]).year(2025)

    assert year.taxable == D("400.00")
    assert year.tax_due == D("105.50")
    assert year.stock_losses_carried == D("500.00")


def test_what_if_i_sell_shows_the_extra_tax_and_net_proceeds() -> None:
    # Earlier in 2025: realized stock gain 600, so 400 of the allowance is left.
    # Selling 10 @ 200 (fee 1) from a 10 @ 100 lot: gain 999.
    # Year total 1,599 → taxable 599 (was 0) → KapESt 149.75, Soli 8.23625 → 8.23 = 157.98.
    # Net proceeds 2,000 − 1 − 157.98 = 1,841.02.
    history = [
        buy(date(2025, 1, 10), "10", "100"),
        sell(date(2025, 3, 1), "10", "160"),
        buy(date(2025, 2, 10), "10", "100", isin="DE0000000002"),
    ]

    sale = simulate_sale(history, "DE0000000002", D("10"), D("200"),
                         on=date(2025, 11, 1), fee=D("1"))

    assert sale.gain == D("999.00")
    assert sale.tax_due == D("157.98")
    assert sale.net_proceeds == D("1841.02")


def test_selling_more_than_held_is_rejected() -> None:
    # A missing buy (e.g. an incomplete CSV export) must surface, not silently tax nonsense.
    with pytest.raises(ValueError, match="US0000000001"):
        assess([
            buy(date(2025, 1, 10), "5", "100"),
            sell(date(2025, 6, 1), "10", "200"),
        ])


def test_vorabpauschale_is_taxed_when_due_and_reduces_the_later_sale_gain() -> None:
    # 2026-01-02: Vorabpauschale 50 for 2025 → 30% exempt → 35 general income.
    # 2026 sale 10 × (300 − 100) = 2,000 − 50 already taxed = 1,950 → 30% exempt → 1,365.
    # 35 + 1,365 = 1,400 − 1,000 = 400 → KapESt 100.00, Soli 5.50.
    year = assess([
        buy(date(2025, 1, 10), "10", "100", isin=WORLD_ETF, asset=ETF),
        Transaction.vorabpauschale(date(2026, 1, 2), WORLD_ETF, ETF, D("50")),
        sell(date(2026, 6, 1), "10", "300", isin=WORLD_ETF, asset=ETF),
    ]).year(2026)

    assert year.taxable == D("400.00")
    assert year.tax_due == D("105.50")


def test_loss_pots_carry_through_years_without_activity() -> None:
    # 2025 stock loss −500, nothing in 2026: the Aktienverlusttopf still holds 500.
    assessment = assess([
        buy(date(2025, 1, 10), "10", "100"),
        sell(date(2025, 9, 1), "10", "50"),
    ])

    assert assessment.year(2026).stock_losses_carried == D("500.00")


def test_what_if_i_sell_ignores_trades_after_the_sale_date() -> None:
    # The whole lot is sold in December; a June what-if must still see it as held.
    # June gain 10 × (150 − 100) = 500, under the allowance → no extra tax.
    history = [
        buy(date(2025, 1, 10), "10", "100"),
        sell(date(2025, 12, 1), "10", "300"),
    ]

    sale = simulate_sale(history, "US0000000001", D("10"), D("150"), on=date(2025, 6, 1))

    assert sale.gain == D("500.00")
    assert sale.tax_due == D("0.00")


def test_same_day_buy_listed_after_its_sell_is_still_matched() -> None:
    # Export order isn't guaranteed; a same-day round trip must not look like an oversell.
    year = assess([
        sell(date(2025, 6, 1), "10", "240"),
        buy(date(2025, 6, 1), "10", "100"),
    ]).year(2025)

    assert year.taxable == D("400.00")


def test_unknown_or_unheld_positions_are_rejected_clearly() -> None:
    with pytest.raises(ValueError, match="DE0000000009"):
        simulate_sale([], "DE0000000009", D("1"), D("10"), on=date(2025, 6, 1))
    with pytest.raises(ValueError, match=WORLD_ETF):
        assess([Transaction.vorabpauschale(date(2026, 1, 2), WORLD_ETF, ETF, D("50"))])
