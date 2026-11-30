import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from typer.testing import CliRunner

from docket.cli import app
from docket.invoices.erp_data import load_erp
from docket.invoices.reader import (
    BY_POSITION_TOTAL,
    Level,
    checked_by_arithmetic,
    parse_amount,
    parse_date,
    parse_quantity,
    read_invoice,
)
from tests.invoices.pdfs import build, page

SEED = Path("corpus/invoices/seed-21")
LABELS = {item["file"]: item for item in json.loads((SEED / "labels.json").read_text())["invoices"]}
ERP = load_erp()


def _first(case: str, **match) -> tuple[Path, dict]:
    for name, label in LABELS.items():
        if label["case"] == case and all(label[key] == value for key, value in match.items()):
            return SEED / name, label
    raise AssertionError(f"no {case} invoice matching {match}")


@pytest.mark.parametrize(
    "text,value",
    [
        ("1.234,56", "1234.56"),
        ("1,234.56", "1234.56"),
        ("7.984,40 €", "7984.40"),
        ("$3,656.90", "3656.90"),
        ("EUR 12,00", "12.00"),
        ("1 234,56", "1234.56"),
        ("284", "284.00"),
    ],
)
def test_amounts_read_in_either_number_format(text, value):
    assert parse_amount(text) == Decimal(value)


@pytest.mark.parametrize("text", ["(7.25%)", "12,5", "1,23,45.00", "Net 30", "2026-11-03"])
def test_text_that_is_not_an_amount_is_refused(text):
    assert parse_amount(text) is None


def test_quantities_take_thousands_separators_in_either_format():
    assert parse_quantity("1,000") == parse_quantity("1.000") == Decimal(1000)
    assert parse_quantity("2.5") == Decimal("2.5")


def test_a_eur_invoice_reads_european_amounts():
    path, label = _first("euro")
    assert "." in label["fields"]["subtotal"]["printed"]
    assert "," in label["fields"]["subtotal"]["printed"]
    reading = read_invoice(path, ERP)
    assert reading.fields["subtotal"].value == label["fields"]["subtotal"]["value"]
    assert reading.fields["total"].level == Level.CHECKED
    assert reading.fields["currency"].value == "EUR"


def test_an_ambiguous_date_waits_for_the_vendors_locale():
    assert parse_date("11/04/2026", None) == (None, True)
    assert parse_date("11/04/2026", "en-US") == (date(2026, 11, 4), False)
    assert parse_date("11.04.2026", "de-DE") == (date(2026, 4, 11), False)
    # A day above 12 settles it with no locale.
    assert parse_date("28.11.2026", None) == (date(2026, 11, 28), False)
    assert parse_date("November 3, 2026", None) == (date(2026, 11, 3), False)
    assert parse_date("14-Nov-2026", None) == (date(2026, 11, 14), False)


def test_an_unknown_vendors_ambiguous_date_stays_unresolved():
    content = b"BT /F1 12 Tf 72 700 Td (Invoice Date   11/04/2026) Tj ET"
    reading = read_invoice(build([page(content)]), ERP)
    found = reading.fields["invoice_date"]
    assert (found.value, found.level) == (None, Level.NOT_FOUND)
    assert found.text == "11/04/2026"
    assert "could swap" in found.rule


@pytest.mark.parametrize("ocr_layer", [False, True])
def test_a_scan_has_no_fields_and_says_why(ocr_layer):
    path, _ = _first("scanned", ocr_layer=ocr_layer)
    reading = read_invoice(path, ERP)
    assert reading.status == "no_text_layer"
    assert [page.status for page in reading.pages] == ["no_text_layer"]
    assert reading.pages[0].reason == "0 characters"
    assert all(found.value is None for found in reading.fields.values())
    assert reading.lines == []


def test_an_unreadable_page_names_its_trigger():
    fonts = (
        "/F1 << /Type /Font /Subtype /Type3 /FontBBox [0 0 1000 1000] "
        "/FontMatrix [0.001 0 0 0.001 0 0] /CharProcs << >> /FirstChar 32 /LastChar 32 "
        "/Widths [500] /Encoding /WinAnsiEncoding >>"
    )
    reading = read_invoice(build([page(b"BT /F1 12 Tf 72 700 Td ( ) Tj ET", fonts=fonts)]), ERP)
    assert reading.status == "unreadable_text"
    assert reading.pages[0].reason is not None
    assert reading.pages[0].reason.startswith("type3_font")


def test_a_table_runs_across_pages_and_every_line_checks():
    path, label = _first("multi_page", layout="C")
    assert label["pages"] >= 2
    reading = read_invoice(path, ERP)
    assert len(reading.lines) == len(label["lines"])
    assert all(line["amount"].level == Level.CHECKED for line in reading.lines)
    read = [line["description"].value for line in reading.lines]
    gold = [line["description"]["value"] for line in label["lines"]]
    # The last row on page 1 wraps its description below its numbers, and the table goes on
    # on page 2, so the line held at the break joins neither row: that row keeps only what
    # page 1 prints beside its numbers. Every other row reads its whole description.
    cut = max(index for index, line in enumerate(reading.lines) if line["amount"].page == 1)
    assert read[:cut] + read[cut + 1 :] == gold[:cut] + gold[cut + 1 :]
    assert gold[cut] == "Kraft paper roll, 30 in x 1200 ft, 50 lb"
    assert read[cut] == "Kraft paper roll, 30 in x 1200 ft, 50"
    assert not any(description.startswith("lb") for description in read[cut + 1 :])
    assert reading.fields["subtotal"].level == Level.CHECKED


def test_values_in_a_row_of_labels_are_read_below_them():
    # Layout D sets its labels in one row; the vendor's address shares that row on the right.
    path, label = _first("clean", layout="D")
    reading = read_invoice(path, ERP)
    assert reading.fields["po_number"].value == label["fields"]["po_number"]["value"]
    assert reading.fields["po_number"].level == Level.CHECKED


@pytest.mark.parametrize(
    "name", [name for name, label in LABELS.items() if label["case"] == "unknown_labels"]
)
def test_labels_the_reader_does_not_know_are_not_claimed(name):
    # The invoice number's label is unknown, so it is not read and the invoice still ends as
    # fields_missing (control 1: every required field at least read). The total's label is
    # unknown too, but its place among the totals finds it. The unread number is a word with a
    # digit that nothing explains, so the totals guard keeps the total at suggested.
    label = LABELS[name]
    reading = read_invoice(SEED / name, ERP)
    assert (label["expected"], label["reason"]) == ("held", "fields_missing")
    assert reading.fields["invoice_number"].level == Level.NOT_FOUND
    total = reading.fields["total"]
    assert (total.value, total.level) == (label["fields"]["total"]["value"], Level.SUGGESTED)
    # Found by its place, not by a label.
    assert (total.rule or "").startswith(BY_POSITION_TOTAL), total.rule
    assert not checked_by_arithmetic(total)
    assert [found.value for found in reading.unclaimed] == [
        label["fields"]["invoice_number"]["printed"]
    ]


@pytest.mark.parametrize(
    ("quantity", "price", "amount", "total", "value"),
    [
        ("40", "12.50", "500.00", [(360, 540, "Please remit"), (480, 540, "500.00")], "500.00"),
        (
            "3",
            "2,990.90",
            "8,972.70",
            [(360, 540, "Please pay"), (480, 540, "$8,972.70")],
            "8972.70",
        ),
    ],
    ids=["printed as its value", "printed with a sign and separator"],
)
def test_a_total_placed_by_position_is_checked_by_arithmetic_when_every_number_is_explained(
    quantity, price, amount, total, value
):
    # The unknown-labels invoices above stay at suggested only for their unread number; with
    # nothing unexplained, the same placement reaches checked through arithmetic.
    cells = [
        (72, 740, "Orrin & Vale Electrical Supply"),
        (50, 600, "Description"),
        (300, 600, "Qty"),
        (380, 600, "Price"),
        (480, 600, "Amount"),
        (50, 584, "Breaker, 20 A single pole"),
        (300, 584, quantity),
        (380, 584, price),
        (480, 584, amount),
        (360, 556, "Subtotal"),
        (480, 556, amount),
        *total,
    ]
    content = " ".join(f"BT /F1 10 Tf {x} {y} Td ({text}) Tj ET" for x, y, text in cells)
    reading = read_invoice(build([page(content.encode("latin-1"))]), ERP)
    total = reading.fields["total"]
    assert (total.value, total.level) == (value, Level.CHECKED)
    assert (total.rule or "").startswith(BY_POSITION_TOTAL), total.rule
    assert checked_by_arithmetic(total)
    assert reading.unclaimed == []


def test_read_command_needs_no_services_and_no_model_key(monkeypatch):
    for name in ("DATABASE_URL", "TEMPORAL_ADDRESS", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    path, label = _first("clean")
    result = CliRunner().invoke(app, ["invoice", "read", str(path)])
    assert result.exit_code == 0, result.output
    reading = json.loads(result.output)
    assert reading["status"] == "text"
    assert reading["fields"]["total"]["value"] == label["fields"]["total"]["value"]
