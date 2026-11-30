"""ErpLookup: the one interface through which the controls read the ERP.

An adapter for a real ERP implements the same five calls. ShippedErp answers them from the demo
ERP's shipped records, plus any bills posted since (a sandbox's own bills, from PR 4 on).
"""

from collections.abc import Sequence
from typing import Protocol

from docket.invoices.erp_data import Bill, ErpData, PurchaseOrder, Vendor


class ErpLookup(Protocol):
    def vendors(self) -> Sequence[Vendor]:
        """Every vendor the control may match an invoice to."""
        ...

    def purchase_order(self, number: str) -> PurchaseOrder | None: ...

    def purchase_orders(self, vendor_id: str) -> Sequence[PurchaseOrder]:
        """The vendor's purchase orders, open or closed."""
        ...

    def open_to_bill(self, po: str, line: int) -> int:
        """Received minus billed on one PO line."""
        ...

    def bills(self, vendor_id: str) -> Sequence[Bill]:
        """The vendor's bills already posted: shipped history and later postings."""
        ...


class ShippedErp:
    def __init__(self, data: ErpData, posted: Sequence[Bill] = ()):
        self.data = data
        self.posted = list(posted)
        self._orders = {order.number: order for order in data.purchase_orders}

    def vendors(self) -> Sequence[Vendor]:
        return self.data.vendors

    def purchase_order(self, number: str) -> PurchaseOrder | None:
        return self._orders.get(number)

    def purchase_orders(self, vendor_id: str) -> Sequence[PurchaseOrder]:
        return [order for order in self.data.purchase_orders if order.vendor_id == vendor_id]

    def open_to_bill(self, po: str, line: int) -> int:
        billed = sum(
            item.quantity
            for bill in self.posted
            if bill.po == po
            for item in bill.lines
            if item.po_line == line
        )
        return self.data.open_to_bill(po, line) - billed

    def bills(self, vendor_id: str) -> Sequence[Bill]:
        return [bill for bill in [*self.data.bills, *self.posted] if bill.vendor_id == vendor_id]
