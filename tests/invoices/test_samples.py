from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest

from docket.invoices.controls import check_invoice
from docket.invoices.erp_data import Bill, BillLine, load_erp
from docket.invoices.lookup import ShippedErp
from docket.invoices.samples import LABELS, sample_pdf

TODAY = date(2026, 12, 3)
HELD = {
    "price_over_tolerance": "price_variance",
    "qty_over_received": "qty_exceeds_received",
    "duplicate": "duplicate",
    "bank_details_changed": "bank_details_changed",
    "scanned": "no_text_layer",
}


@pytest.mark.parametrize("case", LABELS)
def test_sample_label_against_issued_bills(case):
    data = load_erp()
    lookup = ShippedErp(data)
    expected = HELD.get(case)
    for index in range(1, 21):
        pdf = sample_pdf(case, UUID(int=index), TODAY, lookup)
        reading, decision = check_invoice(pdf, data, TODAY, lookup)
        assert decision.reason == expected, (index, decision.to_json())
        assert decision.post is (expected is None)
        if case == "multi_page":
            assert len(reading.pages) == 2
            assert {line["sku"].page for line in reading.lines} == {1, 2}
        if decision.bill:
            bill = decision.bill
            lookup.posted.append(
                Bill(
                    **{key: bill[key] for key in Bill.model_fields if key != "lines"},
                    lines=[
                        BillLine(**{key: line[key] for key in BillLine.model_fields})
                        for line in bill["lines"]
                    ],
                )
            )
            assert all(
                lookup.open_to_bill(bill["po"], line["po_line"]) >= Decimal(0)
                for line in bill["lines"]
            )
