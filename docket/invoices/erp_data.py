"""The demo ERP's shipped records: vendors, purchase orders, receipts and bill history.

Docket only reads these. The generator builds invoices against them, and the controls check
invoices against them.
"""

import csv
import json
from datetime import date
from decimal import Decimal
from functools import cached_property
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

ROOT = Path("config/erp")


class Vendor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    legal_name: str
    aliases: list[str]
    tax_id: str
    remit_to: str
    currency: Literal["USD", "EUR"]
    locale: str
    terms: str
    bank_account: str
    # The buyer's own number at this vendor, as the vendor prints it, and the vendor's phone.
    # The totals guard explains the customer number only by equality with this record, and a
    # phone with no phone label only as words of this record.
    customer_number: str | None = None
    phone: str | None = None

    @property
    def net_days(self) -> int:
        return int(self.terms.removeprefix("Net "))


class OrderLine(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    line: int
    sku: str
    description: str
    unit_price: Decimal
    quantity: int


class PurchaseOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    number: str
    vendor_id: str
    currency: Literal["USD", "EUR"]
    status: Literal["open", "closed"]
    freight: Decimal | None
    lines: list[OrderLine]


class Receipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    po: str
    line: int
    quantity: int
    date: date


class BillLine(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    po_line: int
    quantity: int
    unit_price: Decimal
    amount: Decimal


class Bill(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    vendor_id: str
    invoice_number: str
    invoice_date: date
    po: str
    currency: Literal["USD", "EUR"]
    lines: list[BillLine]
    subtotal: Decimal
    tax: Decimal
    shipping: Decimal
    total: Decimal


class Buyer(BaseModel):
    """The buying company's own name and addresses, each address on one line. Invoices print
    them in their bill-to and ship-to blocks, so the totals guard accepts their words."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str
    addresses: list[str]


class ErpData(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    vendors: list[Vendor]
    purchase_orders: list[PurchaseOrder]
    receipts: list[Receipt]
    bills: list[Bill]
    # Without it the totals guard explains fewer words, so fewer totals reach checked.
    buyer: Buyer | None = None

    @cached_property
    def _vendors(self) -> dict[str, Vendor]:
        return {vendor.id: vendor for vendor in self.vendors}

    @cached_property
    def _orders(self) -> dict[str, PurchaseOrder]:
        return {order.number: order for order in self.purchase_orders}

    def vendor(self, vendor_id: str) -> Vendor:
        return self._vendors[vendor_id]

    def order(self, number: str) -> PurchaseOrder:
        return self._orders[number]

    def received(self, po: str, line: int) -> int:
        return sum(r.quantity for r in self.receipts if r.po == po and r.line == line)

    def billed(self, po: str, line: int) -> int:
        return sum(
            item.quantity
            for bill in self.bills
            if bill.po == po
            for item in bill.lines
            if item.po_line == line
        )

    def open_to_bill(self, po: str, line: int) -> int:
        return self.received(po, line) - self.billed(po, line)


def load_erp(root: Path = ROOT) -> ErpData:
    with (root / "vendors.csv").open(newline="") as handle:
        vendors = [
            Vendor.model_validate(
                row
                | {"aliases": row["aliases"].split("|") if row["aliases"] else []}
                | {key: row.get(key) or None for key in ("customer_number", "phone")}
            )
            for row in csv.DictReader(handle)
        ]
    with (root / "receipts.csv").open(newline="") as handle:
        receipts = [Receipt.model_validate(row) for row in csv.DictReader(handle)]
    buyer = root / "buyer.json"
    return ErpData(
        vendors=vendors,
        purchase_orders=json.loads((root / "purchase_orders.json").read_text()),
        receipts=receipts,
        bills=json.loads((root / "bill_history.json").read_text()),
        buyer=Buyer.model_validate_json(buyer.read_text()) if buyer.exists() else None,
    )
