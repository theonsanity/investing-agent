"""German capital gains tax engine (Abgeltungsteuer), pure and I/O-free.

All amounts are EUR, converted at transaction time by the caller.
Rounding: KapESt half-up to the cent (unverified, check against a Scalable statement);
Soli drops fractions of a cent (§4 SolZG).
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from enum import Enum
from collections.abc import Sequence

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
KAPEST_RATE = Decimal("0.25")
SOLI_RATE = Decimal("0.055")
SPARERPAUSCHBETRAG = Decimal("1000")


def _cents(amount: Decimal, rounding: str = ROUND_HALF_UP) -> Decimal:
    return amount.quantize(CENT, rounding=rounding)


class AssetClass(Enum):
    STOCK = "stock"
    EQUITY_ETF = "equity_etf"  # ≥ 51% equities

    @property
    def teilfreistellung(self) -> Decimal:
        return Decimal("0.30") if self is AssetClass.EQUITY_ETF else Decimal(0)


class Kind(Enum):
    BUY = "buy"
    SELL = "sell"
    DIVIDEND = "dividend"  # gross amount in `price`, quantity 1
    VORABPAUSCHALE = "vorabpauschale"  # amount in `price`, quantity 1


@dataclass(frozen=True)
class Transaction:
    on: date
    kind: Kind
    isin: str
    asset: AssetClass
    quantity: Decimal
    price: Decimal
    fee: Decimal

    @classmethod
    def buy(cls, on: date, isin: str, asset: AssetClass, quantity: Decimal,
            price: Decimal, fee: Decimal = Decimal(0)) -> Transaction:
        return cls(on, Kind.BUY, isin, asset, quantity, price, fee)

    @classmethod
    def sell(cls, on: date, isin: str, asset: AssetClass, quantity: Decimal,
             price: Decimal, fee: Decimal = Decimal(0)) -> Transaction:
        return cls(on, Kind.SELL, isin, asset, quantity, price, fee)

    @classmethod
    def dividend(cls, on: date, isin: str, asset: AssetClass, amount: Decimal) -> Transaction:
        return cls(on, Kind.DIVIDEND, isin, asset, Decimal(1), amount, Decimal(0))

    @classmethod
    def vorabpauschale(cls, on: date, isin: str, asset: AssetClass,
                       amount: Decimal) -> Transaction:
        """Deemed fund income as booked by the broker (usually early January)."""
        return cls(on, Kind.VORABPAUSCHALE, isin, asset, Decimal(1), amount, Decimal(0))


@dataclass(frozen=True)
class YearTax:
    year: int
    taxable: Decimal
    allowance_used: Decimal
    tax_due: Decimal
    stock_losses_carried: Decimal  # Aktienverlusttopf at year end
    general_losses_carried: Decimal  # allgemeiner Verlusttopf at year end


class TaxAssessment:
    def __init__(self, years: dict[int, YearTax]) -> None:
        self._years = years

    def year(self, year: int) -> YearTax:
        if year in self._years:
            return self._years[year]
        # Quiet years after the last activity keep the loss pots carried so far.
        last = self._years.get(max(self._years, default=year))
        stock, general = (last.stock_losses_carried, last.general_losses_carried) \
            if last and last.year < year else (ZERO, ZERO)
        return YearTax(year, ZERO, ZERO, ZERO, stock, general)


@dataclass(frozen=True)
class SaleSimulation:
    gain: Decimal  # before Teilfreistellung
    tax_due: Decimal  # extra tax for the sale's year
    net_proceeds: Decimal


@dataclass
class _Lot:
    quantity: Decimal
    cost: Decimal  # total, including the buy fee
    taxed_in_advance: Decimal = Decimal(0)  # Vorabpauschalen, deducted at sale


@dataclass
class _YearIncome:
    stock: Decimal = Decimal(0)  # stock sale gains and losses
    general: Decimal = Decimal(0)  # everything else, after Teilfreistellung


@dataclass
class _Ledger:
    lots: defaultdict[str, deque[_Lot]] = field(default_factory=lambda: defaultdict(deque))
    income: defaultdict[int, _YearIncome] = field(
        default_factory=lambda: defaultdict(_YearIncome))

    def book(self, tx: Transaction) -> Decimal:
        """Apply one transaction; return a sale's gain before Teilfreistellung, else 0."""
        lots = self.lots[tx.isin]
        if tx.kind is Kind.BUY:
            lots.append(_Lot(tx.quantity, tx.quantity * tx.price + tx.fee))
            return Decimal(0)

        if tx.kind is Kind.SELL:
            gain = tx.quantity * tx.price - tx.fee - self._consume_fifo(tx)
            if tx.asset is AssetClass.STOCK:
                self.income[tx.on.year].stock += gain
                return gain
        else:
            gain = tx.price
            if tx.kind is Kind.VORABPAUSCHALE:
                held = sum((lot.quantity for lot in lots), Decimal(0))
                if not held:
                    raise ValueError(f"{tx.on}: Vorabpauschale for {tx.isin}, which is not held")
                for lot in lots:
                    lot.taxed_in_advance += tx.price * lot.quantity / held

        self.income[tx.on.year].general += gain * (1 - tx.asset.teilfreistellung)
        return gain if tx.kind is Kind.SELL else Decimal(0)

    def _consume_fifo(self, tx: Transaction) -> Decimal:
        """Remove the sold quantity from the oldest lots; return its deductible basis."""
        lots, remaining, basis = self.lots[tx.isin], tx.quantity, Decimal(0)
        while remaining > 0:
            if not lots:
                raise ValueError(f"{tx.on}: selling {tx.quantity} of {tx.isin}, "
                                 f"more than held (missing buy?)")
            lot = lots[0]
            taken = min(remaining, lot.quantity)
            share = taken / lot.quantity
            cost, advance = lot.cost * share, lot.taxed_in_advance * share
            basis += cost + advance
            lot.cost -= cost
            lot.taxed_in_advance -= advance
            lot.quantity -= taken
            remaining -= taken
            if lot.quantity == 0:
                lots.popleft()
        return basis


def _ledger(transactions: Sequence[Transaction]) -> _Ledger:
    ledger = _Ledger()
    # Same-day buys first: export order within a day isn't reliable, and FIFO still
    # matches a same-day sell against older lots before the new one.
    for tx in sorted(transactions, key=lambda t: (t.on, t.kind is not Kind.BUY)):
        ledger.book(tx)
    return ledger


def assess(transactions: Sequence[Transaction]) -> TaxAssessment:
    income = _ledger(transactions).income
    years = {}
    stock_losses = general_losses = Decimal(0)
    for year in range(min(income, default=0), max(income, default=-1) + 1):
        # Stock losses only offset stock gains; general losses offset everything.
        stock = income[year].stock - stock_losses
        stock_losses = max(-stock, Decimal(0))
        total = max(stock, Decimal(0)) + income[year].general - general_losses
        general_losses = max(-total, Decimal(0))

        allowance_used = min(max(total, Decimal(0)), SPARERPAUSCHBETRAG)
        taxable = max(total - allowance_used, Decimal(0))
        kapest = _cents(taxable * KAPEST_RATE)
        soli = _cents(kapest * SOLI_RATE, ROUND_DOWN)
        years[year] = YearTax(year, _cents(taxable), _cents(allowance_used), kapest + soli,
                              _cents(stock_losses), _cents(general_losses))
    return TaxAssessment(years)


def simulate_sale(transactions: Sequence[Transaction], isin: str, quantity: Decimal,
                  price: Decimal, on: date, fee: Decimal = Decimal(0)) -> SaleSimulation:
    """What if I sell `quantity` of `isin` at `price` on `on`?"""
    history = [t for t in transactions if t.on <= on]
    asset = next((t.asset for t in history if t.isin == isin), None)
    if asset is None:
        raise ValueError(f"{isin} is not held on {on}")
    sale = Transaction.sell(on, isin, asset, quantity, price, fee)
    gain = _ledger(history).book(sale)

    before = assess(history).year(on.year).tax_due
    after = assess([*history, sale]).year(on.year).tax_due
    tax_due = after - before
    return SaleSimulation(_cents(gain), tax_due, _cents(quantity * price - fee - tax_due))
