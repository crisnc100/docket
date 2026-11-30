"""The totals guard: outside the item table, every word with a digit keeps the total from
checked unless claim 1 (a read value's own words), 2 (equal to the total), 3 (a typed parse)
or 4 (a run from the vendor's record or the buyer's address) explains it."""

import pytest

from docket.invoices.erp_data import ErpData, load_erp
from docket.invoices.reader import Level, Reading, read_invoice
from tests.invoices.pdfs import build, page

ERP = load_erp()
NO_BUYER = ErpData(
    vendors=ERP.vendors, purchase_orders=ERP.purchase_orders, receipts=ERP.receipts, bills=ERP.bills
)

# Orrin & Vale is V-1003 by its legal name, so its record is the matched vendor's.
VENDOR = (72, 740, "Orrin & Vale Electrical Supply")
STRANGER = (72, 740, "Thistlewood Mechanical LLC")
TABLE = [
    (50, 600, "Description"),
    (300, 600, "Qty"),
    (380, 600, "Price"),
    (480, 600, "Amount"),
    (50, 584, "Breaker, 20 A single pole"),
    (300, 584, "40"),
    (380, 584, "12.50"),
    (480, 584, "500.00"),
]
TOTALS = [(360, 556, "Subtotal"), (480, 556, "500.00"), (360, 540, "Total"), (480, 540, "500.00")]
WRONG_TOTAL = [
    (360, 556, "Subtotal"),
    (480, 556, "500.00"),
    (360, 540, "Total before tax"),
    (480, 540, "500.00"),
]


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _read(*cells: tuple[float, float, str], vendor=VENDOR, erp: ErpData = ERP) -> Reading:
    content = " ".join(
        f"BT /F1 10 Tf {x} {y} Td ({_escape(text)}) Tj ET"
        for x, y, text in [vendor, *TABLE, *cells]
    ).encode("latin-1")
    return read_invoice(build([page(content)]), erp)


def _checked(reading: Reading) -> bool:
    return reading.fields["total"].level == Level.CHECKED


def test_the_total_is_checked_when_every_word_with_a_digit_is_explained():
    reading = _read(*TOTALS)
    assert _checked(reading)
    assert reading.unclaimed == []


def test_a_word_with_a_digit_that_nothing_explains_keeps_the_total_unchecked():
    reading = _read(*TOTALS, (72, 700, "Customer ID: DEMO-0099"))
    assert reading.fields["total"].level == Level.READ
    assert [found.value for found in reading.unclaimed] == ["DEMO-0099"]


def test_words_in_the_item_table_never_count():
    # The description holds digits ("20 A"), and so do the cells; none is outside the table.
    reading = _read(*TOTALS)
    assert reading.lines and _checked(reading)


# The money forms the earlier guard did not see as money. Each sits beside a total read
# from the wrong row; each must keep that wrong total below checked.
FORMS = {
    "bare 550": [(360, 524, "Balance payable"), (480, 524, "550")],
    "550AUD": [(360, 524, "Balance payable"), (480, 524, "550AUD")],
    "AUD550": [(360, 524, "Balance payable"), (480, 524, "AUD550")],
    "CHF 550": [(360, 524, "Balance payable"), (460, 524, "CHF 550")],
    "550 CHF": [(360, 524, "Balance payable"), (460, 524, "550 CHF")],
    "AUD | 550": [(300, 524, "Balance payable"), (420, 524, "AUD"), (480, 524, "550")],
    "550 | AUD": [(300, 524, "Balance payable"), (420, 524, "550"), (480, 524, "AUD")],
    "550,-": [(360, 524, "Balance payable"), (480, 524, "550,-")],
    "550.-": [(360, 524, "Balance payable"), (480, 524, "550.-")],
    "550 | 00": [(300, 524, "Balance payable"), (440, 524, "550"), (480, 524, "00")],
    "(550)": [(360, 524, "Balance payable"), (480, 524, "(550)")],
}


@pytest.mark.parametrize("cells", FORMS.values(), ids=FORMS.keys())
def test_a_money_form_the_reader_does_not_know_keeps_the_wrong_total_unchecked(cells):
    reading = _read(*WRONG_TOTAL, *cells)
    total = reading.fields["total"]
    assert (total.value, total.level) == ("500.00", Level.READ)
    assert reading.unclaimed


# Claim 1: a value the reader read, by its own words inside its box.


def test_claim_1_a_read_values_own_words_are_claimed():
    reading = _read(*TOTALS, (72, 700, "Invoice No. OV-77104"), (72, 686, "PO Number PO-24031"))
    assert reading.fields["invoice_number"].value == "OV-77104"
    assert _checked(reading)


def test_claim_1_another_word_inside_a_values_box_is_not_claimed():
    # The remit-to address is read from the two lines under the name, so its box spans the
    # longer line; "550" sits inside that box on the shorter line, but is not one of its words.
    reading = _read(
        *TOTALS,
        (72, 728, "77 Ferrous Way, Brackenridge Industrial Park"),
        (72, 716, "MN 55999"),
        (200, 716, "550"),
        vendor=STRANGER,
    )
    remit = reading.fields["remit_to"]
    assert remit.box is not None and remit.box[2] > 200
    assert [found.value for found in reading.unclaimed] == ["550"]
    assert not _checked(reading)


# Claim 2: equal to the total.


def test_claim_2_a_word_equal_to_the_total_is_claimed():
    reading = _read(*TOTALS, (400, 700, "Amount due"), (480, 700, "$500.00"))
    assert _checked(reading)


def test_claim_2_a_word_a_cent_away_from_the_total_is_not():
    reading = _read(*TOTALS, (400, 700, "Amount due"), (480, 700, "$500.01"))
    assert [found.value for found in reading.unclaimed] == ["$500.01"]
    assert not _checked(reading)


# Claim 3: a typed parse consumed the word whole.

TYPED = {
    "full date": ("Shipped 2026-11-02 via ground", "Shipped 11/02/26 via ground"),
    "month name date": ("Order placed November 2, 2026", "Order placed November 2"),
    "percent": ("Discount 2% if paid early", "Discount 2 if paid early"),
    "labelled terms": ("Terms: Net 45", "Net 45"),
    "labelled page": ("Page 1 of 1", "1 of 1"),
    "labelled routing": ("Routing 000000034", "Routing 00000003"),
    "labelled phone": ("Phone (555) 010-4417", "(555) 010-4417"),
}


@pytest.mark.parametrize(("claimed", "unclaimed"), TYPED.values(), ids=TYPED.keys())
def test_claim_3_a_typed_parse_claims_its_words_and_nothing_near_it(claimed, unclaimed):
    # Without a matched vendor, so claim 4 cannot explain "Net 45" from the record.
    assert _checked(_read(*TOTALS, (72, 700, claimed), vendor=STRANGER))
    assert not _checked(_read(*TOTALS, (72, 700, unclaimed), vendor=STRANGER))


def test_claim_3_a_typed_value_takes_only_its_own_words():
    reading = _read(*TOTALS, (72, 700, "Phone (555) 010-4417 550"), vendor=STRANGER)
    assert [found.value for found in reading.unclaimed] == ["550"]


# Claim 4: a run of two or more words from the vendor's record or the buyer's addresses.


def test_claim_4_a_run_from_the_buyers_address_is_claimed():
    reading = _read(*TOTALS, (72, 700, "200 Harbor Street"), (72, 688, "Riverton, NC 27999"))
    assert _checked(reading)


def test_claim_4_one_word_from_the_buyers_address_is_not_a_run():
    reading = _read(*TOTALS, (72, 700, "Zip 27999"))
    assert [found.value for found in reading.unclaimed] == ["27999"]


def test_claim_4_needs_the_buyer_record():
    reading = _read(*TOTALS, (72, 700, "200 Harbor Street"), erp=NO_BUYER)
    assert [found.value for found in reading.unclaimed] == ["200"]


def test_claim_4_a_run_from_the_matched_vendors_record_is_claimed():
    # The vendor's address printed where the reader does not take it as the remit-to.
    reading = _read(*TOTALS, (300, 700, "Mail to 908 Commerce Spur, Larkhaven, PA 19099"))
    assert reading.vendor_id == "V-1003"
    assert _checked(reading)


def test_claim_4_the_same_words_with_no_matched_vendor_are_not_claimed():
    reading = _read(
        *TOTALS, (300, 700, "Mail to 908 Commerce Spur, Larkhaven, PA 19099"), vendor=STRANGER
    )
    assert reading.vendor_id is None
    assert [found.value for found in reading.unclaimed] == ["908", "19099"]
