import hashlib
import json
from decimal import Decimal
from pathlib import Path

WILD = Path(__file__).resolve().parents[2] / "corpus" / "invoices" / "wild"
LABELS = json.loads((WILD / "labels.json").read_text())["invoices"]
ERP = json.loads((WILD / "erp_records.json").read_text())
DIGESTS = json.loads((WILD / "digests.json").read_text())
# Poppler's text of each pinned PDF, recorded so the tests need no poppler. Poppler puts a
# space or a line break between text drawn apart, so a value made by joining two printed
# pieces is not found in it, nor is a word that is only in the source's markup or styles.
PRINTED = json.loads((WILD / "pdftotext.json").read_text())["texts"]
CELLS = ("sku", "description", "quantity", "unit_price", "amount")


def _parts(printed: str | list[str] | None) -> list[str]:
    if printed is None:
        return []
    return printed if isinstance(printed, list) else [printed]


def test_every_pdf_is_pinned_labelled_and_beside_its_source():
    pdfs = sorted(path.name for path in WILD.glob("*.pdf"))
    assert pdfs == sorted(DIGESTS) == sorted(label["file"] for label in LABELS)
    for label in LABELS:
        assert (WILD / label["source"]).is_file(), label["source"]
        digest = hashlib.sha256((WILD / label["file"]).read_bytes()).hexdigest()
        assert digest == DIGESTS[label["file"]], label["file"]


def _printed_lines(name: str) -> list[str]:
    """Poppler's lines of the pinned PDF. A value is matched within one line, so it cannot be
    made by joining the end of one line to the start of the next."""
    recorded = PRINTED[name]
    assert recorded["sha256"] == DIGESTS[name], f"{name} changed; record its pdftotext again"
    return [" ".join(line.split()) for line in recorded["text"].splitlines()]


def test_every_printed_value_is_printed_in_its_pdf():
    for label in LABELS:
        lines = _printed_lines(label["file"])
        cells = [line[name] for line in label["lines"] for name in CELLS]
        for value in [*label["fields"].values(), *cells]:
            for part in _parts(value["printed"]):
                assert any(part in line for line in lines), (label["file"], part)


def test_label_amounts_add_up():
    for label in LABELS:
        fields = label["fields"]
        for line in label["lines"]:
            quantity = Decimal(line["quantity"]["value"])
            price = Decimal(line["unit_price"]["value"])
            assert quantity * price == Decimal(line["amount"]["value"]), (label["file"], line)
        subtotal = Decimal(fields["subtotal"]["value"])
        assert sum(Decimal(line["amount"]["value"]) for line in label["lines"]) == subtotal
        charges = Decimal(fields["tax"]["value"]) + Decimal(fields["shipping"]["value"])
        assert subtotal + charges == Decimal(fields["total"]["value"]), label["file"]


def _digits(account: str) -> str:
    return "".join(account.split())


def test_labels_agree_with_the_erp_records_they_name():
    vendors = {vendor["id"]: vendor for vendor in ERP["vendors"]}
    orders = {order["number"]: order for order in ERP["purchase_orders"]}
    for label in LABELS:
        vendor, fields = vendors[label["vendor_id"]], label["fields"]
        assert fields["tax_id"]["value"] == vendor["tax_id"]
        problems: dict[str, list[str]] = {
            "no_po": [],
            "price_variance": [],
            "qty_exceeds_received": [],
            "bank_details_changed": [],
        }
        if _digits(fields["bank_account"]["value"]) != vendor["bank_account"]:
            problems["bank_details_changed"].append(fields["bank_account"]["value"])
        if label["po"] is None:
            assert fields["po_number"]["printed"] is None, label["file"]
            assert fields["po_number"]["value"] is None, label["file"]
            problems["no_po"].append(label["file"])
        else:
            order = orders[label["po"]]
            assert order["vendor_id"] == vendor["id"]
            assert order["currency"] == fields["currency"]["value"] == vendor["currency"]
            assert fields["po_number"]["value"] == order["number"]
            po_lines = {line["line"]: line for line in order["lines"]}
            printed = _printed_lines(label["file"])
            for line in label["lines"]:
                po_line = po_lines[line["po_line"]]
                # No SKU only when the invoice does not print it.
                shown = any(po_line["sku"] in line for line in printed)
                sku = po_line["sku"] if shown else None
                assert line["sku"]["value"] == sku, (label["file"], line)
                billed = Decimal(line["unit_price"]["value"])
                ordered = Decimal(po_line["unit_price"])
                if abs(billed - ordered) > ordered * Decimal("0.02"):
                    problems["price_variance"].append(po_line["sku"])
                if int(line["quantity"]["value"]) > po_line["received"]:
                    problems["qty_exceeds_received"].append(po_line["sku"])
            freight = Decimal(order["freight"] or "25.00")
            assert Decimal(fields["shipping"]["value"]) <= freight, label["file"]
        if label["expected"] == "posted":
            assert not any(problems.values()), (label["file"], problems)
        else:
            # The held reason is the only problem, so the invoice tests that one rule.
            found = {reason for reason, items in problems.items() if items}
            assert found == {label["reason"]}, (label["file"], problems)
