import difflib
import json
import re
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from docket.invoices.corpus import MIX, generate, normalize_number
from docket.invoices.erp_data import ErpData, load_erp

ROOT = Path("corpus/invoices")
SEEDS = sorted(int(path.name.removeprefix("seed-")) for path in ROOT.glob("seed-*"))
ERP = load_erp()


def _labels(seed: int) -> dict:
    return json.loads((ROOT / f"seed-{seed}" / "labels.json").read_text())


def test_both_seeds_are_committed():
    assert SEEDS == [21, 23]


@pytest.mark.parametrize("seed", SEEDS)
def test_regenerating_a_seed_reproduces_its_digests_and_labels(seed, tmp_path):
    generate(seed, tmp_path, ERP)
    folder = ROOT / f"seed-{seed}"
    assert (tmp_path / "digests.json").read_text() == (folder / "digests.json").read_text()
    assert (tmp_path / "labels.json").read_text() == (folder / "labels.json").read_text()


@pytest.mark.parametrize("seed", SEEDS)
def test_seed_has_the_planned_mix(seed):
    invoices = _labels(seed)["invoices"]
    assert Counter(invoice["case"] for invoice in invoices) == {case: n for case, n, _ in MIX}
    assert Counter(invoice["expected"] for invoice in invoices) == {"posted": 80, "held": 80}


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def first_failure(invoice: dict, erp: ErpData, as_of: date) -> str | None:
    """The plan's controls 1 to 14, in order, on the gold values: the reason an invoice
    should be held for, or None when it should post. A test oracle, not the controls."""
    fields = {name: gold["value"] for name, gold in invoice["fields"].items()}
    if invoice["scanned"]:
        return "no_text_layer"
    if any(gold.get("labelled") is False for gold in invoice["fields"].values()):
        return "fields_missing"
    lines = invoice["lines"]
    amounts = [Decimal(line["amount"]["value"]) for line in lines]
    for line, amount in zip(lines, amounts, strict=True):
        if Decimal(line["quantity"]["value"]) * Decimal(line["unit_price"]["value"]) != amount:
            return "totals_dont_add_up"
    subtotal = Decimal(fields["subtotal"])
    charges = sum(Decimal(fields[name] or 0) for name in ("tax", "shipping"))
    if sum(amounts) != subtotal or subtotal + charges != Decimal(fields["total"]):
        return "totals_dont_add_up"
    if invoice["vendor_id"] is None:
        return "vendor_unknown"
    vendor = erp.vendor(invoice["vendor_id"])
    names = [vendor.legal_name, *vendor.aliases]
    signals = [
        fields["tax_id"] == vendor.tax_id,
        any(
            difflib.SequenceMatcher(None, _key(fields["vendor_name"]), _key(name)).ratio() >= 0.9
            for name in names
        ),
        _key(fields["remit_to"]) == _key(vendor.remit_to),
    ]
    if sum(signals) < 2:
        return "vendor_uncertain"
    if fields["bank_account"] and fields["bank_account"] != vendor.bank_account:
        return "bank_details_changed"
    total = Decimal(fields["total"])
    invoice_date = date.fromisoformat(fields["invoice_date"])
    history = [bill for bill in erp.bills if bill.vendor_id == vendor.id]
    number = normalize_number(fields["invoice_number"])
    if any(normalize_number(bill.invoice_number) == number for bill in history):
        return "duplicate"
    if any(
        bill.total == total and abs((bill.invoice_date - invoice_date).days) <= 14
        for bill in history
    ):
        return "possible_duplicate"
    if fields["po_number"] is None:
        return "no_po"
    orders = {order.number: order for order in erp.purchase_orders}
    order = orders.get(fields["po_number"])
    if order is None:
        return "po_unknown"
    if order.vendor_id != vendor.id:
        return "po_other_vendor"
    if order.status == "closed":
        return "po_closed"
    if fields["currency"] != order.currency:
        return "currency_mismatch"
    by_line = {line.line: line for line in order.lines}
    for line in lines:
        po_line = by_line.get(line["po_line"])
        if po_line is None or line["sku"]["value"] not in (None, po_line.sku):
            return "line_not_on_po"
    for line in lines:
        po_line = by_line[line["po_line"]]
        price = Decimal(line["unit_price"]["value"])
        quantity = int(line["quantity"]["value"])
        if abs(price - po_line.unit_price) > po_line.unit_price * Decimal("0.02") or (
            (price - po_line.unit_price) * quantity > 50
        ):
            return "price_variance"
    for line in lines:
        if int(line["quantity"]["value"]) > erp.open_to_bill(order.number, line["po_line"]):
            return "qty_exceeds_received"
    if Decimal(fields["shipping"] or 0) > (order.freight or Decimal(25)):
        return "unplanned_freight"
    if invoice_date > as_of or invoice_date < as_of - timedelta(days=365):
        return "date_out_of_range"
    if total >= 10000:
        return "needs_approval"
    return None


@pytest.mark.parametrize("seed", SEEDS)
def test_each_invoice_is_held_for_its_reason_and_only_first_by_it(seed):
    labels = _labels(seed)
    as_of = date.fromisoformat(labels["as_of"])
    wrong = [
        (invoice["file"], invoice["reason"], first_failure(invoice, ERP, as_of))
        for invoice in labels["invoices"]
        if first_failure(invoice, ERP, as_of) != invoice["reason"]
    ]
    assert wrong == []


@pytest.mark.parametrize("seed", SEEDS)
def test_every_printed_value_has_a_gold_box(seed):
    for invoice in _labels(seed)["invoices"]:
        golds = list(invoice["fields"].values()) + [
            cell for line in invoice["lines"] for cell in line.values() if isinstance(cell, dict)
        ]
        for gold in golds:
            if gold.get("printed") is not None and gold is not invoice["fields"]["currency"]:
                assert gold.get("boxes"), (invoice["file"], gold)
