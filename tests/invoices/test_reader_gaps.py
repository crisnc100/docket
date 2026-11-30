import pytest

from docket.invoices.erp_data import load_erp
from docket.invoices.glyphs import lines, read_glyphs
from docket.invoices.reader import (
    BY_POSITION_SUBTOTAL,
    BY_POSITION_TOTAL,
    Level,
    Reading,
    _money_runs,
    parse_amount,
    read_invoice,
)
from tests.invoices.pdfs import build, page

ERP = load_erp()


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _invoice(*cells: tuple[float, float, str], size: float = 10) -> bytes:
    """One page with each (x, y, text) drawn in Helvetica at the given size."""
    content = " ".join(
        f"BT /F1 {size} Tf {x} {y} Td ({_escape(text)}) Tj ET" for x, y, text in cells
    ).encode("latin-1")
    return build([page(content)])


def _money_on(pdf: bytes, start: str) -> list[tuple[str, list[str]]]:
    """The amounts the reader's money parse finds on the line starting with start, each with
    its words as printed."""
    line = next(line for line in lines(read_glyphs(pdf).glyphs) if line.text.startswith(start))
    return [(str(amount), [word.text for word in words]) for amount, words in _money_runs(line)]


def _unclaimed_amounts(reading: Reading) -> list[str]:
    """The words the totals guard left unclaimed, each read as an amount."""
    return [str(parse_amount((f.value or "").strip(",;:").rstrip("."))) for f in reading.unclaimed]


def _bank(*cells: tuple[float, float, str]):
    reading = read_invoice(_invoice((72, 740, "Orrin & Vale Electrical Supply"), *cells), ERP)
    return reading.fields["bank_account"], [found.value for found in reading.bank_accounts], reading


def test_an_account_ending_its_sentence_is_read():
    # libreoffice-6's sentence, with a full stop after the account.
    found, accounts, _ = _bank(
        (72, 300, "Pay by ACH to Second Demo Savings, routing 000000115, account 9090117723346.")
    )
    assert (found.value, found.level) == ("9090117723346", Level.READ)
    assert found.text == "9090117723346"
    assert accounts == ["9090117723346"]


def test_a_spaced_iban_is_read_and_what_follows_is_left_behind():
    found, _, _ = _bank(
        (72, 300, "Pay to Demo Hansabank, IBAN DE00 5001 0000 0099 1230 44, BIC DEMODEFFXXX.")
    )
    assert found.value == "DE00500100000099123044"
    assert found.text == "DE00 5001 0000 0099 1230 44"


def test_an_account_wrapped_to_the_next_line_is_read():
    found, _, _ = _bank(
        (72, 300, "ACH: First Demo Bank, routing 000000107, account"),
        (72, 288, "1407733008816"),
    )
    assert found.value == "1407733008816"


def test_something_else_after_an_account_label_is_not_an_account():
    found, accounts, reading = _bank((72, 300, "Customer account"), (72, 288, "DDC-0042"))
    assert found.level == Level.NOT_FOUND
    assert accounts == []
    assert reading.bank_wording == ["account"]


def test_every_account_is_reported_not_only_the_first():
    found, accounts, _ = _bank(
        (72, 300, "Account 330100474821"),
        (72, 200, "New bank details from 1 December: account 9090117723346"),
    )
    assert found.value == "330100474821"
    assert accounts == ["330100474821", "9090117723346"]


def test_bank_wording_with_no_account_read_is_reported():
    found, accounts, reading = _bank((72, 300, "Please pay by wire to the account on file."))
    assert found.level == Level.NOT_FOUND
    assert accounts == []
    assert reading.bank_wording == ["account", "wire"]
    assert reading.to_json()["bank"] == {"wording": ["account", "wire"], "accounts": []}


def test_an_invoice_with_no_bank_wording_reports_none():
    _, _, reading = _bank((72, 300, "Thank you for your business."))
    assert reading.bank_wording == []


def _table(columns: list[tuple[float, str]], rows: list[list[str]]):
    """A page with a vendor heading and an item table: one x per column, header first."""
    cells = [(72.0, 740.0, "Orrin & Vale Electrical Supply")]
    cells += [(x, 600.0, title) for x, title in columns]
    for index, row in enumerate(rows, start=1):
        cells += [(x, 600.0 - 16 * index, text) for (x, _), text in zip(columns, row, strict=True)]
    return read_invoice(_invoice(*cells), ERP)


def _rows(reading) -> list[tuple[str | None, ...]]:
    return [
        tuple(line[name].value for name in ("description", "quantity", "unit_price", "amount"))
        for line in reading.lines
    ]


def test_an_unknown_title_between_known_ones_is_a_column_of_its_own():
    reading = _table(
        [
            (50, "Item No."),
            (130, "Description"),
            (330, "Qty"),
            (370, "UOM"),
            (420, "Unit Price"),
            (500, "Extended"),
        ],
        [["OV-BRK-20", "Breaker, 20 A single pole", "40", "EA", "12.50", "500.00"]],
    )
    assert _rows(reading) == [("Breaker, 20 A single pole", "40", "12.50", "500.00")]
    assert reading.lines[0]["sku"].value == "OV-BRK-20"


def test_the_longest_title_in_the_row_wins_its_column():
    # "Unit" alone would be the unit price; beside "Unit Price" it is a unit of measure.
    reading = _table(
        [(50, "Description"), (300, "Qty"), (350, "Unit"), (420, "Unit Price"), (500, "Amount")],
        [["Wire nut, yellow, bag of 100", "25", "BAG", "9.20", "230.00"]],
    )
    assert _rows(reading) == [("Wire nut, yellow, bag of 100", "25", "9.20", "230.00")]


def test_unit_and_extension_are_column_titles():
    reading = _table(
        [(50, "Code"), (130, "Description"), (330, "Qty"), (400, "Unit"), (480, "Extension")],
        [["CVF-GV-100", "Gate valve, 1 in, bronze", "3", "41.80", "125.40"]],
    )
    assert _rows(reading) == [("Gate valve, 1 in, bronze", "3", "41.80", "125.40")]


def test_a_rule_made_of_characters_does_not_end_the_table():
    reading = read_invoice(
        _invoice(
            (72, 740, "Orrin & Vale Electrical Supply"),
            (50, 600, "Description"),
            (300, 600, "Qty"),
            (380, 600, "Price"),
            (480, 600, "Amount"),
            (50, 588, "-" * 90),
            (50, 576, "Breaker, 20 A single pole"),
            (300, 576, "40"),
            (380, 576, "12.50"),
            (480, 576, "500.00"),
            (50, 564, "=" * 90),
            (380, 552, "Subtotal"),
            (480, 552, "500.00"),
        ),
        ERP,
    )
    assert _rows(reading) == [("Breaker, 20 A single pole", "40", "12.50", "500.00")]
    assert reading.fields["subtotal"].value == "500.00"


def test_amount_labels_inside_an_unread_table_are_passed_over():
    # Only "Total" is a title the reader knows, too few for any table to be read, so the rows
    # stay free text: the "Total" title and "delivery" in a description must not read as
    # totals.
    reading = read_invoice(
        _invoice(
            (72, 740, "Pellworth Industrial Gases"),
            (50, 600, "Article"),
            (300, 600, "Count"),
            (380, 600, "Cost"),
            (480, 600, "Total"),
            (50, 584, "Hazmat delivery fee"),
            (300, 584, "1"),
            (380, 584, "18.00"),
            (480, 584, "18.00"),
            (50, 568, "Argon, size 300 cylinder"),
            (300, 568, "2"),
            (380, 568, "18.00"),
            (480, 568, "36.00"),
            (380, 540, "Subtotal"),
            (480, 540, "54.00"),
            (380, 524, "Total"),
            (480, 524, "54.00"),
        ),
        ERP,
    )
    assert reading.lines == []
    assert reading.fields["shipping"].level == Level.NOT_FOUND
    assert reading.fields["total"].value == "54.00"
    assert reading.fields["subtotal"].value == "54.00"


@pytest.mark.parametrize(
    ("titles", "unit"),
    [
        (["Description", "Qty", "Unit", "Price", "Amount"], "BAG"),
        (["Description", "Qty", "Unit", "Rate", "Amount"], "BAG"),
        (["Description", "Qty", "Price", "Unit", "Amount"], "BAG"),
        (["Description", "Qty", "Unit", "Price", "Amount"], "100"),
    ],
    ids=["unit then price", "unit then rate", "price then unit", "pack size"],
)
def test_a_bare_unit_beside_another_price_title_is_a_column_of_its_own(titles, unit):
    values = {
        "Description": "Wire nut, yellow",
        "Qty": "25",
        "Unit": unit,
        "Price": "9.20",
        "Rate": "9.20",
        "Amount": "230.00",
    }
    reading = _table(
        list(zip([50, 300, 350, 420, 500], titles, strict=True)),
        [[values[title] for title in titles]],
    )
    assert _rows(reading) == [("Wire nut, yellow", "25", "9.20", "230.00")]
    assert reading.lines[0]["unit_price"].level == Level.CHECKED


def test_bank_words_in_an_item_row_are_left_out():
    reading = _table(
        [(50, "Description"), (300, "Qty"), (380, "Price"), (480, "Amount")],
        [["THHN wire 12 AWG, 500 ft spool", "10", "64.00", "640.00"]],
    )
    assert len(reading.lines) == 1
    assert reading.bank_wording == []


def test_a_payment_note_joined_to_the_last_row_still_counts():
    # Read as part of the last description, the note is not in a row's cells, so its
    # wording stands; with no account read, control 4 holds the invoice.
    reading = read_invoice(
        _invoice(
            (72, 740, "Orrin & Vale Electrical Supply"),
            (50, 600, "Description"),
            (300, 600, "Qty"),
            (380, 600, "Price"),
            (480, 600, "Amount"),
            (50, 584, "THHN wire 12 AWG, 500 ft spool"),
            (300, 584, "10"),
            (380, 584, "64.00"),
            (480, 584, "640.00"),
            (50, 572, "Wire payment to 9090117723346"),
        ),
        ERP,
    )
    assert reading.lines[0]["description"].value == (
        "THHN wire 12 AWG, 500 ft spool Wire payment to 9090117723346"
    )
    assert reading.bank_wording == ["wire"]
    assert reading.bank_accounts == []


def _totals_invoice(*totals: tuple[str, str]):
    """An invoice whose one line costs 500.00, then the given totals rows."""
    cells = [
        (72, 740, "Orrin & Vale Electrical Supply"),
        (50, 600, "Description"),
        (300, 600, "Qty"),
        (380, 600, "Price"),
        (480, 600, "Amount"),
        (50, 584, "Breaker, 20 A single pole"),
        (300, 584, "40"),
        (380, 584, "12.50"),
        (480, 584, "500.00"),
    ]
    for index, (label, amount) in enumerate(totals):
        cells += [(360, 556 - 16 * index, label), (480, 556 - 16 * index, amount)]
    return read_invoice(_invoice(*cells), ERP)


def test_a_total_is_not_checked_while_the_totals_block_has_amounts_no_field_took():
    # "Total before tax" is read as the total and agrees with the subtotal, but GST and the
    # balance below it were not claimed, so the total stays at read.
    reading = _totals_invoice(
        ("Subtotal", "500.00"),
        ("Total before tax", "500.00"),
        ("GST 10%", "50.00"),
        ("Balance payable", "550.00"),
    )
    assert reading.fields["total"].value == "500.00"
    assert reading.fields["total"].level == Level.READ
    assert [found.value for found in reading.unclaimed] == ["50.00", "550.00"]


def test_a_total_is_checked_when_every_amount_in_the_block_is_claimed():
    reading = _totals_invoice(("Subtotal", "500.00"), ("Tax", "40.00"), ("Total", "540.00"))
    assert reading.fields["total"].level == Level.CHECKED
    assert reading.unclaimed == []


def _page(*cells: tuple[float, float, str, float]):
    """(x, y, text, size) cells on one page."""
    content = " ".join(
        f"BT /F1 {size} Tf {x} {y} Td ({_escape(text)}) Tj ET" for x, y, text, size in cells
    ).encode("latin-1")
    return read_invoice(build([page(content)]), ERP)


def test_a_document_title_is_never_the_vendor_name():
    reading = _page(
        (72, 740, "Service Invoice", 20),
        (72, 712, "Fallow Brook Equipment Services LLC", 14),
        (72, 696, "1600 Hoist Way", 10),
    )
    assert reading.fields["vendor_name"].value == "Fallow Brook Equipment Services LLC"
    only_titles = _page((72, 740, "Invoice CFS-10846", 20), (72, 712, "Factuur", 14))
    assert only_titles.fields["vendor_name"].level == Level.NOT_FOUND


@pytest.mark.parametrize(
    ("cells", "number"),
    [
        ([(72, 740, "Invoice CFS-10846", 16)], "CFS-10846"),
        ([(72, 740, "PARTS INVOICE", 12), (300, 740, "TR-9642", 12)], "TR-9642"),
        (
            [
                (400, 740, "Invoice", 16),
                (72, 724, "48 Pattern Shop Road", 10),
                (400, 724, "AR-48026", 10),
            ],
            "AR-48026",
        ),
    ],
    ids=["after the title", "next phrase on the title line", "the one token under the title"],
)
def test_the_invoice_number_on_the_title_line_is_read_after_every_label(cells, number):
    reading = _page((72, 760, "Copper Finch Safety Products Inc.", 18), *cells)
    found = reading.fields["invoice_number"]
    assert (found.value, found.level) == (number, Level.READ)


@pytest.mark.parametrize(
    "cells",
    [
        [
            (72, 740, "Invoice", 16),
            (72, 720, "Bill to", 10),
            (72, 708, "Northline Works Inc.", 10),
            (72, 696, "91 Foundry Park Drive", 10),
        ],
        [(72, 740, "Service Invoice", 16), (72, 722, "16/5/24", 10)],
        [(72, 740, "Invoice 16/5/24", 16)],
        [(72, 740, "Questions about this invoice? Call 555-010-7731", 10)],
        [(72, 740, "Bill to", 10), (72, 728, "C-10442", 10)],
    ],
    ids=[
        "street number below",
        "date under the title",
        "date on the title line",
        "a sentence",
        "a label holding a title word",
    ],
)
def test_no_invoice_number_is_guessed_from_a_title_without_one(cells):
    reading = _page((72, 760, "Copper Finch Safety Products Inc.", 18), *cells)
    assert reading.fields["invoice_number"].level == Level.NOT_FOUND


def test_a_subtotal_with_an_unknown_label_is_placed_by_position_and_checked_by_arithmetic():
    reading = _totals_invoice(("Merchandise", "500.00"), ("Tax", "40.00"), ("Total", "540.00"))
    subtotal = reading.fields["subtotal"]
    assert (subtotal.value, subtotal.level) == ("500.00", Level.CHECKED)
    assert (subtotal.rule or "").startswith(BY_POSITION_SUBTOTAL), subtotal.rule
    assert reading.fields["total"].level == Level.CHECKED
    assert reading.unclaimed == []


def test_no_subtotal_is_placed_when_no_amount_equals_the_lines_sum():
    reading = _totals_invoice(("Merchandise", "450.00"), ("Total", "540.00"))
    assert reading.fields["subtotal"].level == Level.NOT_FOUND
    assert [found.value for found in reading.unclaimed] == ["450.00"]
    assert reading.fields["total"].level == Level.READ


def test_an_unknown_title_fills_a_missing_quantity_column_when_the_arithmetic_holds():
    reading = _table(
        [
            (50, "Part no."),
            (130, "Description"),
            (330, "Shipped"),
            (400, "Unit price"),
            (480, "Ext. price"),
        ],
        [
            ["AR-CL48", "Cushioned pipe clamp, 2 in", "48", "18.75", "900.00"],
            ["AR-GS15", "Graphite flange gasket", "24", "11.40", "273.60"],
        ],
    )
    assert _rows(reading) == [
        ("Cushioned pipe clamp, 2 in", "48", "18.75", "900.00"),
        ("Graphite flange gasket", "24", "11.40", "273.60"),
    ]


def test_an_unknown_title_fills_the_description_instead_of_the_part_number():
    reading = _table(
        [
            (50, "Part number"),
            (130, "Material"),
            (330, "Qty."),
            (400, "Unit price"),
            (480, "Extended"),
        ],
        [["ME-629", "DIN rail power supply, 24 V", "12", "84.00", "1008.00"]],
    )
    assert _rows(reading) == [("DIN rail power supply, 24 V", "12", "84.00", "1008.00")]
    assert reading.lines[0]["sku"].value == "ME-629"


@pytest.mark.parametrize(
    ("titles", "row"),
    [
        (
            ["Description", "Count", "Cost", "Amount"],
            ["Wire nut, yellow", "25", "9.20", "230.00"],
        ),
        (
            ["Part no.", "Description", "Shipped", "Unit price", "Ext. price"],
            ["AR-CL48", "Cushioned pipe clamp", "48", "18.75", "899.00"],
        ),
    ],
    ids=["quantity and price both unknown", "a row that does not add up"],
)
def test_no_table_is_read_by_elimination_without_arithmetic_to_prove_it(titles, row):
    xs = [50, 130, 330, 400, 480][: len(titles)]
    reading = _table(list(zip(xs, titles, strict=True)), [row])
    assert reading.lines == []


def test_pay_by_labels_the_due_date():
    reading = _page(
        (72, 760, "Copper Finch Safety Products Inc.", 18),
        (72, 720, "Pay by", 10),
        (150, 720, "December 30, 2026", 10),
    )
    found = reading.fields["due_date"]
    assert (found.value, found.level) == ("2026-12-30", Level.READ)


def test_remit_to_text_with_no_digit_is_not_an_address():
    reading = _page(
        (72, 760, "Copper Finch Safety Products Inc.", 18),
        (72, 700, "Remit to:", 10),
        (130, 700, "Send payment to the address at the top of this invoice.", 10),
    )
    assert reading.fields["remit_to"].level == Level.NOT_FOUND


def test_a_suggested_date_is_boxed_without_the_unknown_label_beside_it():
    reading = _page(
        (72, 760, "Copper Finch Safety Products Inc.", 18),
        (72, 720, "Rechnungsdatum 2026-11-12", 10),
    )
    found = reading.fields["invoice_date"]
    assert (found.value, found.level) == ("2026-11-12", Level.SUGGESTED)
    assert found.box is not None
    label_end = 72 + 10 * 0.5 * len("Rechnungsdatum")
    assert found.box[0] > label_end


ITEM = [
    (72, 740, "Orrin & Vale Electrical Supply"),
    (50, 600, "Description"),
    (300, 600, "Qty"),
    (380, 600, "Price"),
    (480, 600, "Amount"),
    (50, 584, "Breaker, 20 A single pole"),
    (300, 584, "40"),
    (380, 584, "12.50"),
    (480, 584, "500.00"),
]
WRONG_TOTAL = [(360, 556, "Subtotal"), (480, 556, "500.00")] + [
    (360, 540, "Total before tax"),
    (480, 540, "500.00"),
]


# The item, subtotal and total priced so the total is the given amount: a balance printed
# beside them restates the total, and claim 2 explains it.
PRICED = {
    "550.00": ("40", "13.75", "550.00"),
    "88.50": ("6", "14.75", "88.50"),
    "1500.00": ("40", "37.50", "1,500.00"),
}


def _matching(total: str) -> list[tuple[float, float, str]]:
    quantity, price, amount = PRICED[total]
    numbers = [(300, 584, quantity), (380, 584, price), (480, 584, amount)]
    totals = [(360, 556, "Subtotal"), (480, 556, amount), (360, 540, "Total"), (480, 540, amount)]
    return [*ITEM[:-3], *numbers, *totals]


def _restated(total: str, *cells: tuple[float, float, str]) -> Reading:
    reading = read_invoice(_invoice(*_matching(total), *cells), ERP)
    assert reading.fields["total"].value == total
    return reading


# With no sign printed, the currency is the vendor record's, only suggested.
NO_SIGN = ("USD", Level.SUGGESTED)


@pytest.mark.parametrize(
    ("elsewhere", "left", "currency"),
    [
        (
            [
                (360, 524, "Prices in Australian dollars"),
                (360, 508, "GST 10%"),
                (480, 508, "50.00"),
                (360, 492, "Balance payable"),
                (480, 492, "550.00"),
            ],
            ["50.00", "550.00"],
            NO_SIGN,
        ),
        (
            [
                (360, 440, "GST 10%"),
                (480, 440, "50.00"),
                (360, 424, "Balance payable"),
                (480, 424, "550.00"),
            ],
            ["50.00", "550.00"],
            NO_SIGN,
        ),
        ([(400, 700, "Amount due"), (480, 700, "$550.00")], ["$550.00"], ("USD", Level.READ)),
        ([(72, 400, "Pay $550.00 by 30 December 2026.")], ["$550.00"], ("USD", Level.READ)),
    ],
    ids=[
        "after a note line",
        "in a box further down",
        "an amount-due box at the top",
        "in a sentence",
    ],
)
def test_a_total_from_the_wrong_row_is_not_checked_beside_money_no_field_took(
    elsewhere, left, currency
):
    reading = read_invoice(_invoice(*ITEM, *WRONG_TOTAL, *elsewhere), ERP)
    assert reading.fields["total"].value == "500.00"
    assert reading.fields["total"].level == Level.READ
    assert [found.value for found in reading.unclaimed] == left
    assert (reading.fields["currency"].value, reading.fields["currency"].level) == currency


def test_an_amount_due_box_restating_the_total_does_not_stop_it_being_checked():
    totals = [(360, 556, "Subtotal"), (480, 556, "500.00"), (360, 540, "Tax"), (480, 540, "50.00")]
    totals += [(360, 524, "Total"), (480, 524, "550.00")]
    reading = read_invoice(
        _invoice(*ITEM, *totals, (400, 700, "Amount due"), (480, 700, "$550.00")), ERP
    )
    assert reading.fields["total"].value == "550.00"
    assert reading.fields["total"].level == Level.CHECKED
    assert reading.unclaimed == []


def test_a_total_with_an_unknown_label_is_placed_by_position_and_checked_by_arithmetic():
    reading = _totals_invoice(("Subtotal", "500.00"), ("Tax", "40.00"), ("Please remit", "540.00"))
    total = reading.fields["total"]
    assert (total.value, total.level) == ("540.00", Level.CHECKED)
    assert (total.rule or "").startswith(BY_POSITION_TOTAL), total.rule
    assert reading.fields["tax"].level == Level.CHECKED
    assert reading.unclaimed == []


def test_no_total_is_placed_when_no_amount_equals_subtotal_tax_and_shipping():
    reading = _totals_invoice(("Subtotal", "500.00"), ("Tax", "40.00"), ("Please remit", "550.00"))
    assert reading.fields["total"].level == Level.NOT_FOUND
    assert [found.value for found in reading.unclaimed] == ["550.00"]


VENDOR = (72, 760, "Copper Finch Safety Products Inc.", 18)


@pytest.mark.parametrize(
    "cells",
    [
        [
            (72, 700, "Pay by", 10),
            (120, 700, "ACH or wire", 10),
            (72, 686, "Order date 2026-11-02", 10),
        ],
        [(72, 700, "Due upon receipt", 10), (72, 686, "Order date 2026-11-02", 10)],
        [(72, 700, "Due", 10), (72, 686, "Shipped 2026-11-02 via UPS", 10)],
    ],
    ids=["another date's label beside it", "under a due note", "inside a shipping note"],
)
def test_a_date_that_does_not_start_its_candidate_is_not_the_labels_value(cells):
    reading = _page(VENDOR, *cells)
    assert reading.fields["due_date"].level == Level.NOT_FOUND


def test_a_label_under_a_label_ends_the_search_below_it():
    reading = _page(
        VENDOR,
        (72, 700, "Pay by", 10),
        (72, 686, "Invoice date", 10),
        (72, 672, "2026-11-02", 10),
    )
    assert reading.fields["due_date"].level == Level.NOT_FOUND
    found = reading.fields["invoice_date"]
    assert (found.value, found.level) == ("2026-11-02", Level.READ)


def test_an_id_that_does_not_start_its_candidate_is_not_the_labels_value():
    reading = _page(VENDOR, (72, 700, "Invoice #", 10), (160, 700, "Ref. order 4500012345", 10))
    assert reading.fields["invoice_number"].level == Level.NOT_FOUND


@pytest.mark.parametrize(
    ("elsewhere", "start", "money", "left_beside_a_match"),
    [
        (
            [
                (360, 524, "GST"),
                (480, 524, "50.00USD"),
                (360, 508, "Balance payable"),
                (480, 508, "550.00USD"),
            ],
            "Balance payable",
            ["550.00USD"],
            ["50.00USD"],
        ),
        (
            [(360, 524, "Balance payable"), (480, 524, "550.00 USD")],
            "Balance payable",
            ["550.00", "USD"],
            [],
        ),
        ([(400, 700, "Balance payable USD 550")], "Balance payable", ["USD", "550"], []),
        ([(72, 400, "Pay $550 by 30 December 2026.")], "Pay", ["$550"], []),
    ],
    ids=["code after, no space", "code after a space", "code before, no cents", "sign, no cents"],
)
def test_money_with_a_currency_code_or_sign_counts_against_the_total(
    elsewhere, start, money, left_beside_a_match
):
    pdf = _invoice(*ITEM, *WRONG_TOTAL, *elsewhere)
    reading = read_invoice(pdf, ERP)
    assert reading.fields["total"].value == "500.00"
    assert reading.fields["total"].level == Level.READ
    assert "550.00" in _unclaimed_amounts(reading)
    # Read as 550.00 in dollars, its sign or code part of the amount.
    assert _money_on(pdf, start) == [("550.00", money)]
    assert (reading.fields["currency"].value, reading.fields["currency"].level) == (
        "USD",
        Level.READ,
    )
    # Beside a total of 550.00, the same money restates it and is explained.
    restated = _restated("550.00", *elsewhere)
    assert [found.value for found in restated.unclaimed] == left_beside_a_match


def test_both_numbers_beside_a_sign_keep_the_total_unchecked():
    totals = [
        (360, 556, "Subtotal"),
        (480, 556, "500.00"),
        (360, 540, "Total"),
        (480, 540, "500.00"),
    ]
    pdf = _invoice(*ITEM, *totals, (72, 400, "Spare fuses 18 $ 88.50"))
    reading = read_invoice(pdf, ERP)
    assert reading.fields["total"].level == Level.READ
    assert [found.value for found in reading.unclaimed] == ["18", "88.50"]
    # The sign belongs to the number after it.
    assert _money_on(pdf, "Spare fuses") == [("88.50", ["$", "88.50"])]
    # Beside a total of 88.50, "$ 88.50" restates it; "18" is still unexplained.
    restated = _restated("88.50", (72, 400, "Spare fuses 18 $ 88.50"))
    assert restated.fields["total"].level == Level.READ
    assert [found.value for found in restated.unclaimed] == ["18"]


def test_a_total_with_a_currency_code_after_it_is_placed_by_position():
    reading = _totals_invoice(
        ("Subtotal", "500.00"), ("Tax", "40.00"), ("Please remit", "540.00 USD")
    )
    total = reading.fields["total"]
    assert (total.value, total.level, total.text) == (
        "540.00",
        Level.CHECKED,
        "Please remit 540.00 USD",
    )
    assert (total.rule or "").startswith(BY_POSITION_TOTAL), total.rule
    assert reading.unclaimed == []


HEADER = [(50, 600, "Description"), (300, 600, "Qty"), (380, 600, "Price"), (480, 600, "Amount")]


def _numbers(y: float, quantity: str, price: str, amount: str):
    return [(300, y, quantity), (380, y, price), (480, y, amount)]


def test_a_description_that_begins_above_its_numbers_stays_with_its_row():
    # Each item's numbers sit on the second line of its description, and the rows are set
    # further apart than the lines inside one.
    cells = [(72, 740, "Orrin & Vale Electrical Supply"), *HEADER]
    cells += [
        (50, 582, "Stainless hex bolt,"),
        (50, 570, "M8 x 40 mm"),
        *_numbers(570, "100", "0.25", "25.00"),
    ]
    cells += [
        (50, 546, "Nylon lock nut,"),
        (50, 534, "M8 class 8"),
        *_numbers(534, "200", "0.10", "20.00"),
    ]
    reading = read_invoice(_invoice(*cells), ERP)
    assert _rows(reading) == [
        ("Stainless hex bolt, M8 x 40 mm", "100", "0.25", "25.00"),
        ("Nylon lock nut, M8 class 8", "200", "0.10", "20.00"),
    ]


def test_a_description_wrapped_below_its_numbers_stays_with_its_row():
    cells = [(72, 740, "Orrin & Vale Electrical Supply"), *HEADER]
    cells += [
        (50, 582, "Stainless hex bolt,"),
        *_numbers(582, "100", "0.25", "25.00"),
        (50, 570, "M8 x 40 mm"),
    ]
    cells += [
        (50, 546, "Nylon lock nut,"),
        *_numbers(546, "200", "0.10", "20.00"),
        (50, 534, "M8 class 8"),
    ]
    reading = read_invoice(_invoice(*cells), ERP)
    assert _rows(reading) == [
        ("Stainless hex bolt, M8 x 40 mm", "100", "0.25", "25.00"),
        ("Nylon lock nut, M8 class 8", "200", "0.10", "20.00"),
    ]


@pytest.mark.parametrize(
    ("balance", "left", "words"),
    [
        ("1 500.00USD", ["1", "500.00USD"], ["1", "500.00USD"]),
        ("1 500.00 USD", ["1", "500.00"], ["1", "500.00", "USD"]),
        ("USD 1 500.00", ["1", "500.00"], ["USD", "1", "500.00"]),
        ("$1 500.00", ["$1", "500.00"], ["$1", "500.00"]),
        ("1 500.00", ["1", "500.00"], ["1", "500.00"]),
    ],
)
def test_an_amount_grouped_with_spaces_keeps_the_total_unchecked(balance, left, words):
    # One amount, 1500.00: "500.00" alone would restate the wrong total read from "Total
    # before tax", but it is part of the larger amount, so neither group is explained.
    pdf = _invoice(*ITEM, *WRONG_TOTAL, (360, 524, "Balance payable"), (480, 524, balance))
    reading = read_invoice(pdf, ERP)
    assert reading.fields["total"].level == Level.READ
    assert [found.value for found in reading.unclaimed] == left
    assert _money_on(pdf, "Balance payable") == [("1500.00", words)]
    # Beside a total of 1,500.00, both groups restate it together.
    restated = _restated("1500.00", (360, 524, "Balance payable"), (480, 524, balance))
    assert restated.fields["total"].level == Level.CHECKED
    assert restated.unclaimed == []


@pytest.mark.parametrize("label_apart", [True, False], ids=["own cell", "with its label"])
def test_a_total_grouped_with_spaces_is_placed_whole(label_apart):
    rows = [(360, 556, "Subtotal"), (480, 556, "500.00"), (360, 540, "Tax"), (480, 540, "1 000.00")]
    if label_apart:
        rows += [(360, 524, "Please remit"), (480, 524, "1 500.00 USD")]
    else:
        rows += [(360, 524, "Please remit 1 500.00 USD")]
    reading = read_invoice(_invoice(*ITEM, *rows), ERP)
    total = reading.fields["total"]
    assert (total.value, total.level) == ("1500.00", Level.CHECKED)
    assert (total.rule or "").startswith(BY_POSITION_TOTAL), total.rule
    assert reading.unclaimed == []


@pytest.mark.parametrize(
    ("printed", "currency"),
    [("500.00EUR", "EUR"), ("EUR500.00", "EUR"), ("500.00USD", "USD"), ("500.00 EUR", "EUR")],
)
def test_a_currency_code_on_an_amount_gives_the_currency(printed, currency):
    totals = [
        (360, 556, "Subtotal"),
        (480, 556, "500.00"),
        (360, 540, "Total"),
        (480, 540, printed),
    ]
    reading = read_invoice(_invoice(*ITEM, *totals), ERP)
    found = reading.fields["currency"]
    assert (found.value, found.level) == (currency, Level.READ)


def test_both_codes_on_amounts_give_no_currency():
    totals = [
        (360, 556, "Subtotal"),
        (480, 556, "500.00EUR"),
        (360, 540, "Total"),
        (480, 540, "540.00USD"),
    ]
    reading = read_invoice(_invoice(*ITEM, *totals), ERP)
    assert reading.fields["currency"].level == Level.NOT_FOUND


def test_evenly_spaced_lines_between_rows_join_neither_though_the_first_began_above():
    # With every line the same distance apart, the spacing cannot tell where a row ends. The
    # first row's description begins above its numbers, which is no sign the second's does:
    # "Nylon lock nut," joins neither row.
    cells = [(72, 740, "Orrin & Vale Electrical Supply"), *HEADER]
    cells += [
        (50, 584, "Stainless hex bolt,"),
        (50, 572, "M8 x 40 mm"),
        *_numbers(572, "100", "0.25", "25.00"),
    ]
    cells += [
        (50, 560, "Nylon lock nut,"),
        (50, 548, "M8 class 8"),
        *_numbers(548, "200", "0.10", "20.00"),
    ]
    reading = read_invoice(_invoice(*cells), ERP)
    assert _rows(reading) == [
        ("Stainless hex bolt, M8 x 40 mm", "100", "0.25", "25.00"),
        ("M8 class 8", "200", "0.10", "20.00"),
    ]


# Two tables the spacing cannot tell apart: a line with numbers, a line with only a
# description, a line with numbers, each 12 pt below the last. In the first the middle line
# ends the first item's description; in the second it begins the second item's.
WRAPPED_BELOW = [
    (50, 582, "Stainless hex bolt,"),
    *_numbers(582, "100", "0.25", "25.00"),
    (50, 570, "M8 x 40 mm"),
    (50, 558, "Nylon lock nut"),
    *_numbers(558, "200", "0.10", "20.00"),
]
BEGUN_ABOVE = [
    (50, 582, "Bolt"),
    *_numbers(582, "100", "0.25", "25.00"),
    (50, 570, "Nylon lock nut,"),
    (50, 558, "M8 class 8"),
    *_numbers(558, "200", "0.10", "20.00"),
]


@pytest.mark.parametrize(
    ("table", "descriptions"),
    [
        (WRAPPED_BELOW, ["Stainless hex bolt,", "Nylon lock nut"]),
        (BEGUN_ABOVE, ["Bolt", "M8 class 8"]),
    ],
    ids=["wrapped below", "begun above"],
)
def test_a_description_line_the_spacing_cannot_place_joins_neither_row(table, descriptions):
    cells = [(72, 740, "Orrin & Vale Electrical Supply"), *HEADER, *table]
    reading = read_invoice(_invoice(*cells), ERP)
    assert [line["description"].value for line in reading.lines] == descriptions
    assert [line["amount"].value for line in reading.lines] == ["25.00", "20.00"]
    assert all(line["amount"].level == Level.CHECKED for line in reading.lines)


def test_description_lines_under_a_repeated_header_join_neither_row():
    # Page 2 repeats the header; the line under it may end page 1's last item or begin the
    # next, and nothing shows which.
    first = [(72, 740, "Orrin & Vale Electrical Supply"), *HEADER]
    first += [(50, 582, "Stainless hex bolt,"), *_numbers(582, "100", "0.25", "25.00")]
    second = [*HEADER, (50, 588, "M8 x 40 mm"), (50, 576, "Nylon lock nut")]
    second += _numbers(576, "200", "0.10", "20.00")

    def content(cells):
        return " ".join(
            f"BT /F1 10 Tf {x} {y} Td ({_escape(text)}) Tj ET" for x, y, text in cells
        ).encode("latin-1")

    reading = read_invoice(build([page(content(first)), page(content(second))]), ERP)
    descriptions = [line["description"].value for line in reading.lines]
    assert descriptions == ["Stainless hex bolt,", "Nylon lock nut"]


def test_a_gap_a_point_wider_marks_where_rows_meet():
    # The seed invoices: lines inside a row 14.5 pt apart, rows 16 pt apart.
    cells = [(72, 740, "Orrin & Vale Electrical Supply"), *HEADER]
    cells += [(50, 582, "Stainless hex bolt,"), *_numbers(582, "100", "0.25", "25.00")]
    cells += [(50, 567.5, "M8 x 40 mm")]
    cells += [(50, 551.5, "Nylon lock nut"), *_numbers(551.5, "200", "0.10", "20.00")]
    reading = read_invoice(_invoice(*cells), ERP)
    assert [line["description"].value for line in reading.lines] == [
        "Stainless hex bolt, M8 x 40 mm",
        "Nylon lock nut",
    ]


def test_two_gaps_equally_wide_mark_no_border():
    cells = [(72, 740, "Orrin & Vale Electrical Supply"), *HEADER]
    cells += [(50, 582, "Stainless hex bolt,"), *_numbers(582, "100", "0.25", "25.00")]
    cells += [(50, 566, "M8 x 40 mm"), (50, 551.5, "Nylon lock nut,")]
    cells += [(50, 535.5, "M8 class 8"), *_numbers(535.5, "200", "0.10", "20.00")]
    reading = read_invoice(_invoice(*cells), ERP)
    assert [line["description"].value for line in reading.lines] == [
        "Stainless hex bolt,",
        "M8 class 8",
    ]


@pytest.mark.parametrize(
    ("cells", "listed", "money", "currency"),
    [
        ([(420, 524, "USD"), (480, 524, "550")], ["550"], ("550.00", ["USD", "550"]), "USD"),
        ([(420, 524, "550"), (480, 524, "USD")], ["550"], ("550.00", ["550", "USD"]), "USD"),
        ([(440, 524, "$"), (480, 524, "550")], ["550"], ("550.00", ["$", "550"]), "USD"),
        ([(420, 524, "EUR"), (480, 524, "550")], ["550"], ("550.00", ["EUR", "550"]), "EUR"),
        ([(420, 524, "550"), (480, 524, "EUR")], ["550"], ("550.00", ["550", "EUR"]), "EUR"),
        (
            [(420, 524, "USD"), (480, 524, "1 500.00")],
            ["1", "500.00"],
            ("1500.00", ["USD", "1", "500.00"]),
            "USD",
        ),
    ],
    ids=["USD | 550", "550 | USD", "$ | 550", "EUR | 550", "550 | EUR", "USD | 1 500.00"],
)
def test_a_number_beside_a_sign_or_code_in_its_own_cell_keeps_the_total_unchecked(
    cells, listed, money, currency
):
    pdf = _invoice(*ITEM, *WRONG_TOTAL, (300, 524, "Balance payable"), *cells)
    reading = read_invoice(pdf, ERP)
    assert reading.fields["total"].level == Level.READ
    assert [found.value for found in reading.unclaimed] == listed
    # The sign or code in its own cell is part of the amount, and names its currency.
    assert _money_on(pdf, "Balance payable") == [money]
    assert (reading.fields["currency"].value, reading.fields["currency"].level) == (
        currency,
        Level.READ,
    )
    # Beside a total equal to that amount, the same cells restate it.
    restated = _restated(money[0], (300, 524, "Balance payable"), *cells)
    assert restated.fields["total"].level == Level.CHECKED
    assert restated.unclaimed == []


def test_a_total_with_its_code_in_its_own_cell_is_placed_by_position():
    rows = [(300, 556, "Subtotal"), (480, 556, "500.00"), (300, 540, "Tax"), (480, 540, "40.00")]
    rows += [(300, 524, "Please remit"), (420, 524, "USD"), (480, 524, "540")]
    reading = read_invoice(_invoice(*ITEM, *rows), ERP)
    total = reading.fields["total"]
    assert (total.value, total.level) == ("540.00", Level.CHECKED)
    assert (total.rule or "").startswith(BY_POSITION_TOTAL), total.rule
    assert reading.unclaimed == []


def _pages(*pages: list[tuple[float, float, str]]):
    def content(cells):
        return " ".join(
            f"BT /F1 10 Tf {x} {y} Td ({_escape(text)}) Tj ET" for x, y, text in cells
        ).encode("latin-1")

    return read_invoice(build([page(content(cells)) for cells in pages]), ERP)


@pytest.mark.parametrize("repeated_header", [True, False], ids=["header repeated", "no header"])
def test_a_line_held_at_a_page_break_joins_neither_row_when_the_table_goes_on(repeated_header):
    # Page 1 ends with the next item's first line; page 2 goes on with its second line and
    # its numbers. Whether that line ends the washer or begins the bolt cannot be told.
    first = [(72, 740, "Orrin & Vale Electrical Supply"), *HEADER]
    first += [(50, 582, "Plain washer"), *_numbers(582, "300", "0.05", "15.00")]
    first += [(50, 570, "Stainless hex bolt,")]
    second = [*HEADER] if repeated_header else []
    second += [(50, 582, "M8 x 40 mm"), *_numbers(582, "100", "0.25", "25.00")]
    second += [
        (360, 540, "Subtotal"),
        (480, 540, "40.00"),
        (360, 524, "Total"),
        (480, 524, "40.00"),
    ]
    reading = _pages(first, second)
    assert _rows(reading) == [
        ("Plain washer", "300", "0.05", "15.00"),
        ("M8 x 40 mm", "100", "0.25", "25.00"),
    ]


def test_a_line_held_at_a_page_break_continues_the_last_row_when_the_table_ends():
    first = [(72, 740, "Orrin & Vale Electrical Supply"), *HEADER]
    first += [(50, 582, "Stainless hex bolt,"), *_numbers(582, "100", "0.25", "25.00")]
    first += [(50, 570, "M8 x 40 mm")]
    second = [(360, 700, "Subtotal"), (480, 700, "25.00"), (360, 684, "Total"), (480, 684, "25.00")]
    reading = _pages(first, second)
    assert _rows(reading) == [("Stainless hex bolt, M8 x 40 mm", "100", "0.25", "25.00")]
