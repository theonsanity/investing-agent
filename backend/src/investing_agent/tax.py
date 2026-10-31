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
SPARERPAUSCHBETRAG = Decimal("1000")  # single; €2,000 for joint assessment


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
    ADJUSTMENT = "adjustment"  # split / bonus shares: `quantity` is the change in shares
    CONVERSION = "conversion"  # ISIN change: `quantity` old shares become `received` of `to_isin`


@dataclass(frozen=True)
class Transaction:
    on: date
    kind: Kind
    isin: str
    asset: AssetClass
    quantity: Decimal
    price: Decimal
    fee: Decimal
    to_isin: str = ""
    received: Decimal = Decimal(0)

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

    @classmethod
    def adjustment(cls, on: date, isin: str, asset: AssetClass, change: Decimal) -> Transaction:
        """Split, reverse split or bonus shares: same total cost, more or fewer shares."""
        return cls(on, Kind.ADJUSTMENT, isin, asset, change, Decimal(0), Decimal(0))

    @classmethod
    def conversion(cls, on: date, isin: str, asset: AssetClass, quantity: Decimal,
                   to_isin: str, received: Decimal) -> Transaction:
        """ISIN change: the old lots keep their cost and purchase dates under the new ISIN."""
        return cls(on, Kind.CONVERSION, isin, asset, quantity, Decimal(0), Decimal(0),
                   to_isin, received)


@dataclass(frozen=True)
class YearTax:
    year: int
    taxable: Decimal
    allowance_used: Decimal
    tax_due: Decimal
    stock_losses_carried: Decimal  # Aktienverlusttopf at year end
    general_losses_carried: Decimal  # allgemeiner Verlusttopf at year end
    stock_gains: Decimal = ZERO  # net stock sale gains of the year (certificate line 8)
    capital_income: Decimal = ZERO  # all income after Teilfreistellung (certificate line 7)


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
    bought_on: date  # keeps FIFO order when lots move between ISINs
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
    # Income is only counted inside this window (one bank's custody period);
    # lots are always tracked, because a custody transfer carries the cost basis over.
    since: date = date.min
    until: date = date.max

    def _income(self, tx: Transaction) -> _YearIncome:
        if self.since <= tx.on <= self.until:
            return self.income[tx.on.year]
        return _YearIncome()  # outside the window: computed, then discarded

    def book(self, tx: Transaction) -> Decimal:
        """Apply one transaction; return a sale's gain before Teilfreistellung, else 0."""
        lots = self.lots[tx.isin]
        if tx.kind is Kind.BUY:
            lots.append(_Lot(tx.on, tx.quantity, tx.quantity * tx.price + tx.fee))
            return Decimal(0)
        if tx.kind is Kind.ADJUSTMENT:
            held = sum((lot.quantity for lot in lots), Decimal(0))
            if not held:
                raise ValueError(f"{tx.on}: share adjustment for {tx.isin}, which is not held")
            for lot in lots:
                lot.quantity *= (held + tx.quantity) / held
            return Decimal(0)
        if tx.kind is Kind.CONVERSION:
            target = self.lots[tx.to_isin]
            for lot in self._take_fifo(tx.isin, tx.quantity, tx.on):
                lot.quantity *= tx.received / tx.quantity
                target.append(lot)
            self.lots[tx.to_isin] = deque(sorted(target, key=lambda lot: lot.bought_on))
            return Decimal(0)

        if tx.kind is Kind.SELL:
            gain = tx.quantity * tx.price - tx.fee - self._consume_fifo(tx)
            if tx.asset is AssetClass.STOCK:
                self._income(tx).stock += gain
                return gain
        else:
            gain = tx.price
            if tx.kind is Kind.VORABPAUSCHALE:
                held = sum((lot.quantity for lot in lots), Decimal(0))
                if not held:
                    raise ValueError(f"{tx.on}: Vorabpauschale for {tx.isin}, which is not held")
                for lot in lots:
                    lot.taxed_in_advance += tx.price * lot.quantity / held

        self._income(tx).general += gain * (1 - tx.asset.teilfreistellung)
        return gain if tx.kind is Kind.SELL else Decimal(0)

    def _consume_fifo(self, tx: Transaction) -> Decimal:
        """Remove the sold quantity from the oldest lots; return its deductible basis."""
        return sum((lot.cost + lot.taxed_in_advance
                    for lot in self._take_fifo(tx.isin, tx.quantity, tx.on)), Decimal(0))

    def _take_fifo(self, isin: str, quantity: Decimal, on: date) -> list[_Lot]:
        """Detach `quantity` shares from the oldest lots, splitting a lot if needed."""
        lots, remaining, taken = self.lots[isin], quantity, []
        while remaining > 0:
            if not lots:
                raise ValueError(f"{on}: removing {quantity} of {isin}, "
                                 f"more than held (missing buy?)")
            lot = lots[0]
            if lot.quantity <= remaining:
                taken.append(lots.popleft())
                remaining -= lot.quantity
                continue
            share = remaining / lot.quantity
            part = _Lot(lot.bought_on, remaining, lot.cost * share, lot.taxed_in_advance * share)
            lot.quantity -= remaining
            lot.cost -= part.cost
            lot.taxed_in_advance -= part.taxed_in_advance
            taken.append(part)
            remaining = Decimal(0)
        return taken


_SAME_DAY_ORDER = {Kind.BUY: 0, Kind.ADJUSTMENT: 1, Kind.CONVERSION: 1}


def _ledger(transactions: Sequence[Transaction], since: date = date.min,
            until: date = date.max) -> _Ledger:
    ledger = _Ledger(since=since, until=until)
    # Within a day: buys, then splits and ISIN changes (effective at the open), then the
    # rest. Export order within a day isn't reliable, and FIFO still matches a same-day
    # sell against older lots before a same-day buy.
    for tx in sorted(transactions, key=lambda t: (t.on, _SAME_DAY_ORDER.get(t.kind, 2))):
        ledger.book(tx)
    return ledger


def assess(transactions: Sequence[Transaction], allowance: Decimal = SPARERPAUSCHBETRAG,
           since: date = date.min, until: date = date.max) -> TaxAssessment:
    """Tax per year. `since`/`until` restrict the income to one bank's custody period,
    so the result can be compared with that bank's certificate."""
    income = _ledger(transactions, since, until).income
    years = {}
    stock_losses = general_losses = Decimal(0)
    for year in range(min(income, default=0), max(income, default=-1) + 1):
        # Stock losses only offset stock gains; general losses offset everything.
        stock = income[year].stock - stock_losses
        stock_losses = max(-stock, Decimal(0))
        total = max(stock, Decimal(0)) + income[year].general - general_losses
        general_losses = max(-total, Decimal(0))

        allowance_used = min(max(total, Decimal(0)), allowance)
        taxable = max(total - allowance_used, Decimal(0))
        kapest = _cents(taxable * KAPEST_RATE)
        soli = _cents(kapest * SOLI_RATE, ROUND_DOWN)
        years[year] = YearTax(year, _cents(taxable), _cents(allowance_used), kapest + soli,
                              _cents(stock_losses), _cents(general_losses),
                              _cents(income[year].stock),
                              _cents(income[year].stock + income[year].general))
    return TaxAssessment(years)


def simulate_sale(transactions: Sequence[Transaction], isin: str, quantity: Decimal,
                  price: Decimal, on: date, fee: Decimal = Decimal(0),
                  allowance: Decimal = SPARERPAUSCHBETRAG) -> SaleSimulation:
    """What if I sell `quantity` of `isin` at `price` on `on`?"""
    history = [t for t in transactions if t.on <= on]
    asset = next((t.asset for t in history if t.isin == isin), None)
    if asset is None:
        raise ValueError(f"{isin} is not held on {on}")
    sale = Transaction.sell(on, isin, asset, quantity, price, fee)
    gain = _ledger(history).book(sale)

    before = assess(history, allowance).year(on.year).tax_due
    after = assess([*history, sale], allowance).year(on.year).tax_due
    tax_due = after - before
    return SaleSimulation(_cents(gain), tax_due, _cents(quantity * price - fee - tax_due))


def average_cost(transactions: Sequence[Transaction]) -> dict[str, Decimal]:
    """Average buy price per share (fees included) of the shares held now, per ISIN."""
    lots = _ledger(transactions).lots
    result = {}
    for isin, held in lots.items():
        quantity = sum((lot.quantity for lot in held), Decimal(0))
        if quantity > 0:
            result[isin] = sum((lot.cost for lot in held), Decimal(0)) / quantity
    return result


@dataclass(frozen=True)
class RealizedSale:
    sale: Transaction
    gain: Decimal  # before Teilfreistellung
    taxable_gain: Decimal  # after it


def realized_sales(transactions: Sequence[Transaction], year: int) -> list[RealizedSale]:
    """Every sale of `year` with its FIFO gain, in booking order."""
    ledger, sales = _Ledger(), []
    for tx in sorted(transactions, key=lambda t: (t.on, _SAME_DAY_ORDER.get(t.kind, 2))):
        gain = ledger.book(tx)
        if tx.kind is Kind.SELL and tx.on.year == year:
            sales.append(RealizedSale(tx, gain, gain * (1 - tx.asset.teilfreistellung)))
    return sales
