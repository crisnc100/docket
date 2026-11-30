import csv
import json
from decimal import Decimal
from pathlib import Path

from docket.invoices.erp_data import load_erp

ERP = load_erp()
WILD = json.loads(Path("corpus/invoices/wild/erp_records.json").read_text())


def test_seed_has_the_planned_size():
    assert len(ERP.vendors) == 12
    assert sum(vendor.currency == "EUR" for vendor in ERP.vendors) == 2
    assert 35 <= len(ERP.purchase_orders) <= 45
    assert len(ERP.bills) == 30
    assert len({vendor.id for vendor in ERP.vendors}) == 12
    assert len({order.number for order in ERP.purchase_orders}) == len(ERP.purchase_orders)


def test_seed_holds_every_record_the_wild_set_names():
    for record in WILD["vendors"]:
        vendor = ERP.vendor(record["id"])
        for key in ("legal_name", "tax_id", "remit_to", "currency", "locale", "terms"):
            assert getattr(vendor, key) == record[key], (record["id"], key)
        for key in ("customer_number", "phone"):
            assert getattr(vendor, key) == record.get(key), (record["id"], key)
        assert vendor.bank_account == record["bank_account"]
    for record in WILD["purchase_orders"]:
        order = ERP.order(record["number"])
        assert (order.vendor_id, order.currency, order.status) == (
            record["vendor_id"],
            record["currency"],
            record["status"],
        )
        assert order.freight == (Decimal(record["freight"]) if record["freight"] else None)
        for line, wanted in zip(order.lines, record["lines"], strict=True):
            assert (line.line, line.sku, line.unit_price, line.quantity) == (
                wanted["line"],
                wanted["sku"],
                Decimal(wanted["unit_price"]),
                wanted["ordered"],
            )
            assert ERP.open_to_bill(order.number, line.line) == wanted["received"]


def test_some_orders_are_only_partly_received():
    partial = [
        order.number
        for order in ERP.purchase_orders
        if any(ERP.received(order.number, line.line) < line.quantity for line in order.lines)
    ]
    assert partial


def test_bill_history_adds_up_and_points_at_real_po_lines():
    for bill in ERP.bills:
        order = ERP.order(bill.po)
        assert order.vendor_id == bill.vendor_id
        lines = {line.line: line for line in order.lines}
        for item in bill.lines:
            assert item.unit_price == lines[item.po_line].unit_price
            assert item.amount == item.unit_price * item.quantity
        assert sum(item.amount for item in bill.lines) == bill.subtotal
        assert bill.subtotal + bill.tax + bill.shipping == bill.total


def test_history_never_bills_more_than_was_received():
    for order in ERP.purchase_orders:
        for line in order.lines:
            assert ERP.open_to_bill(order.number, line.line) >= 0


def test_a_vendors_file_without_the_customer_number_or_phone_columns_still_loads(tmp_path):
    root = Path("config/erp")
    for name in ("purchase_orders.json", "receipts.csv", "bill_history.json", "buyer.json"):
        (tmp_path / name).write_bytes((root / name).read_bytes())
    rows = list(csv.DictReader((root / "vendors.csv").open(newline="")))
    old = [key for key in rows[0] if key not in ("customer_number", "phone")]
    with (tmp_path / "vendors.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, old, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    assert "customer_number" not in (tmp_path / "vendors.csv").read_text().splitlines()[0]
    vendors = load_erp(tmp_path).vendors
    assert [vendor.id for vendor in vendors] == [vendor.id for vendor in ERP.vendors]
    assert all(vendor.customer_number is None and vendor.phone is None for vendor in vendors)
    assert vendors[0].tax_id == ERP.vendors[0].tax_id
