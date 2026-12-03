from datetime import date
from decimal import Decimal
from random import Random
from uuid import UUID

from docket.invoices.controls import load_policy, normalize_number
from docket.invoices.corpus import NAME_VARIANTS, Invoice, Line, _cents, _draft
from docket.invoices.layouts import LAYOUTS, draw
from docket.invoices.lookup import ShippedErp

LABELS = {
    "clean": "Matches its PO",
    "price_over_tolerance": "Price 4% over the PO",
    "qty_over_received": "Billed for more than arrived",
    "duplicate": "Same invoice sent twice",
    "bank_details_changed": "Bank details changed",
    "scanned": "Scanned paper invoice",
    "vendor_name_variant": "Vendor's name spelled differently",
    "multi_page": "Two pages of line items",
    "euro": "In euros",
}


def sample_pdf(case: str, reference: UUID, today: date, lookup: ShippedErp) -> bytes:
    policy = load_policy()
    rng = Random(reference.int)
    orders = [
        order
        for order in lookup.data.purchase_orders
        if order.status == "open"
        and order.number.startswith("PO-25")
        and order.currency == ("EUR" if case == "euro" else "USD")
    ]
    rng.shuffle(orders)
    for order in orders:
        vendor = lookup.data.vendor(order.vendor_id)
        spelling = NAME_VARIANTS.get(vendor.id)
        if case == "vendor_name_variant" and (not spelling or spelling == vendor.legal_name):
            continue
        history = [bill for bill in lookup.data.bills if bill.vendor_id == vendor.id]
        if case == "duplicate" and not history:
            continue
        available = [(line, lookup.open_to_bill(order.number, line.line)) for line in order.lines]
        if case == "multi_page":
            if len(available) < 35 or any(open_qty < 1 for _, open_qty in available):
                continue
            selected = available
        else:
            selected = [(line, open_qty) for line, open_qty in available if open_qty > 0]
            if case == "price_over_tolerance":
                selected = [(line, qty) for line, qty in selected if line.unit_price >= 1]
            rng.shuffle(selected)

        bills = lookup.bills(vendor.id)
        numbers = {normalize_number(bill.invoice_number) for bill in bills}
        totals = {
            bill.total
            for bill in bills
            if abs((bill.invoice_date - today).days) <= policy.possible_duplicate_days
        }
        number = f"INV-{rng.randrange(10**17, 10**18)}"
        while normalize_number(number) in numbers:
            number = f"INV-{rng.randrange(10**17, 10**18)}"
        if case == "duplicate":
            number = rng.choice(history).invoice_number
        groups = [selected] if case == "multi_page" else [[item] for item in selected]
        for group in groups:
            lines = []
            for line, open_qty in group:
                qty = open_qty + rng.randint(1, 5) if case == "qty_over_received" else 1
                price = (
                    _cents(line.unit_price * Decimal("1.04"))
                    if (case == "price_over_tolerance")
                    else line.unit_price
                )
                lines.append(
                    Line(line.line, line.sku, line.description, qty, price, _cents(price * qty))
                )
            subtotal = sum((line.amount for line in lines), Decimal(0))
            freight = order.freight if order.freight is not None else policy.freight_without_po_line
            # Two real invoices for the same total near each other are held by control 6.
            # Vary freight within the PO's allowance so repeated samples stay eligible.
            for cents in range(int(freight * 100) + 1):
                shipping = Decimal(cents).scaleb(-2)
                total = subtotal + shipping
                if total >= policy.approval_limit:
                    break
                if total in totals:
                    continue
                invoice = Invoice(
                    case,
                    None,
                    vendor,
                    spelling if case == "vendor_name_variant" and spelling else vendor.legal_name,
                    vendor.tax_id,
                    vendor.remit_to,
                    vendor.locale,
                    vendor.currency,
                    number,
                    today,
                    None,
                    order.number,
                    lines,
                    shipping=shipping,
                    bank_account="999988887777" if case == "bank_details_changed" else None,
                    scanned=case == "scanned",
                )
                layout = LAYOUTS["A"]
                draft, _ = _draft(invoice, layout)
                draft.reference = str(reference)
                return draw(layout, draft).pdf
    raise ValueError("No open purchase order fits the sample")
