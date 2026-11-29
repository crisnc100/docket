import hashlib
import html
import json
import re
import zipfile
from decimal import Decimal
from pathlib import Path

WILD = Path(__file__).resolve().parents[2] / "corpus" / "invoices" / "wild"
LABELS = json.loads((WILD / "labels.json").read_text())["invoices"]
ERP = json.loads((WILD / "erp_records.json").read_text())
DIGESTS = json.loads((WILD / "digests.json").read_text())
CELLS = ("sku", "description", "quantity", "unit_price", "amount")


def _parts(printed: str | list[str] | None) -> list[str]:
    if printed is None:
        return []
    return printed if isinstance(printed, list) else [printed]


def _source_text(name: str) -> str:
    path = WILD / name
    if name.endswith(".docx"):
        with zipfile.ZipFile(path) as archive:
            raw = archive.read("word/document.xml").decode()
    else:
        raw = path.read_text()
    if name.endswith(".rtf"):
        raw = re.sub(r"\\[a-z]+-?\d* ?|[{}]", " ", raw)
    else:
        # Word and ODF split one word over several runs, so only tags that end a paragraph,
        # cell or tab become a space; the rest close up.
        raw = re.sub(r"<(?:text:tab|w:tab|w:br|text:line-break)\b[^>]*>", " ", raw)
        raw = re.sub(r"</(?:text:p|w:p|td|th|tr|div|p|h1|h2|h3|dd|dt)>|<br>", " ", raw)
        raw = html.unescape(re.sub(r"<[^>]+>", "", raw))
    return " ".join(raw.split())


def test_every_pdf_is_pinned_labelled_and_beside_its_source():
    pdfs = sorted(path.name for path in WILD.glob("*.pdf"))
    assert pdfs == sorted(DIGESTS) == sorted(label["file"] for label in LABELS)
    for label in LABELS:
        assert (WILD / label["source"]).is_file(), label["source"]
        digest = hashlib.sha256((WILD / label["file"]).read_bytes()).hexdigest()
        assert digest == DIGESTS[label["file"]], label["file"]


def test_every_printed_value_is_in_its_source():
    for label in LABELS:
        text = _source_text(label["source"])
        cells = [line[name] for line in label["lines"] for name in CELLS]
        for value in [*label["fields"].values(), *cells]:
            for part in _parts(value["printed"]):
                assert part in text, (label["file"], part)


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
            for line in label["lines"]:
                po_line = po_lines[line["po_line"]]
                assert line["sku"]["value"] in (None, po_line["sku"]), (label["file"], line)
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
