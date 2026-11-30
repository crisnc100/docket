"""Claims 3 to 6 of the totals guard that check the page against the ERP or a label, and the
table's end at its last priced row. Orrin & Vale (V-1003) is the matched vendor: its record
holds the customer number DEMO-0042 and the phone (555) 010-7731, and its POs include
PO-24031 and PO-24066 with SKU OV-BRK-20."""

from decimal import Decimal

import pytest

from docket.invoices.erp_data import ErpData, OrderLine, PurchaseOrder
from docket.invoices.reader import Level, Reading, read_invoice
from tests.invoices.pdfs import build, page
from tests.invoices.test_totals_guard import (
    ERP,
    STRANGER,
    TABLE,
    TOTALS,
    VENDOR,
    WRONG_TOTAL,
    _escape,
)

Cell = tuple[float, float, str]


def _read(*cells: Cell, table: list[Cell] = TABLE, vendor: Cell = VENDOR) -> Reading:
    content = " ".join(
        f"BT /F1 10 Tf {x} {y} Td ({_escape(text)}) Tj ET"
        for x, y, text in [vendor, *table, *cells]
    ).encode("latin-1")
    return read_invoice(build([page(content)]), ERP)


def _checked(reading: Reading) -> bool:
    return reading.fields["total"].level == Level.CHECKED


def _unclaimed(reading: Reading) -> list[str | None]:
    return [found.value for found in reading.unclaimed]


# Claim 5: the customer number, right after its label.


def test_claim_5_the_vendors_customer_number_after_a_customer_label_is_claimed():
    assert _checked(_read(*TOTALS, (72, 700, "Customer ID: DEMO-0042")))
    assert _checked(_read(*TOTALS, (72, 700, "Client no. DEMO-0042")))


def test_claim_5_the_customer_number_without_its_label_is_not_claimed():
    assert _unclaimed(_read(*TOTALS, (72, 700, "Quote DEMO-0042"))) == ["DEMO-0042"]


def test_claim_5_another_customer_number_is_not_claimed():
    assert _unclaimed(_read(*TOTALS, (72, 700, "Customer ID: DEMO-0043"))) == ["DEMO-0043"]


def test_claim_5_the_customer_number_needs_the_matched_vendor():
    reading = _read(*TOTALS, (72, 700, "Customer ID: DEMO-0042"), vendor=STRANGER)
    assert _unclaimed(reading) == ["DEMO-0042"]


def test_claim_5_a_balance_after_a_customer_label_is_not_claimed():
    reading = _read(*WRONG_TOTAL, (72, 700, "Customer 550"))
    assert reading.fields["total"].level == Level.READ
    assert _unclaimed(reading) == ["550"]


# Claim 5: the vendor's PO numbers and PO line SKUs.


def test_claim_5_a_po_number_of_the_matched_vendor_is_claimed_wherever_it_repeats():
    reading = _read(*TOTALS, (72, 700, "PO Number PO-24031"), (72, 650, "Ships against PO-24066"))
    assert _checked(reading)


def test_claim_5_another_vendors_po_number_is_not_claimed():
    assert _unclaimed(_read(*TOTALS, (72, 650, "Ships against PO-24017"))) == ["PO-24017"]


def test_claim_5_a_po_number_needs_the_matched_vendor():
    reading = _read(*TOTALS, (72, 650, "Ships against PO-24031"), vendor=STRANGER)
    assert _unclaimed(reading) == ["PO-24031"]


def test_claim_5_a_sku_on_the_vendors_po_lines_is_claimed():
    assert _checked(_read(*TOTALS, (72, 650, "Stock OV-BRK-20")))
    assert _unclaimed(_read(*TOTALS, (72, 650, "Stock KRF-HX-0516"))) == ["KRF-HX-0516"]


# Claim 6: the invoice number read at a label, printed again.


def test_claim_6_the_invoice_number_printed_again_is_claimed():
    reading = _read(
        *TOTALS, (72, 700, "Invoice No. OV/2026/0388"), (72, 650, "Quote OV/2026/0388 with payment")
    )
    assert reading.fields["invoice_number"].value == "OV/2026/0388"
    assert _checked(reading)


@pytest.mark.parametrize("number", ["550", "USD550", "AR-48026"])
def test_claim_6_an_invoice_number_with_no_letter_dash_or_slash_inside_is_not(number):
    # Each could be a balance, or name one: nothing between its first and last digit marks it
    # as an identifier.
    reading = _read(*TOTALS, (72, 700, f"Invoice No. {number}"), (72, 650, f"Quote {number} now"))
    repeated = [found for found in reading.unclaimed if (found.text or "").startswith("Quote")]
    assert [found.value for found in repeated] == [number]
    assert not _checked(reading)


def test_claim_6_an_invoice_number_from_the_title_line_is_not_claimed_again():
    reading = _read(*TOTALS, (72, 770, "INVOICE OV/2026/0388"), (72, 650, "Quote OV/2026/0388"))
    assert reading.fields["invoice_number"].rule == "the number on the title line"
    assert _unclaimed(reading) == ["OV/2026/0388"]


# Claim 4: the vendor's phone is part of its record.


def test_claim_4_the_vendors_phone_is_claimed():
    assert _checked(_read(*TOTALS, (72, 700, "(555) 010-7731 · orders@orrinvale.example")))


def test_claim_4_another_phone_is_not_claimed():
    assert _unclaimed(_read(*TOTALS, (72, 700, "(555) 010-4417"))) == ["(555)", "010-4417"]


def test_claim_4_a_phone_needs_the_matched_vendor():
    reading = _read(*TOTALS, (72, 700, "(555) 010-7731"), vendor=STRANGER)
    assert _unclaimed(reading) == ["(555)", "010-7731"]


# Claim 3: a page number no higher than the page count.

PAGE_FORMS = {
    "beside": [(300, 60, "Page 550")],
    "under": [(300, 72, "Page"), (300, 60, "550")],
    "of a count above": [(300, 60, "Page 1 of 550")],
}


@pytest.mark.parametrize("cells", PAGE_FORMS.values(), ids=PAGE_FORMS.keys())
def test_claim_3_a_balance_beside_or_under_page_keeps_the_wrong_total_unchecked(cells):
    reading = _read(*WRONG_TOTAL, *cells)
    assert reading.fields["total"].level == Level.READ
    assert "550" in _unclaimed(reading)


def test_claim_3_a_page_beyond_the_page_count_is_not_claimed():
    assert not _checked(_read(*TOTALS, (300, 60, "Page 2 of 2")))
    assert _checked(_read(*TOTALS, (300, 60, "Page 1 of 1")))


# The table ends at its last priced row.

WIRE = [
    (50, 600, "Description"),
    (300, 600, "Qty"),
    (380, 600, "Price"),
    (480, 600, "Amount"),
    (50, 584, "THHN wire"),
    (300, 584, "5"),
    (380, 584, "100.00"),
    (480, 584, "500.00"),
]


def test_a_balance_under_the_last_row_in_the_description_column_faces_the_guard():
    reading = _read(*WRONG_TOTAL, (50, 572, "Balance payable 550"))
    assert reading.fields["total"].level == Level.READ
    assert _unclaimed(reading) == ["550"]


def test_a_description_wrapped_under_the_last_row_is_claimed_by_the_po_line():
    reading = _read(*TOTALS, (50, 572, "12 AWG, 500 ft spool"), table=WIRE)
    assert reading.lines[0]["description"].value == "THHN wire 12 AWG, 500 ft spool"
    assert _checked(reading)


def test_a_wrapped_description_that_is_on_no_po_line_faces_the_guard():
    reading = _read(*TOTALS, (50, 572, "14 AWG, 250 ft spool"), table=WIRE)
    assert reading.lines[0]["description"].value == "THHN wire 14 AWG, 250 ft spool"
    assert _unclaimed(reading) == ["14", "250"]


# Claim 5 never explains a word that reads as an amount.

ALL_DIGIT_ERP = ErpData(
    vendors=ERP.vendors,
    purchase_orders=[
        *ERP.purchase_orders,
        PurchaseOrder(
            number="4500550",
            vendor_id="V-1003",
            currency="USD",
            status="open",
            freight=None,
            lines=[
                OrderLine(
                    line=1, sku="550", description="Cable tie", unit_price=Decimal(1), quantity=1
                ),
                OrderLine(
                    line=2, sku="USD550", description="Cable", unit_price=Decimal(1), quantity=1
                ),
            ],
        ),
    ],
    receipts=ERP.receipts,
    bills=ERP.bills,
    buyer=ERP.buyer,
)


def _read_with(erp: ErpData, *cells: Cell) -> Reading:
    content = " ".join(
        f"BT /F1 10 Tf {x} {y} Td ({_escape(text)}) Tj ET"
        for x, y, text in [VENDOR, *TABLE, *cells]
    ).encode("latin-1")
    return read_invoice(build([page(content)]), erp)


@pytest.mark.parametrize("balance", ["550", "USD550", "4500550"])
def test_claim_5_a_sku_or_po_number_that_reads_as_an_amount_is_not_claimed(balance):
    reading = _read_with(
        ALL_DIGIT_ERP, *WRONG_TOTAL, (360, 524, "Balance payable"), (480, 524, balance)
    )
    assert reading.fields["total"].level == Level.READ
    assert _unclaimed(reading) == [balance]


def test_claim_5_still_claims_an_identifier_from_the_same_erp():
    assert _checked(_read_with(ALL_DIGIT_ERP, *TOTALS, (72, 650, "Stock OV-BRK-20")))


def test_claim_5_a_customer_number_that_reads_as_an_amount_is_not_claimed():
    vendors = [
        vendor.model_copy(update={"customer_number": "550"}) if vendor.id == "V-1003" else vendor
        for vendor in ERP.vendors
    ]
    erp = ErpData(
        vendors=vendors,
        purchase_orders=ERP.purchase_orders,
        receipts=ERP.receipts,
        bills=ERP.bills,
        buyer=ERP.buyer,
    )
    reading = _read_with(erp, *WRONG_TOTAL, (72, 700, "Customer 550"))
    assert reading.fields["total"].level == Level.READ
    assert _unclaimed(reading) == ["550"]


# Claim 1 takes only the words a value was parsed from, not the rest of its phrase.

TRAILING = {
    "invoice number": ("Invoice No. OV-77104 Balance payable 550.00", ["550.00"]),
    "PO number": ("PO Number PO-24031 balance 550.00", ["550.00"]),
    "date": ("Due 2026-12-02 balance 550.00", ["550.00"]),
    "month-name date": ("Invoice date: Nov 20, 2026 550.00", ["550.00"]),
    # A tax id is the whole phrase after its label; with a balance in it, it is not the
    # vendor's, so none of its words counts.
    "tax id": ("Tax ID 00-3359081 balance 550", ["00-3359081", "550"]),
}


@pytest.mark.parametrize(("line", "left"), TRAILING.values(), ids=TRAILING.keys())
def test_claim_1_a_balance_after_a_labelled_value_in_its_phrase_is_not_claimed(line, left):
    reading = _read(*WRONG_TOTAL, (72, 700, line))
    assert reading.fields["total"].level == Level.READ
    assert _unclaimed(reading) == left


def test_claim_1_a_tax_id_of_several_words_counts_when_it_is_the_vendors():
    reading = _read(*TOTALS, (72, 700, "Tax ID 00 3359081"))
    assert reading.fields["tax_id"].value == "00 3359081"
    assert _checked(reading)


# Claim 2 compares the whole amount a word is part of.


@pytest.mark.parametrize(
    "cells",
    [
        [(360, 524, "Balance payable"), (480, 524, "500 500.00")],
        [(300, 524, "Balance payable 500 500.00")],
    ],
    ids=["own cell", "with its label"],
)
def test_claim_2_a_grouped_amount_that_only_ends_in_the_total_is_not_claimed(cells):
    reading = _read(*WRONG_TOTAL, *cells)
    assert reading.fields["total"].level == Level.READ
    assert _unclaimed(reading) == ["500", "500.00"]


@pytest.mark.parametrize(
    "cells",
    [
        [(300, 524, "Balance payable 500 500")],
        [(360, 524, "Balance payable"), (480, 524, "500 500")],
        [(300, 524, "Balance payable 500 500 CHF")],
    ],
    ids=["with its label", "own cell", "with a code"],
)
def test_claim_2_numbers_grouped_without_cents_are_compared_whole(cells):
    reading = _read(*WRONG_TOTAL, *cells)
    assert reading.fields["total"].level == Level.READ
    assert _unclaimed(reading) == ["500", "500"]


def test_claim_2_the_same_numbers_in_separate_cells_stay_apart():
    reading = _read(*TOTALS, (300, 700, "Paid 500"), (480, 700, "500"))
    assert _checked(reading)


def test_claim_2_the_total_restated_on_its_own_is_still_claimed():
    assert _checked(_read(*TOTALS, (300, 700, "Amount due 500.00 by 30 December 2026")))
