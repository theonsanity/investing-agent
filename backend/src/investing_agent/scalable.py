"""Parser for Scalable Capital broker transaction exports (CSV)."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal, InvalidOperation

from investing_agent.tax import AssetClass, Transaction

# Until instrument types come from the Xetra list: fund ISINs (IE/LU) named like an ETF.
_ETF_WORDS = ("ETF", "UCITS", "MSCI", "S&P 500", "iShares", "Xtrackers", "SPDR", "Vanguard",
              "Invesco", "Amundi", "Lyxor", "WisdomTree", "VanEck", "(Acc)", "(Dist)")


@dataclass(frozen=True)
class BrokerRow:
    reference: str
    on: date
    at: time
    type: str
    isin: str
    name: str
    shares: Decimal
    price: Decimal
    amount: Decimal
    fee: Decimal
    tax: Decimal


    @property
    def share_change(self) -> Decimal:
        """Signed change in the position: sells are exported with positive shares."""
        return -self.shares if self.type == "Sell" else self.shares


@dataclass(frozen=True)
class Rejected:
    line: int
    reason: str


@dataclass(frozen=True)
class ParsedExport:
    rows: list[BrokerRow]
    ignored: int  # cancelled or rejected orders
    rejected: list[Rejected]
    unknown_types: dict[str, int]  # stored, but neither holdings nor tax understand them yet


COLUMNS = {"date", "time", "status", "reference", "description", "assetType", "type", "isin",
           "shares", "price", "amount", "fee", "tax", "currency"}
POSITION_TYPES = ("Buy", "Sell", "Security transfer", "Corporate action")
CASH_TYPES = ("Deposit", "Withdrawal", "Fee", "Taxes", "Cash Transfer In", "Cash Transfer Out")
INCOME_TYPES = ("Distribution", "Interest")
# Cash paid for an IPO subscription; the shares arrive later as corporate action rows.
IPO_TYPES = ("IPO",)
KNOWN_TYPES = (*POSITION_TYPES, *CASH_TYPES, *INCOME_TYPES, *IPO_TYPES)
# Money entering or leaving the broker account. The 2026 cash transfers move money to and
# from another account (they don't net to zero), so they count like deposits/withdrawals.
FLOW_TYPES = ("Deposit", "Withdrawal", "Cash Transfer In", "Cash Transfer Out")
# Moves between the broker account and the Scalable savings account.
TRANSFER_TYPES = ("Cash Transfer In", "Cash Transfer Out")


def _number(text: str) -> Decimal:
    """German format: '1.000,99' → 1000.99; empty → 0."""
    return Decimal(text.replace(".", "").replace(",", ".")) if text.strip() else Decimal(0)


def parse(content: bytes) -> ParsedExport:
    """Raises ValueError when the file is not a Scalable broker export."""
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")), delimiter=";")
    missing = COLUMNS - set(reader.fieldnames or ())
    if missing:
        raise ValueError(f"not a Scalable Capital export, missing columns: {sorted(missing)}")
    rows, rejected, ignored = [], [], 0
    unknown: dict[str, int] = {}
    for line, raw in enumerate(reader, start=2):
        if raw["status"] != "Executed":
            ignored += 1
            continue
        try:
            rows.append(BrokerRow(
                reference=raw["reference"], on=date.fromisoformat(raw["date"]),
                at=time.fromisoformat(raw["time"]), type=raw["type"], isin=raw["isin"],
                name=raw["description"], shares=_number(raw["shares"]),
                price=_number(raw["price"]), amount=_number(raw["amount"]),
                fee=_number(raw["fee"]), tax=_number(raw["tax"]),
            ))
        except (ValueError, InvalidOperation, KeyError, TypeError) as error:
            rejected.append(Rejected(line, f"{type(error).__name__}: {error}"))
            continue
        if raw["type"] not in KNOWN_TYPES:
            unknown[raw["type"]] = unknown.get(raw["type"], 0) + 1
    return ParsedExport(rows, ignored, rejected, unknown)


def asset_class(isin: str, name: str) -> AssetClass:
    if isin[:2] in ("IE", "LU") and any(w.lower() in name.lower() for w in _ETF_WORDS):
        return AssetClass.EQUITY_ETF
    return AssetClass.STOCK


def tax_transactions(rows: list[BrokerRow]) -> list[Transaction]:
    """Scalable rows → tax engine events. `amount` is gross for trades, net for distributions."""
    names = {row.isin: row.name for row in rows}
    events = []
    for row in rows:
        asset = asset_class(row.isin, names[row.isin])
        if row.type == "Buy":
            events.append(Transaction.buy(row.on, row.isin, asset, row.shares, row.price, row.fee))
        elif row.type == "Sell":
            events.append(Transaction.sell(row.on, row.isin, asset, row.shares, row.price,
                                           row.fee))
        elif row.type in INCOME_TYPES:  # paid out after tax: gross = amount + tax
            events.append(Transaction.dividend(row.on, row.isin, asset, row.amount + row.tax))
    events += _corporate_actions([r for r in rows if r.type == "Corporate action"], names)
    return events


def _corporate_actions(rows: list[BrokerRow], names: dict[str, str]) -> list[Transaction]:
    """Same-day corporate action rows net out per ISIN: one ISIN shrinking while another
    grows is an ISIN change; a single ISIN changing is a split or bonus shares.
    Security transfers are not tax events and are skipped entirely."""
    by_day: dict[date, dict[str, Decimal]] = {}
    for row in rows:
        change = by_day.setdefault(row.on, {})
        change[row.isin] = change.get(row.isin, Decimal(0)) + row.shares
    events = []
    for on, change in by_day.items():
        moved = {isin: delta for isin, delta in change.items() if delta}
        out = [i for i, d in moved.items() if d < 0]
        into = [i for i, d in moved.items() if d > 0]
        if len(out) == 1 and len(into) == 1:
            old, new = out[0], into[0]
            events.append(Transaction.conversion(on, old, asset_class(old, names[old]),
                                                 -moved[old], new, moved[new]))
        else:
            events += [Transaction.adjustment(on, isin, asset_class(isin, names[isin]), delta)
                       for isin, delta in moved.items()]
    return events


@dataclass(frozen=True)
class Holding:
    isin: str
    name: str
    quantity: Decimal
    asset: AssetClass


def without_round_trip_transfers(rows: list[BrokerRow]) -> list[BrokerRow]:
    """Drop custody transfers that net to zero per ISIN (out of one bank, into the next),
    so the days in between don't look like the position was closed and reopened."""
    net: dict[str, Decimal] = {}
    for row in rows:
        if row.type == "Security transfer":
            net[row.isin] = net.get(row.isin, Decimal(0)) + row.shares
    return [r for r in rows if not (r.type == "Security transfer" and net[r.isin] == 0)]


def holdings(rows: list[BrokerRow], on: date = date.max) -> list[Holding]:
    """Open positions on `on`, from buys, sells, transfers and corporate actions."""
    quantity: dict[str, Decimal] = {}
    for row in without_round_trip_transfers(rows):
        if row.type in POSITION_TYPES and row.on <= on:
            quantity[row.isin] = quantity.get(row.isin, Decimal(0)) + row.share_change
    names = readable_names(rows)
    return [Holding(isin, names[isin], q, asset_class(isin, names[isin]))
            for isin, q in sorted(quantity.items()) if q > 0]


def readable_names(rows: list[BrokerRow]) -> dict[str, str]:
    """Latest real name per ISIN. Scalable books a new ISIN after a corporate action with
    the ISIN itself as its description, so it inherits the name of the ISIN it replaced."""
    names: dict[str, str] = {}
    for row in rows:
        if row.name and row.name != row.isin:
            names[row.isin] = row.name
    for row in rows:
        if row.isin not in names and row.type == "Corporate action":
            replaced = [r.isin for r in rows if r.type == "Corporate action" and r.on == row.on
                        and r.isin != row.isin and r.isin in names]
            names[row.isin] = names[replaced[0]] if replaced else row.isin
    for row in rows:
        names.setdefault(row.isin, row.name or row.isin)
    return names


@dataclass(frozen=True)
class MovedOut:
    """Money that left the broker account, shown for information; no figure counts it."""
    transferred: Decimal  # net of cash transfers out and in (to another Scalable account)
    withdrawn: Decimal  # withdrawals to the bank


def moved_out(rows: list[BrokerRow], as_of: date) -> MovedOut:
    upto = [r for r in rows if r.on <= as_of]
    return MovedOut(
        transferred=-sum((r.amount for r in upto
                          if r.type in ("Cash Transfer In", "Cash Transfer Out")), Decimal(0)),
        withdrawn=-sum((r.amount for r in upto if r.type == "Withdrawal"), Decimal(0)))


def cash_change(row: BrokerRow) -> Decimal:
    """Effect on the broker account's cash: trades are gross with fee and tax separate,
    income is paid out after tax, cash rows are signed."""
    if row.type == "Buy":
        return row.amount - row.fee
    if row.type == "Sell":
        return row.amount - row.fee - row.tax
    if row.type in (*CASH_TYPES, *INCOME_TYPES, *IPO_TYPES):
        return row.amount
    return Decimal(0)
