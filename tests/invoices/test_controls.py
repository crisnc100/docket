"""Each control at its edge, on readings built by hand against a small ERP of their own."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from docket.invoices.controls import Decision, decide, load_policy, normalize_number
from docket.invoices.erp_data import (
    Bill,
    BillLine,
    ErpData,
    OrderLine,
    PurchaseOrder,
    Receipt,
    Vendor,
)
from docket.invoices.lookup import ShippedErp
from docket.invoices.reader import Found, Level, PageStatus, Reading

AS_OF = date(2026, 11, 30)
EDGEWATER = Vendor(
    id="V-9001",
    legal_name="Edgewater Fasteners LLC",
    aliases=["Edgewater Fasteners"],
    tax_id="00-1234567",
    remit_to="12 Pier Road, Suite 3, Bayport, ME 04999",
    currency="USD",
    locale="en-US",
    terms="Net 30",
    bank_account="111122223333",
)
GRANITE = Vendor(
    id="V-9002",
    legal_name="Granite Hill Supply Co.",
    aliases=[],
    tax_id="00-7654321",
    remit_to="400 Quarry Street, Stonefield, VT 05999",
    currency="USD",
    locale="en-US",
    terms="Net 30",
    bank_account="444455556666",
)
BOLT = OrderLine(
    line=1,
    sku="EF-100",
    description="Hex bolt 5/16 x 2 in, zinc",
    unit_price=Decimal("10.00"),
    quantity=1000,
)
WASHER = OrderLine(
    line=2,
    sku="EF-200",
    description="Flat washer 5/16, SAE",
    unit_price=Decimal("0.50"),
    quantity=2000,
)


def _order(number: str, **changes) -> PurchaseOrder:
    fields = {
        "number": number,
        "vendor_id": "V-9001",
        "currency": "USD",
        "status": "open",
        "freight": Decimal("20.00"),
        "lines": [BOLT, WASHER],
    }
    return PurchaseOrder.model_validate(fields | changes)


ERP = ErpData(
    vendors=[EDGEWATER, GRANITE],
    purchase_orders=[
        _order("PO-90001"),
        _order("PO-90002", vendor_id="V-9002"),
        _order("PO-90003", status="closed"),
        _order("PO-90004", currency="EUR"),
        _order("PO-90005", freight=None),
    ],
    receipts=[
        Receipt(po=po, line=line, quantity=300, date=date(2026, 11, 2))
        for po in ("PO-90001", "PO-90004", "PO-90005")
        for line in (1, 2)
    ],
    bills=[
        Bill(
            vendor_id="V-9001",
            invoice_number="INV-001042",
            invoice_date=date(2026, 11, 1),
            po="PO-90001",
            currency="USD",
            lines=[
                BillLine(
                    po_line=1, quantity=50, unit_price=Decimal("10.00"), amount=Decimal("500.00")
                )
            ],
            subtotal=Decimal("500.00"),
            tax=Decimal(0),
            shipping=Decimal(0),
            total=Decimal("500.00"),
        )
    ],
)
TEXT = ["Edgewater Fasteners LLC", "12 Pier Road, Suite 3", "Bayport, ME 04999"]
# The currency read is the one printed, with no other mark, so removing a field is the only
# thing wrong; a printed sign also keeps the vendor record from standing in for the currency.
PRINTED = [*TEXT, "Total $1,000.00"]


def _found(value: str | None, level: Level = Level.READ) -> Found:
    if value is None:
        return Found.missing()
    return Found(value, level, "label", value, 1, (0, 0, 1, 1))


def _line(sku: str | None, description: str, quantity: str, price: str) -> dict[str, Found]:
    amount = (Decimal(quantity) * Decimal(price)).quantize(Decimal("0.01"))
    return {
        "sku": _found(sku),
        "description": _found(description),
        "quantity": _found(quantity, Level.CHECKED),
        "unit_price": _found(price, Level.CHECKED),
        "amount": _found(f"{amount:.2f}", Level.CHECKED),
    }


def _reading(lines=None, shipping: str | None = None, tax: str | None = None, **fields) -> Reading:
    """A clean invoice for 100 bolts on PO-90001, with any field replaced; totals follow the
    lines unless given."""
    lines = lines if lines is not None else [_line("EF-100", BOLT.description, "100", "10.00")]
    subtotal = sum((Decimal(item["amount"].value or 0) for item in lines), Decimal(0))
    total = subtotal + Decimal(tax or 0) + Decimal(shipping or 0)
    values: dict[str, Found] = {
        "vendor_name": _found("Edgewater Fasteners LLC"),
        "remit_to": _found(None),
        "tax_id": _found("00-1234567", Level.CHECKED),
        "invoice_number": _found("EF-5001"),
        "invoice_date": _found("2026-11-20"),
        "due_date": _found(None),
        "po_number": _found("PO-90001", Level.CHECKED),
        "currency": _found("USD"),
        "subtotal": _found(f"{subtotal:.2f}", Level.CHECKED),
        "tax": _found(tax, Level.CHECKED),
        "shipping": _found(shipping, Level.CHECKED),
        "total": _found(f"{total:.2f}", Level.CHECKED),
        "bank_account": _found(None),
    }
    values.update(fields)
    return Reading([PageStatus(1, "text")], None, values, lines)


def _decide(reading: Reading, text: list[str] = TEXT, lookup: ShippedErp | None = None) -> Decision:
    return decide(reading, text, lookup or ShippedErp(ERP), AS_OF, load_policy())


def _failures(decision: Decision) -> list[str | None]:
    return [result.code for result in decision.results if result.status == "fail"]


def test_a_clean_invoice_posts_with_its_bill():
    decision = _decide(_reading())
    assert decision.post, decision.results
    assert [result.status for result in decision.results] == ["pass"] * 14
    bill = decision.bill or {}
    assert (bill["vendor_id"], bill["po"], bill["total"]) == ("V-9001", "PO-90001", "1000.00")
    assert bill["lines"][0]["po_line"] == 1
    # No due date printed: set from the vendor's terms.
    assert (bill["due_date"], bill["due_date_from_terms"]) == ("2026-12-20", True)


def test_the_first_failure_is_the_reason_and_every_failure_is_listed():
    reading = _reading(
        lines=[_line("EF-100", BOLT.description, "400", "10.50")], po_number=_found("PO-90001")
    )
    decision = _decide(reading)
    assert decision.reason == "price_variance"
    assert _failures(decision) == ["price_variance", "qty_exceeds_received"]


# 1. Readable


def test_a_scan_holds_as_no_text_layer():
    reading = replace(_reading(), pages=[PageStatus(1, "no_text_layer", "3 characters")])
    assert _decide(reading).reason == "no_text_layer"


def test_a_page_the_reader_holds_is_unreadable_text():
    reading = replace(
        _reading(),
        pages=[PageStatus(1, "text"), PageStatus(2, "unreadable_text", "type3_font: F9")],
    )
    decision = _decide(reading)
    assert decision.reason == "unreadable_text"
    assert "type3_font" in decision.results[0].detail


@pytest.mark.parametrize(
    "name", ["invoice_number", "invoice_date", "currency", "subtotal", "total"]
)
def test_each_required_field_must_be_read(name):
    decision = _decide(_reading(**{name: _found(None)}), PRINTED)
    assert decision.reason == "fields_missing"
    assert decision.results[0].detail == f"not read at a known label: {name}"


@pytest.mark.parametrize("name", ["invoice_date", "currency", "total"])
def test_a_suggested_required_field_is_not_enough(name):
    reading = _reading()
    found = reading.fields[name]
    reading.fields[name] = replace(found, level=Level.SUGGESTED)
    decision = _decide(reading, PRINTED)
    assert decision.reason == "fields_missing"
    assert decision.results[0].detail == f"not read at a known label: {name}"


@pytest.mark.parametrize("level", [Level.NOT_FOUND, Level.SUGGESTED])
def test_a_code_printed_with_no_sign_keeps_the_vendors_usd_out(level):
    reading = _reading()
    if level == Level.NOT_FOUND:
        reading = _reading(currency=_found(None))
    else:
        reading.fields["currency"] = replace(reading.fields["currency"], level=level)
    decision = _decide(reading, [*TEXT, "All amounts in GBP"])
    assert decision.reason == "fields_missing"
    assert decision.results[0].detail == "not read at a known label: currency"


def test_no_line_items_read_holds():
    reading = _reading(lines=[], subtotal=_found("1000.00", Level.READ), total=_found("1000.00"))
    decision = _decide(reading)
    assert decision.reason == "fields_missing"
    assert "line items" in decision.results[0].detail


# 2. Arithmetic


def test_a_line_that_does_not_multiply_out_holds():
    lines = [_line("EF-100", BOLT.description, "100", "10.00")]
    lines[0]["amount"] = _found("1000.01")
    reading = _reading(lines=lines, subtotal=_found("1000.01"), total=_found("1000.01"))
    assert _decide(reading).reason == "totals_dont_add_up"


def test_lines_that_do_not_add_up_to_the_subtotal_hold():
    reading = _reading(subtotal=_found("1000.01"), total=_found("1000.01"))
    assert _decide(reading).reason == "totals_dont_add_up"


def test_a_subtotal_tax_and_shipping_that_miss_the_total_by_a_cent_hold():
    reading = _reading(tax="10.00", total=_found("1010.01"))
    assert _decide(reading).reason == "totals_dont_add_up"


def test_a_total_the_guard_left_unchecked_holds_with_the_words_it_could_not_explain():
    reading = _reading(total=_found("1000.00", Level.READ))
    reading.unclaimed = [Found("DEMO-0042", Level.READ, "unclaimed")]
    decision = _decide(reading)
    assert decision.reason == "total_unconfirmed"
    assert "DEMO-0042" in decision.results[1].detail


# 3. Vendor


def test_tax_id_and_name_match_the_vendor():
    decision = _decide(_reading(), text=[])
    assert decision.vendor.signals == ["tax id", "name"]


def test_the_remit_to_address_appearing_in_the_text_is_a_signal():
    decision = _decide(_reading(tax_id=_found(None)))
    assert decision.vendor.signals == ["name", "remit-to address"]
    assert decision.post


def test_an_address_missing_one_part_is_no_signal():
    decision = _decide(_reading(tax_id=_found(None)), text=["12 Pier Road", "Bayport, ME 04999"])
    assert decision.reason == "vendor_uncertain"


def test_one_signal_is_uncertain():
    decision = _decide(_reading(tax_id=_found(None)), text=[])
    assert decision.reason == "vendor_uncertain"


def test_no_signal_is_unknown():
    reading = _reading(tax_id=_found("00-0000000"), vendor_name=_found("Someone Else Ltd"))
    assert _decide(reading, text=[]).reason == "vendor_unknown"


def test_two_vendors_named_is_uncertain():
    decision = _decide(_reading(), text=[*TEXT, "400 Quarry Street", "Stonefield, VT 05999"])
    assert decision.reason == "vendor_uncertain"
    assert set(decision.vendor.candidates) == {"V-9001", "V-9002"}


@pytest.mark.parametrize(
    ("name", "matches"),
    [
        ("EDGEWATER FASTENERS, LLC", True),  # normalized
        ("Edgewater Fasteners", True),  # an alias
        ("Edgewater Fastners LLC", True),  # a close spelling, 0.98
        ("Edgewater Fixings LLC", False),  # 0.77
    ],
)
def test_the_name_matches_normalized_by_alias_or_close_spelling(name, matches):
    decision = _decide(_reading(vendor_name=_found(name)), text=[])
    assert (decision.reason is None) == matches


# 4. Bank details


def test_the_vendors_own_account_passes():
    accounts = [_found("111122223333")]
    assert _decide(replace(_reading(), bank_wording=["account"], bank_accounts=accounts)).post


def test_every_account_read_is_compared_not_only_the_first():
    accounts = [_found("111122223333"), _found("999988887777")]
    decision = _decide(replace(_reading(), bank_wording=["account"], bank_accounts=accounts))
    assert decision.reason == "bank_details_changed"
    assert "7777" in decision.results[3].detail


def test_bank_wording_with_no_account_read_holds():
    decision = _decide(replace(_reading(), bank_wording=["ach", "routing"]))
    assert decision.reason == "bank_details_changed"


# 5 and 6. Duplicates


def test_the_same_number_normalized_is_a_duplicate():
    assert normalize_number("INV-001042") == normalize_number("inv 1042")
    assert _decide(_reading(invoice_number=_found("inv 1042"))).reason == "duplicate"


def test_a_bill_posted_since_counts_as_history():
    posted = [replace_bill(invoice_number="EF-5001")]
    assert _decide(_reading(), lookup=ShippedErp(ERP, posted)).reason == "duplicate"


def replace_bill(**changes) -> Bill:
    return ERP.bills[0].model_copy(update=changes)


@pytest.mark.parametrize(("day", "held"), [(15, True), (16, False)])
def test_the_same_total_within_14_days_is_a_possible_duplicate(day, held):
    # The history bill is 500.00 on 2026-11-01: 50 bolts.
    reading = _reading(
        lines=[_line("EF-100", BOLT.description, "50", "10.00")],
        invoice_date=_found(f"2026-11-{day:02d}"),
    )
    assert (_decide(reading).reason == "possible_duplicate") == held


# 7. Purchase order


@pytest.mark.parametrize(
    ("po", "reason"),
    [
        (_found(None), "no_po"),
        (_found("PO-90001", Level.SUGGESTED), "no_po"),
        (_found("PO-99999"), "po_unknown"),
        (_found("PO-90002"), "po_other_vendor"),
        (_found("PO-90003"), "po_closed"),
    ],
    ids=["none", "suggested only", "unknown", "another vendor's", "closed"],
)
def test_the_po_must_be_read_be_the_vendors_and_be_open(po, reason):
    assert _decide(_reading(po_number=po)).reason == reason


# 8. Currency


def test_an_invoice_currency_other_than_the_pos_holds():
    assert _decide(_reading(po_number=_found("PO-90004"))).reason == "currency_mismatch"


# 9. Line match


def test_a_line_maps_by_description_at_the_pos_unit_price():
    reading = _reading(lines=[_line(None, "Hex bolt 5/16 x 2 in zinc plated", "100", "10.00")])
    decision = _decide(reading)
    assert decision.post
    assert decision.rows[0].by == "description"


def test_a_similar_description_at_another_price_maps_to_no_line():
    reading = _reading(lines=[_line(None, "Hex bolt 5/16 x 2 in, zinc", "100", "10.10")])
    decision = _decide(reading)
    assert decision.reason == "line_not_on_po"


def test_a_line_on_no_po_line_holds():
    reading = _reading(lines=[_line("XX-1", "Drive belt, B-section", "1", "22.75")])
    assert _decide(reading).reason == "line_not_on_po"


# 10 to 12. Price, quantity and shipping, each at its edge


@pytest.mark.parametrize(
    ("price", "quantity", "held"),
    [
        ("10.20", "250", False),  # exactly 2% and exactly 50.00 over on the line
        ("10.21", "100", True),  # one cent over 2%
        ("9.80", "100", False),  # 2% under
        ("9.79", "100", True),
        ("10.10", "500", False),  # 1% and 50.00 over: needs 500 open, so the qty fails below
    ],
)
def test_the_price_is_within_2_percent_and_50_over_both_inclusive(price, quantity, held):
    reading = _reading(lines=[_line("EF-100", BOLT.description, quantity, price)])
    assert ("price_variance" in _failures(_decide(reading))) == held


def test_a_line_one_cent_more_than_50_over_holds():
    # 1% over, so only the line amount breaks: 0.10 x 501 = 50.10.
    reading = _reading(lines=[_line("EF-100", BOLT.description, "501", "10.10")])
    assert "price_variance" in _failures(_decide(reading))


@pytest.mark.parametrize(("quantity", "held"), [("250", False), ("251", True)])
def test_the_quantity_is_at_most_what_is_open_to_bill(quantity, held):
    # 300 received, 50 already billed.
    reading = _reading(lines=[_line("EF-100", BOLT.description, quantity, "10.00")])
    assert (_decide(reading).reason == "qty_exceeds_received") == held


def test_lines_billing_one_po_line_count_together():
    lines = [_line("EF-100", BOLT.description, "200", "10.00")] * 2
    assert _decide(_reading(lines=lines)).reason == "qty_exceeds_received"


@pytest.mark.parametrize(
    ("po", "shipping", "held"),
    [
        ("PO-90001", "20.00", False),
        ("PO-90001", "20.01", True),
        ("PO-90005", "25.00", False),
        ("PO-90005", "25.01", True),
    ],
    ids=["at the freight line", "a cent over it", "25.00 with no freight line", "a cent over"],
)
def test_shipping_is_at_most_the_freight_line_or_25(po, shipping, held):
    decision = _decide(_reading(shipping=shipping, po_number=_found(po)))
    assert (decision.reason == "unplanned_freight") == held


# 13 and 14. Dates and approval


@pytest.mark.parametrize(
    ("day", "held"),
    [("2026-11-30", False), ("2026-12-01", True), ("2025-11-30", False), ("2025-11-29", True)],
)
def test_the_invoice_date_is_not_future_and_not_over_a_year_old(day, held):
    assert (_decide(_reading(invoice_date=_found(day))).reason == "date_out_of_range") == held


@pytest.mark.parametrize(("quantity", "held"), [("249", False), ("250", True)])
def test_a_total_of_10000_or_more_needs_approval(quantity, held):
    # 40.16 x 249 = 9,999.84; 40.00 x 250 = 10,000.00, both inside price and quantity.
    price = "40.16" if quantity == "249" else "40.00"
    bolt = BOLT.model_copy(update={"unit_price": Decimal(price)})
    erp = ERP.model_copy(update={"purchase_orders": [_order("PO-90001", lines=[bolt, WASHER])]})
    reading = _reading(lines=[_line("EF-100", BOLT.description, quantity, price)])
    decision = _decide(reading, lookup=ShippedErp(erp))
    assert (decision.reason == "needs_approval") == held


def test_the_vendor_control_does_not_reuse_the_readers_vendor_lookup():
    # The reader picks a vendor only for its number and date formats; control 3 matches from
    # the invoice's own words.
    decision = _decide(replace(_reading(), vendor_id="V-9002"))
    assert decision.vendor.vendor == EDGEWATER


def test_open_to_bill_counts_bills_posted_since_the_shipped_history():
    posted = [replace_bill(invoice_number="EF-4000", lines=ERP.bills[0].lines * 2)]
    assert ShippedErp(ERP).open_to_bill("PO-90001", 1) == 250
    assert ShippedErp(ERP, posted).open_to_bill("PO-90001", 1) == 150


# 8. Currency taken from the vendor record


def test_with_no_currency_printed_the_vendors_currency_is_taken_when_it_is_the_pos():
    decision = _decide(_reading(currency=_found(None)))
    assert decision.post, decision.results
    bill = decision.bill or {}
    assert (bill["currency"], bill["currency_from_record"]) == ("USD", True)
    assert "vendor record" in decision.results[7].detail


def test_a_printed_currency_is_not_marked_as_taken_from_the_record():
    bill = _decide(_reading()).bill or {}
    assert (bill["currency"], bill["currency_from_record"]) == ("USD", False)


@pytest.mark.parametrize(
    "printed", ["Total £1,000.00", "All amounts in CHF", "Total 1000.00CHF", "JPY 1000", "¥1000"]
)
def test_any_currency_sign_or_code_printed_keeps_the_vendor_currency_out(printed):
    reading = _reading(currency=Found.missing("no currency printed"))
    decision = _decide(reading, [*TEXT, printed])
    assert decision.reason == "fields_missing"
    assert "currency" in decision.results[0].detail


def test_the_vendors_currency_is_not_taken_when_the_po_is_in_another():
    decision = _decide(_reading(currency=_found(None), po_number=_found("PO-90004")))
    assert decision.reason == "fields_missing"
    assert "currency" in decision.results[0].detail


def test_the_vendors_currency_is_not_taken_from_another_vendors_po():
    decision = _decide(_reading(currency=_found(None), po_number=_found("PO-90002")))
    assert decision.reason == "fields_missing"


def test_the_vendors_currency_needs_a_po_read_at_a_label():
    reading = _reading(currency=_found(None), po_number=_found("PO-90001", Level.SUGGESTED))
    assert _decide(reading).reason == "fields_missing"


def test_the_vendors_currency_needs_a_matched_vendor():
    reading = _reading(
        currency=_found(None), vendor_name=_found("Unknown Supply Co."), tax_id=_found(None)
    )
    decision = _decide(reading, ["Unknown Supply Co."])
    assert decision.reason == "fields_missing"
    assert "currency" in decision.results[0].detail


# 1. Readable: a second currency printed beside the one read

WIRE = OrderLine(
    line=3,
    sku="EF-300",
    description="THHN wire 12 AWG, 500 ft spool",
    unit_price=Decimal("64.00"),
    quantity=10,
)
WIRE_ERP = ErpData(
    vendors=ERP.vendors,
    purchase_orders=[*ERP.purchase_orders, _order("PO-90006", lines=[BOLT, WASHER, WIRE])],
    receipts=[*ERP.receipts, Receipt(po="PO-90006", line=1, quantity=300, date=date(2026, 11, 2))],
    bills=ERP.bills,
)


@pytest.mark.parametrize(
    ("printed", "other"),
    [("Total CAD $1,000.00", "CAD"), ("Total $1,000.00 (€920.00)", "€"), ("Paid in £", "£")],
)
def test_another_currencys_sign_or_code_beside_the_one_read_holds(printed, other):
    decision = _decide(_reading(), [*TEXT, printed])
    assert decision.reason == "fields_missing"
    assert other in decision.results[0].detail


def test_the_read_currencys_own_sign_and_code_do_not_hold():
    assert _decide(_reading(), [*TEXT, "Total USD $1,000.00"]).post
    reading = _reading(currency=_found("EUR"), po_number=_found("PO-90004", Level.CHECKED))
    assert _decide(reading, [*TEXT, "Total EUR €1.000,00"]).post


def test_a_code_inside_a_po_line_description_is_not_a_currency():
    text = [*TEXT, "THHN wire 12 AWG, 500 ft spool", "Total $1,000.00"]
    reading = _reading(po_number=_found("PO-90006", Level.CHECKED))
    decision = _decide(reading, text, ShippedErp(WIRE_ERP))
    assert decision.post, decision.results


def test_the_same_code_on_none_of_the_vendors_po_lines_holds():
    text = [*TEXT, "THHN wire 12 AWG, 500 ft spool", "Total $1,000.00"]
    decision = _decide(_reading(), text)
    assert decision.reason == "fields_missing"
    assert "AWG" in decision.results[0].detail


@pytest.mark.parametrize(
    ("printed", "mark"), [("Total C$550.00", "C$"), ("Total HK$ 1,000.00", "HK$")]
)
def test_a_dollar_with_letters_before_it_is_another_currency(printed, mark):
    decision = _decide(_reading(), [*TEXT, printed])
    assert decision.reason == "fields_missing"
    assert mark in decision.results[0].detail
    fallback = _decide(_reading(currency=_found(None)), [*TEXT, printed])
    assert fallback.reason == "fields_missing"


def test_us_dollar_written_us_dollar_sign_is_the_usds_own_mark():
    assert _decide(_reading(), [*TEXT, "Total US$ 1,000.00"]).post
    reading = _reading(currency=_found("EUR"), po_number=_found("PO-90004", Level.CHECKED))
    decision = _decide(reading, [*TEXT, "Total EUR 1.000,00 (US$ 1,080.00)"])
    assert decision.reason == "fields_missing"
    assert "US$" in decision.results[0].detail


# A code not in capitals counts anywhere, unless it is an English word and away from money.


@pytest.mark.parametrize(
    ("printed", "code"),
    [
        ("All amounts in chf", "CHF"),
        ("Balance 550.00 chf", "CHF"),
        ("Balance Chf 550", "CHF"),
        ("Total eur 1.000,00", "EUR"),
    ],
)
def test_a_lowercase_code_beside_an_amount_or_after_a_cue_is_a_currency(printed, code):
    decision = _decide(_reading(), [*TEXT, printed])
    assert decision.reason == "fields_missing"
    assert code in decision.results[0].detail
    assert _decide(_reading(currency=_found(None)), [*TEXT, printed]).reason == "fields_missing"


def test_all_try_and_top_in_ordinary_text_are_not_currencies():
    text = [*TEXT, "We try to ship all orders from the top shelf.", "Thank you, all the best"]
    assert _decide(_reading(), text).post
    decision = _decide(_reading(currency=_found(None)), text)
    assert decision.post
    assert (decision.bill or {})["currency_from_record"]


@pytest.mark.parametrize(
    ("printed", "code"),
    [
        ("Currency code: chf", "CHF"),
        ("Prices are chf throughout.", "CHF"),
        ("Remit in Jpy, please", "JPY"),
    ],
)
def test_a_code_that_is_no_english_word_counts_in_any_case_anywhere(printed, code):
    decision = _decide(_reading(), [*TEXT, printed])
    assert decision.reason == "fields_missing"
    assert code in decision.results[0].detail
    assert _decide(_reading(currency=_found(None)), [*TEXT, printed]).reason == "fields_missing"


def test_the_read_currencys_own_code_not_in_capitals_does_not_hold():
    assert _decide(_reading(), [*TEXT, "Total usd 1,000.00"]).post
    decision = _decide(_reading(currency=_found("EUR")), [*TEXT, "Total usd 1,000.00"])
    assert decision.reason == "fields_missing"
    assert "USD" in decision.results[0].detail


@pytest.mark.parametrize(
    ("printed", "code"),
    [
        ("Total all 550.00", "ALL"),
        ("550.00 try", "TRY"),
        ("Balance 550.00try", "TRY"),
        ("Balance (550.00)/try", "TRY"),
        ("Balance try $ 550.00", "TRY"),
        ("Balance try HK$ 550", "TRY"),
        ("Total Top 1.000,00", "TOP"),
    ],
    ids=[
        "before cents",
        "after cents",
        "touching",
        "touching past punctuation",
        "sign between",
        "sign apart",
        "mixed case",
    ],
)
def test_a_code_that_is_an_english_word_counts_beside_money(printed, code):
    decision = _decide(_reading(), [*TEXT, printed])
    assert decision.reason == "fields_missing"
    assert code in decision.results[0].detail
    assert _decide(_reading(currency=_found(None)), [*TEXT, printed]).reason == "fields_missing"


@pytest.mark.parametrize(
    "printed",
    ["Available in all sizes.", "All 3 boxes", "All 1,000 units packed", "Attn: Bob Ruiz"],
)
def test_a_code_that_is_an_english_word_beside_no_money_is_not_a_currency(printed):
    assert _decide(_reading(), [*TEXT, printed]).post
    decision = _decide(_reading(currency=_found(None)), [*TEXT, printed])
    assert decision.post
    assert (decision.bill or {})["currency_from_record"]


@pytest.mark.parametrize(
    ("printed", "code"),
    [
        ("Total try 1 000,00", "TRY"),
        ("1 000,00 try", "TRY"),
        ("Total try $ 1000", "TRY"),
        ("Amount due try 1 500.00", "TRY"),
        ("Total Rub 1 500.00", "RUB"),
        ("Currency: try", "TRY"),
        ("Currency try", "TRY"),
        ("All amounts in try", "TRY"),
    ],
    ids=[
        "before a grouped amount",
        "after a grouped amount",
        "before a sign apart",
        "grouped with cents",
        "mixed case",
        "after currency and a colon",
        "after currency",
        "after amounts in",
    ],
)
def test_a_code_that_is_an_english_word_counts_beside_money_as_the_reader_reads_it(printed, code):
    decision = _decide(_reading(), [*TEXT, printed])
    assert decision.reason == "fields_missing"
    assert code in decision.results[0].detail
    assert _decide(_reading(currency=_found(None)), [*TEXT, printed]).reason == "fields_missing"


@pytest.mark.parametrize("printed", ["All 2 500 units packed", "Shipped in all 3 cartons"])
def test_a_grouped_count_or_in_alone_does_not_make_an_english_word_a_currency(printed):
    assert _decide(_reading(), [*TEXT, printed]).post
    decision = _decide(_reading(currency=_found(None)), [*TEXT, printed])
    assert decision.post
    assert (decision.bill or {})["currency_from_record"]
